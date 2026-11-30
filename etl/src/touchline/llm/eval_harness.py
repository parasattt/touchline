"""CLI evaluation harness comparing live-discovered LLM models across 30 matches x en/kk/ru.

Never guesses model IDs: queries the provider's ``list-models`` endpoint using the
``LLM_API_KEY`` from ``.env``, selects live candidates (newest Flash-Lite, newest Flash,
strongest Pro upper reference), evaluates them with native JSON-schema structured output
and Touchline's strict validator + 1 error-feedback retry, applies the cost/quality
selection rule, and writes ``docs/llm-model-eval.md``.
"""

from __future__ import annotations

import argparse
import logging
import math
import sys
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from touchline.config import CURRENT_SEASON, DOCS_DIR, TOP5_COMPETITIONS, Settings
from touchline.db.store import TouchlineStore
from touchline.elo import compute_chronological_elo
from touchline.llm.client import (
    AnthropicLlmClient,
    GeminiCandidateSelection,
    GeminiLlmClient,
    LlmClient,
    LlmQuotaExhaustedError,
    LlmTransportError,
    LlmUsage,
    OpenAiLlmClient,
    ProviderModelInfo,
    create_llm_client,
    select_gemini_eval_candidates,
)
from touchline.llm.fallback import build_deterministic_fallback
from touchline.llm.schemas import (
    SUPPORTED_LANGS,
    LlmNarrativeOutput,
    LlmValidationError,
    SupportedLang,
    build_narrative_json_schema,
    build_trilingual_narrative_json_schema,
    evaluate_trilingual_llm_output,
    validate_llm_output_against_feature_pack,
)
from touchline.llm.service import (
    _build_repair_feedback,
    _build_trilingual_repair_feedback,
    build_prompts,
    build_trilingual_prompts,
)
from touchline.models.backtest import (
    TUNED_ELO_CONFIG,
    TUNED_HYBRID_CONFIG,
    _load_xg_and_offline_odds,
    load_elo_match_inputs,
)
from touchline.models.dixon_coles import TouchlineDixonColesModel, TrainingMatch
from touchline.models.feature_pack import (
    MatchFeaturePack,
    build_match_feature_pack,
    resolve_player_history_seasons,
)
from touchline.models.form_rating import compute_form_ratings, load_appearances_from_store
from touchline.models.scorer_allocator import load_goal_timings_from_store

logger = logging.getLogger("touchline.llm.eval_harness")

# Reference list pricing in USD per 1,000,000 tokens (input, output) for cost estimation.
# Exact billing depends on the provider pricing sheet at run time; unknown models report None.
_PRICING_USD_PER_1M: tuple[tuple[str, tuple[float, float]], ...] = (
    ("flash-lite", (0.10, 0.40)),
    ("flash", (0.30, 2.50)),
    ("pro", (1.25, 10.00)),
    ("gpt-4o-mini", (0.15, 0.60)),
    ("gpt-4.1-mini", (0.40, 1.60)),
    ("gpt-4.1-nano", (0.10, 0.40)),
    ("claude-haiku", (0.80, 4.00)),
    ("claude-sonnet", (3.00, 15.00)),
)


@dataclass(frozen=True)
class SampleOutcome:
    """Single evaluated ``(match, lang)`` attempt outcome for one candidate model."""

    match_id: str
    match_label: str
    competition_code: str
    lang: SupportedLang
    first_try_valid: bool
    retried: bool
    domain_violation_first_try: bool
    domain_violation_after_retry: bool
    transport_error: bool
    used_fallback: bool
    latency_ms: float
    input_tokens: int
    output_tokens: int
    why_text: str
    error_note: str | None = None


@dataclass(frozen=True)
class ModelEvalSummary:
    """Aggregated quality, reliability, latency, token, and cost report for one model."""

    provider: str
    model_id: str
    tier: str
    total_predictions: int
    first_try_valid_count: int
    first_try_valid_rate: float
    retry_count: int
    domain_violations_first_try: int
    domain_violations_after_retry: int
    transport_errors: int
    final_fallback_count: int
    final_fallback_rate: float
    latency_p50_ms: float
    latency_p95_ms: float
    total_input_tokens: int
    total_output_tokens: int
    mean_input_tokens: float
    mean_output_tokens: float
    estimated_cost_per_1000_usd: float | None
    pricing_note: str
    samples: tuple[SampleOutcome, ...]
    availability_note: str | None = None
    mode: str = "per_lang"
    api_calls_made: int = 0

    @property
    def per_lang_first_try_breakdown(self) -> dict[SupportedLang, tuple[int, int]]:
        """Return ``{lang: (first_try_valid_count, total_count)}`` across evaluated locales."""
        out: dict[SupportedLang, tuple[int, int]] = {}
        for lang in SUPPORTED_LANGS:
            lang_samples = [s for s in self.samples if s.lang == lang]
            if lang_samples:
                ok = sum(1 for s in lang_samples if s.first_try_valid)
                out[lang] = (ok, len(lang_samples))
        return out

    @property
    def passes_selection_rule(self) -> bool:
        """True iff >=95% first-try valid, 0 final domain violations, and 0 fallbacks."""
        return (
            self.total_predictions > 0
            and self.first_try_valid_rate >= 0.95
            and self.domain_violations_after_retry == 0
            and self.final_fallback_count == 0
        )

    @property
    def passes_per_lang_trilingual_gate(self) -> bool:
        """Strict #72 adoption gate: EVERY locale >=95% 1st-try, 0 final violations, 0 fallbacks."""
        breakdown = self.per_lang_first_try_breakdown
        return (
            self.passes_selection_rule
            and bool(breakdown)
            and all((ok / tot) >= 0.95 for ok, tot in breakdown.values() if tot > 0)
        )


def estimate_cost_per_1000_predictions(
    model_id: str,
    *,
    mean_input_tokens: float,
    mean_output_tokens: float,
) -> tuple[float | None, str]:
    """Estimate USD cost per 1,000 localized predictions from average token usage."""
    low = model_id.lower()
    for token, (in_rate, out_rate) in _PRICING_USD_PER_1M:
        if token in low:
            cost_per_pred = (
                (mean_input_tokens * in_rate) + (mean_output_tokens * out_rate)
            ) / 1_000_000.0
            return (
                round(cost_per_pred * 1000.0, 4),
                f"est. ${in_rate:.2f}/1M in, ${out_rate:.2f}/1M out ({token} tier)",
            )
    return None, "pricing unknown"


def percentile_ms(values: Sequence[float], pct: float) -> float:
    """Compute linear-interpolated percentile in milliseconds."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 1)
    k = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return round(ordered[lo], 1)
    interp = ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)
    return round(interp, 1)


def select_winning_model(results: Sequence[ModelEvalSummary]) -> ModelEvalSummary | None:
    """Pick the cheapest candidate passing >=95% first-try validity, 0 violations, 0 fallbacks."""
    eligible = [r for r in results if r.passes_selection_rule]
    if not eligible:
        return None
    return min(
        eligible,
        key=lambda r: (
            r.estimated_cost_per_1000_usd
            if r.estimated_cost_per_1000_usd is not None
            else float("inf"),
            r.latency_p50_ms,
            r.model_id,
        ),
    )


def sample_upcoming_feature_packs(
    store: TouchlineStore,
    *,
    as_of_date: str,
    sample_size: int = 30,
    horizon_days: int = 30,
    season_id: str = CURRENT_SEASON,
) -> list[MatchFeaturePack]:
    """Deterministically sample ``sample_size`` upcoming fixtures balanced across Top-5 leagues."""
    all_elo = load_elo_match_inputs(store)
    _, daily = compute_chronological_elo(all_elo, config=TUNED_ELO_CONFIG, as_of_date=as_of_date)
    elo_map = {(cid, dt): val for cid, dt, val, *_ in daily}
    xg_map, _ = _load_xg_and_offline_odds(store)
    player_seasons = resolve_player_history_seasons(
        store, season_id=season_id, as_of_date=as_of_date
    )
    apps = load_appearances_from_store(store, as_of_date=as_of_date, season_ids=player_seasons)
    ratings = compute_form_ratings(apps, as_of_date=as_of_date, current_season=season_id)
    timings = load_goal_timings_from_store(store, as_of_date=as_of_date, season_ids=player_seasons)
    horizon_end = (date.fromisoformat(as_of_date) + timedelta(days=horizon_days)).isoformat()

    models_by_comp: dict[str, TouchlineDixonColesModel] = {}
    candidates_by_comp: dict[str, list[str]] = {}

    for comp in TOP5_COMPETITIONS:
        hist = [
            TrainingMatch(
                match_id=m.match_id,
                competition_id=m.competition_id,
                season_id=m.season_id,
                match_date=m.match_date,
                home_club_id=m.home_club_id,
                away_club_id=m.away_club_id,
                home_goals=m.home_goals,
                away_goals=m.away_goals,
                home_xg=xg_map.get(m.match_id, (None, None, None))[0],
                away_xg=xg_map.get(m.match_id, (None, None, None))[1],
                xg_source=xg_map.get(m.match_id, (None, None, None))[2],
                home_elo=elo_map.get((m.home_club_id, m.match_date)),
                away_elo=elo_map.get((m.away_club_id, m.match_date)),
            )
            for m in all_elo
            if m.competition_id == comp.competition_id and m.match_date < as_of_date
        ]
        if len(hist) < 30:
            continue
        models_by_comp[comp.competition_id] = TouchlineDixonColesModel.fit(
            hist, as_of_date=as_of_date, config=TUNED_HYBRID_CONFIG
        )
        rows = store.conn.execute(
            """
            SELECT match_id
            FROM matches
            WHERE competition_id = ?
              AND season_id = ?
              AND status IN ('SCHEDULED', 'TIMED', 'POSTPONED')
              AND match_date >= ?
              AND match_date <= ?
            ORDER BY match_date ASC, kickoff_utc ASC, match_id ASC
            """,
            (comp.competition_id, season_id, as_of_date, horizon_end),
        ).fetchall()
        candidates_by_comp[comp.competition_id] = [str(r["match_id"]) for r in rows]

    # Round-robin across the 5 leagues for balanced coverage (6 per league for sample_size=30)
    selected_pairs: list[tuple[str, str]] = []
    cursors: dict[str, int] = defaultdict(int)
    comp_ids = [c.competition_id for c in TOP5_COMPETITIONS if c.competition_id in models_by_comp]
    while len(selected_pairs) < sample_size:
        progressed = False
        for cid in comp_ids:
            pool = candidates_by_comp.get(cid, [])
            idx = cursors[cid]
            if idx < len(pool):
                selected_pairs.append((cid, pool[idx]))
                cursors[cid] = idx + 1
                progressed = True
                if len(selected_pairs) >= sample_size:
                    break
        if not progressed:
            break

    packs: list[MatchFeaturePack] = []
    for cid, mid in selected_pairs:
        packs.append(
            build_match_feature_pack(
                store,
                match_id=mid,
                baseline_model=models_by_comp[cid],
                all_appearances=apps,
                form_ratings=ratings,
                goal_timings=timings,
                as_of_date=as_of_date,
            )
        )
    return packs


def evaluate_model_on_packs(
    client: LlmClient,
    packs: Sequence[MatchFeaturePack],
    *,
    tier: str = "custom",
    langs: Sequence[SupportedLang] = SUPPORTED_LANGS,
    inter_call_delay_s: float = 0.0,
    max_consecutive_transport_errors: int = 3,
) -> ModelEvalSummary:
    """Evaluate one live or mocked ``LlmClient`` across ``packs x langs`` without mutating DB."""
    schema = build_narrative_json_schema()
    outcomes: list[SampleOutcome] = []
    latencies: list[float] = []
    consecutive_transport_errs = 0
    abort_reason: str | None = None

    def _call_once(
        sys_prompt: str,
        usr_prompt: str,
        repairs: list[tuple[str, str]] | None = None,
    ) -> tuple[str, LlmUsage]:
        t0 = time.perf_counter()
        if getattr(client, "supports_response_schema", False):
            gen_fn: Any = client.generate_json
            raw = str(
                gen_fn(
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    repair_turns=repairs,
                    response_schema=schema,
                )
            )
        else:
            raw = client.generate_json(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                repair_turns=repairs,
            )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        usage_attr = getattr(client, "last_usage", None)
        if isinstance(usage_attr, LlmUsage):
            usage = LlmUsage(
                input_tokens=usage_attr.input_tokens,
                output_tokens=usage_attr.output_tokens,
                thinking_tokens=usage_attr.thinking_tokens,
                total_tokens=usage_attr.total_tokens,
                latency_ms=usage_attr.latency_ms if usage_attr.latency_ms > 0 else elapsed_ms,
            )
        else:
            usage = LlmUsage(latency_ms=elapsed_ms)
        return raw, usage

    for match_idx, pack in enumerate(packs, start=1):
        match_label = f"{pack.home.short_name} vs {pack.away.short_name}"
        for lang in langs:
            if abort_reason is not None:
                outcomes.append(
                    SampleOutcome(
                        match_id=pack.match_id,
                        match_label=match_label,
                        competition_code=pack.competition_code,
                        lang=lang,
                        first_try_valid=False,
                        retried=False,
                        domain_violation_first_try=False,
                        domain_violation_after_retry=False,
                        transport_error=True,
                        used_fallback=True,
                        latency_ms=0.0,
                        input_tokens=0,
                        output_tokens=0,
                        why_text=build_deterministic_fallback(pack, lang).why,
                        error_note=abort_reason,
                    )
                )
                continue

            if inter_call_delay_s > 0 and outcomes:
                time.sleep(inter_call_delay_s)
            sys_prompt, usr_prompt = build_prompts(pack, lang)
            first_try_valid = False
            retried = False
            domain_viol_1 = False
            domain_viol_2 = False
            transport_err = False
            used_fallback = False
            in_tok = 0
            out_tok = 0
            lat_ms = 0.0
            why_text = ""
            err_note: str | None = None

            try:
                raw_1, u1 = _call_once(sys_prompt, usr_prompt)
                consecutive_transport_errs = 0
                in_tok += u1.input_tokens
                out_tok += u1.output_tokens
                lat_ms += u1.latency_ms
                latencies.append(u1.latency_ms)
                try:
                    parsed_1 = validate_llm_output_against_feature_pack(raw_1, pack, lang)
                    first_try_valid = True
                    why_text = parsed_1.why
                except LlmValidationError as err_1:
                    domain_viol_1 = True
                    retried = True
                    err_note = f"first-try: {err_1}"
                    logger.info(
                        "  [%s] %s (%s) first-try validation error: %s",
                        client.model_name,
                        pack.match_id,
                        lang,
                        err_1,
                    )
                    repair_msg = _build_repair_feedback(err_1.errors, lang)
                    raw_2, u2 = _call_once(sys_prompt, usr_prompt, repairs=[(raw_1, repair_msg)])
                    in_tok += u2.input_tokens
                    out_tok += u2.output_tokens
                    lat_ms += u2.latency_ms
                    latencies.append(u2.latency_ms)
                    try:
                        parsed_2 = validate_llm_output_against_feature_pack(raw_2, pack, lang)
                        why_text = parsed_2.why
                    except LlmValidationError as err_2:
                        domain_viol_2 = True
                        used_fallback = True
                        err_note = f"retry-failed: {err_2}"
                        logger.warning(
                            "  [%s] %s (%s) retry validation error: %s",
                            client.model_name,
                            pack.match_id,
                            lang,
                            err_2,
                        )
                        why_text = build_deterministic_fallback(pack, lang).why
            except LlmQuotaExhaustedError as exc:
                transport_err = True
                used_fallback = True
                err_note = f"quota-exhausted: {exc}"
                abort_reason = err_note
                logger.warning("Aborting remaining calls for %s: %s", client.model_name, exc)
                why_text = build_deterministic_fallback(pack, lang).why
            except LlmTransportError as exc:
                transport_err = True
                used_fallback = True
                consecutive_transport_errs += 1
                err_note = f"transport: {exc}"
                if consecutive_transport_errs >= max_consecutive_transport_errors:
                    abort_reason = (
                        f"aborted after {consecutive_transport_errs} consecutive transport "
                        f"errors ({exc})"
                    )
                    logger.warning("Aborting remaining calls for %s: %s", client.model_name, exc)
                why_text = build_deterministic_fallback(pack, lang).why

            outcomes.append(
                SampleOutcome(
                    match_id=pack.match_id,
                    match_label=match_label,
                    competition_code=pack.competition_code,
                    lang=lang,
                    first_try_valid=first_try_valid,
                    retried=retried,
                    domain_violation_first_try=domain_viol_1,
                    domain_violation_after_retry=domain_viol_2,
                    transport_error=transport_err,
                    used_fallback=used_fallback,
                    latency_ms=round(lat_ms, 1),
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    why_text=why_text,
                    error_note=err_note,
                )
            )
        if abort_reason is None and (match_idx % 5 == 0 or match_idx == len(packs)):
            ok_so_far = sum(1 for o in outcomes if not o.used_fallback)
            logger.info(
                "  [%s] progress %d/%d matches (%d/%d non-fallback)",
                client.model_name,
                match_idx,
                len(packs),
                ok_so_far,
                len(outcomes),
            )

    n = len(outcomes)
    first_valid = sum(1 for o in outcomes if o.first_try_valid)
    retries = sum(1 for o in outcomes if o.retried)
    dv1 = sum(1 for o in outcomes if o.domain_violation_first_try)
    dv2 = sum(1 for o in outcomes if o.domain_violation_after_retry)
    t_errs = sum(1 for o in outcomes if o.transport_error)
    fbs = sum(1 for o in outcomes if o.used_fallback)
    tot_in = sum(o.input_tokens for o in outcomes)
    tot_out = sum(o.output_tokens for o in outcomes)
    denom = max(1, n - t_errs)
    mean_in = (tot_in / denom) if tot_in > 0 else 0.0
    mean_out = (tot_out / denom) if tot_out > 0 else 0.0
    cost_1k, pricing_note = (
        estimate_cost_per_1000_predictions(
            client.model_name,
            mean_input_tokens=mean_in,
            mean_output_tokens=mean_out,
        )
        if (tot_in > 0 or tot_out > 0)
        else (None, "no successful calls")
    )

    return ModelEvalSummary(
        provider=client.provider_name,
        model_id=client.model_name,
        tier=tier,
        total_predictions=n,
        first_try_valid_count=first_valid,
        first_try_valid_rate=(first_valid / n) if n else 0.0,
        retry_count=retries,
        domain_violations_first_try=dv1,
        domain_violations_after_retry=dv2,
        transport_errors=t_errs,
        final_fallback_count=fbs,
        final_fallback_rate=(fbs / n) if n else 0.0,
        latency_p50_ms=percentile_ms(latencies, 50.0),
        latency_p95_ms=percentile_ms(latencies, 95.0),
        total_input_tokens=tot_in,
        total_output_tokens=tot_out,
        mean_input_tokens=round(mean_in, 1),
        mean_output_tokens=round(mean_out, 1),
        estimated_cost_per_1000_usd=cost_1k,
        pricing_note=pricing_note,
        samples=tuple(outcomes),
        availability_note=abort_reason,
        mode="per_lang",
        api_calls_made=sum(
            (0 if o.transport_error and o.input_tokens == 0 and o.output_tokens == 0 else 1)
            + (1 if o.retried else 0)
            for o in outcomes
        ),
    )


def _split_tokens_across_locales(total: int, count: int) -> list[int]:
    if count <= 0:
        return []
    base, rem = divmod(max(0, total), count)
    return [base + (1 if idx < rem else 0) for idx in range(count)]


def evaluate_model_trilingual_on_packs(
    client: LlmClient,
    packs: Sequence[MatchFeaturePack],
    *,
    tier: str,
    langs: Sequence[SupportedLang] = SUPPORTED_LANGS,
    inter_call_delay_s: float = 0.0,
    max_consecutive_transport_errors: int = 3,
) -> ModelEvalSummary:
    """Run single-call trilingual evaluation (1 API call/match for en+kk+ru) with 1 retry."""
    schema = build_trilingual_narrative_json_schema()
    outcomes: list[SampleOutcome] = []
    latencies: list[float] = []
    consecutive_transport_errs = 0
    abort_reason: str | None = None
    api_calls_made = 0

    def _call_once(
        sys_prompt: str,
        usr_prompt: str,
        repairs: list[tuple[str, str]] | None = None,
    ) -> tuple[str, LlmUsage]:
        nonlocal api_calls_made
        api_calls_made += 1
        t0 = time.perf_counter()
        if getattr(client, "supports_response_schema", False):
            gen_fn: Any = client.generate_json
            raw = str(
                gen_fn(
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    repair_turns=repairs,
                    response_schema=schema,
                )
            )
        else:
            raw = client.generate_json(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                repair_turns=repairs,
            )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        usage_attr = getattr(client, "last_usage", None)
        if isinstance(usage_attr, LlmUsage):
            usage = LlmUsage(
                input_tokens=usage_attr.input_tokens,
                output_tokens=usage_attr.output_tokens,
                thinking_tokens=usage_attr.thinking_tokens,
                total_tokens=usage_attr.total_tokens,
                latency_ms=usage_attr.latency_ms if usage_attr.latency_ms > 0 else elapsed_ms,
            )
        else:
            usage = LlmUsage(latency_ms=elapsed_ms)
        return raw, usage

    for match_idx, pack in enumerate(packs, start=1):
        match_label = f"{pack.home.short_name} vs {pack.away.short_name}"
        if abort_reason is not None:
            for lang in langs:
                outcomes.append(
                    SampleOutcome(
                        match_id=pack.match_id,
                        match_label=match_label,
                        competition_code=pack.competition_code,
                        lang=lang,
                        first_try_valid=False,
                        retried=False,
                        domain_violation_first_try=False,
                        domain_violation_after_retry=False,
                        transport_error=True,
                        used_fallback=True,
                        latency_ms=0.0,
                        input_tokens=0,
                        output_tokens=0,
                        why_text=build_deterministic_fallback(pack, lang).why,
                        error_note=abort_reason,
                    )
                )
            continue

        if inter_call_delay_s > 0 and match_idx > 1:
            time.sleep(inter_call_delay_s)
        sys_prompt, usr_prompt = build_trilingual_prompts(pack)
        match_in = 0
        match_out = 0
        match_lat_ms = 0.0
        retried_match = False
        transport_err = False
        err_note_global: str | None = None
        first_valid_by_lang: dict[SupportedLang, bool] = {lg: False for lg in langs}
        dv1_by_lang: dict[SupportedLang, bool] = {lg: False for lg in langs}
        dv2_by_lang: dict[SupportedLang, bool] = {lg: False for lg in langs}
        chosen_valid: dict[SupportedLang, LlmNarrativeOutput] = {}
        err_by_lang: dict[SupportedLang, str | None] = {lg: None for lg in langs}

        try:
            raw_1, u1 = _call_once(sys_prompt, usr_prompt)
            consecutive_transport_errs = 0
            match_in += u1.input_tokens
            match_out += u1.output_tokens
            match_lat_ms += u1.latency_ms
            latencies.append(u1.latency_ms)

            res1 = evaluate_trilingual_llm_output(raw_1, pack)
            for lg in langs:
                if not res1.shared_errors and lg in res1.valid_by_lang:
                    first_valid_by_lang[lg] = True
                else:
                    dv1_by_lang[lg] = True
                    lg_errs = list(res1.shared_errors) + list(res1.per_lang_errors.get(lg, []))
                    err_by_lang[lg] = f"first-try: {'; '.join(lg_errs)}"

            if not res1.shared_errors and all(lg in res1.valid_by_lang for lg in langs):
                chosen_valid = dict(res1.valid_by_lang)
            else:
                retried_match = True
                logger.info(
                    "  [%s][trilingual] %s first-try validation error: %s",
                    client.model_name,
                    pack.match_id,
                    "; ".join(res1.all_errors),
                )
                repair_msg = _build_trilingual_repair_feedback(res1.all_errors)
                raw_2, u2 = _call_once(sys_prompt, usr_prompt, repairs=[(raw_1, repair_msg)])
                match_in += u2.input_tokens
                match_out += u2.output_tokens
                match_lat_ms += u2.latency_ms
                latencies.append(u2.latency_ms)
                res2 = evaluate_trilingual_llm_output(raw_2, pack)
                if not res2.shared_errors and all(lg in res2.valid_by_lang for lg in langs):
                    chosen_valid = dict(res2.valid_by_lang)
                else:
                    v1 = dict(res1.valid_by_lang) if not res1.shared_errors else {}
                    v2 = dict(res2.valid_by_lang) if not res2.shared_errors else {}
                    if v2 and v1:
                        ref_out = next(iter(v2.values()))
                        ref_key = (
                            ref_out.predicted_score.model_dump(),
                            [e.model_dump() for e in ref_out.predicted_scorers],
                        )
                        merged = dict(v2)
                        for lg_k, out_v in v1.items():
                            if (
                                lg_k not in merged
                                and (
                                    out_v.predicted_score.model_dump(),
                                    [e.model_dump() for e in out_v.predicted_scorers],
                                )
                                == ref_key
                            ):
                                merged[lg_k] = out_v
                        chosen_valid = merged
                    else:
                        c1 = sum(1 for lg in langs if lg in v1)
                        c2 = sum(1 for lg in langs if lg in v2)
                        chosen_valid = v2 if c2 >= c1 else v1
                    for lg in langs:
                        if lg not in chosen_valid:
                            dv2_by_lang[lg] = True
                            lg_errs = list(res2.shared_errors) + list(
                                res2.per_lang_errors.get(lg, [])
                            )
                            err_by_lang[lg] = f"retry-failed: {'; '.join(lg_errs)}"
                    logger.warning(
                        "  [%s][trilingual] %s retry validation error: %s",
                        client.model_name,
                        pack.match_id,
                        "; ".join(res2.all_errors),
                    )
        except LlmQuotaExhaustedError as exc:
            transport_err = True
            err_note_global = f"quota-exhausted: {exc}"
            abort_reason = err_note_global
            logger.warning("Aborting remaining calls for %s: %s", client.model_name, exc)
        except LlmTransportError as exc:
            transport_err = True
            consecutive_transport_errs += 1
            err_note_global = f"transport: {exc}"
            if consecutive_transport_errs >= max_consecutive_transport_errors:
                abort_reason = (
                    f"aborted after {consecutive_transport_errs} consecutive transport "
                    f"errors ({exc})"
                )
                logger.warning("Aborting remaining calls for %s: %s", client.model_name, exc)

        in_splits = _split_tokens_across_locales(match_in, len(langs))
        out_splits = _split_tokens_across_locales(match_out, len(langs))
        for idx, lg in enumerate(langs):
            used_fb = lg not in chosen_valid
            why_txt = (
                chosen_valid[lg].why
                if lg in chosen_valid
                else build_deterministic_fallback(pack, lg).why
            )
            outcomes.append(
                SampleOutcome(
                    match_id=pack.match_id,
                    match_label=match_label,
                    competition_code=pack.competition_code,
                    lang=lg,
                    first_try_valid=first_valid_by_lang[lg],
                    retried=retried_match and not first_valid_by_lang[lg],
                    domain_violation_first_try=dv1_by_lang[lg],
                    domain_violation_after_retry=dv2_by_lang[lg],
                    transport_error=transport_err,
                    used_fallback=used_fb,
                    latency_ms=round(match_lat_ms, 1),
                    input_tokens=in_splits[idx],
                    output_tokens=out_splits[idx],
                    why_text=why_txt,
                    error_note=err_note_global or err_by_lang[lg],
                )
            )

        if abort_reason is None and (match_idx % 5 == 0 or match_idx == len(packs)):
            ok_so_far = sum(1 for o in outcomes if not o.used_fallback)
            logger.info(
                "  [%s][trilingual] progress %d/%d matches (%d/%d non-fallback, %d api calls)",
                client.model_name,
                match_idx,
                len(packs),
                ok_so_far,
                len(outcomes),
                api_calls_made,
            )

    n = len(outcomes)
    first_valid = sum(1 for o in outcomes if o.first_try_valid)
    retries = sum(1 for o in outcomes if o.retried)
    dv1 = sum(1 for o in outcomes if o.domain_violation_first_try)
    dv2 = sum(1 for o in outcomes if o.domain_violation_after_retry)
    t_errs = sum(1 for o in outcomes if o.transport_error)
    fbs = sum(1 for o in outcomes if o.used_fallback)
    tot_in = sum(o.input_tokens for o in outcomes)
    tot_out = sum(o.output_tokens for o in outcomes)
    denom = max(1, n - t_errs)
    mean_in = (tot_in / denom) if tot_in > 0 else 0.0
    mean_out = (tot_out / denom) if tot_out > 0 else 0.0
    cost_1k, pricing_note = (
        estimate_cost_per_1000_predictions(
            client.model_name,
            mean_input_tokens=mean_in,
            mean_output_tokens=mean_out,
        )
        if (tot_in > 0 or tot_out > 0)
        else (None, "no successful calls")
    )

    return ModelEvalSummary(
        provider=client.provider_name,
        model_id=client.model_name,
        tier=tier,
        total_predictions=n,
        first_try_valid_count=first_valid,
        first_try_valid_rate=(first_valid / n) if n else 0.0,
        retry_count=retries,
        domain_violations_first_try=dv1,
        domain_violations_after_retry=dv2,
        transport_errors=t_errs,
        final_fallback_count=fbs,
        final_fallback_rate=(fbs / n) if n else 0.0,
        latency_p50_ms=percentile_ms(latencies, 50.0),
        latency_p95_ms=percentile_ms(latencies, 95.0),
        total_input_tokens=tot_in,
        total_output_tokens=tot_out,
        mean_input_tokens=round(mean_in, 1),
        mean_output_tokens=round(mean_out, 1),
        estimated_cost_per_1000_usd=cost_1k,
        pricing_note=pricing_note,
        samples=tuple(outcomes),
        availability_note=abort_reason,
        mode="trilingual",
        api_calls_made=api_calls_made,
    )


def render_eval_markdown(
    *,
    generated_at: str,
    as_of_date: str,
    provider: str,
    listed_models: Sequence[ProviderModelInfo],
    selection: GeminiCandidateSelection | None,
    results: Sequence[ModelEvalSummary],
    winner: ModelEvalSummary | None,
    sample_matches_count: int,
    langs: Sequence[SupportedLang],
    max_why_matches: int = 5,
) -> str:
    """Render ``docs/llm-model-eval.md`` with full metrics table and side-by-side kk/ru samples."""
    lines: list[str] = [
        "# Touchline LLM Model Evaluation Report",
        "",
        f"- **Generated (UTC):** `{generated_at}`",
        f"- **Reference date (`as_of`):** `{as_of_date}`",
        f"- **Provider:** `{provider}`",
        f"- **Sample size:** {sample_matches_count} upcoming matches across Top-5 leagues "
        f"× {len(langs)} locales (`{', '.join(langs)}`) = "
        f"{sample_matches_count * len(langs)} predictions per model",
        "- **Structured output:** Native provider JSON-schema mode (`LlmNarrativeOutput`), "
        "temperature `0.1`, strict domain validator + at most 1 error-feedback retry.",
        "",
        "## 1. Live `list-models` Discovery (Zero Guessed IDs)",
        "",
    ]

    if selection is not None:
        lines.append(f"- **Flash-Lite candidate:** `{selection.flash_lite or 'NONE LISTED'}`")
        lines.append(f"- **Flash candidate:** `{selection.flash or 'NONE LISTED'}`")
        lines.append(f"- **Pro upper-reference candidate:** `{selection.pro or 'NONE LISTED'}`")
        if selection.skipped_expected:
            skipped_fmt = ", ".join(f"`{s}`" for s in selection.skipped_expected)
            lines.append(f"- **Skipped / not listed:** {skipped_fmt}")
        else:
            lines.append("- **Skipped / not listed:** None (all expected candidates present)")
    lines.append(f"- **Total listed `generateContent` models:** {len(listed_models)}")
    lines.append("")

    show_mode_col = any(r.mode != "per_lang" for r in results)
    if show_mode_col:
        lines.extend(
            [
                "## 2. Per-Model Benchmark Metrics",
                "",
                "| Model | Mode | API calls | N | First-try valid (en / kk / ru) | Retries | "
                "Domain viol. (1st / final) | Final fallback | Latency p50 / p95 (ms) | "
                "Mean tokens/pred (in / out) | Est. cost / 1,000 preds | Rule pass |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: "
                "| :---: |",
            ]
        )
    else:
        lines.extend(
            [
                "## 2. Per-Model Benchmark Metrics",
                "",
                "| Model | Tier | N | First-try valid | Retries | Domain viol. (1st / final) | "
                "Final fallback | Latency p50 / p95 (ms) | Mean tokens (in / out) | "
                "Est. cost / 1,000 preds | Rule pass |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
            ]
        )
    for r in results:
        cost_str = (
            f"${r.estimated_cost_per_1000_usd:.3f}"
            if r.estimated_cost_per_1000_usd is not None
            else "N/A"
        )
        pass_ok = (
            r.passes_per_lang_trilingual_gate if r.mode == "trilingual" else r.passes_selection_rule
        )
        pass_mark = "PASS" if pass_ok else "FAIL"
        first_str = (
            f"{r.first_try_valid_count}/{r.total_predictions} ({r.first_try_valid_rate * 100:.1f}%)"
        )
        dv_str = f"{r.domain_violations_first_try} / {r.domain_violations_after_retry}"
        if show_mode_col:
            bd = r.per_lang_first_try_breakdown
            bd_parts = [f"{lg}:{bd[lg][0]}/{bd[lg][1]}" for lg in ("en", "kk", "ru") if lg in bd]
            bd_str = f" ({', '.join(bd_parts)})" if bd_parts else ""
            lines.append(
                f"| `{r.model_id}` | {r.mode} | {r.api_calls_made} | {r.total_predictions} | "
                f"{first_str}{bd_str} | {r.retry_count} | {dv_str} | "
                f"{r.final_fallback_count} ({r.final_fallback_rate * 100:.1f}%) | "
                f"{r.latency_p50_ms:.0f} / {r.latency_p95_ms:.0f} | "
                f"{r.mean_input_tokens:.0f} / {r.mean_output_tokens:.0f} | "
                f"{cost_str} | **{pass_mark}** |"
            )
        else:
            lines.append(
                f"| `{r.model_id}` | {r.tier} | {r.total_predictions} | "
                f"{first_str} | {r.retry_count} | {dv_str} | "
                f"{r.final_fallback_count} ({r.final_fallback_rate * 100:.1f}%) | "
                f"{r.latency_p50_ms:.0f} / {r.latency_p95_ms:.0f} | "
                f"{r.mean_input_tokens:.0f} / {r.mean_output_tokens:.0f} | "
                f"{cost_str} | **{pass_mark}** |"
            )
    lines.append("")

    avail_notes = [r for r in results if r.availability_note]
    if avail_notes:
        lines.append("**Live availability notes:**")
        for r in avail_notes:
            lines.append(f"- `{r.model_id}` ({r.tier}): {r.availability_note}")
        lines.append("")

    lines.extend(["## 3. Selection Decision", ""])
    lines.append(
        "**Rule:** Choose the cheapest candidate with first-try validity `>= 95%`, "
        "`0` domain violations after retry, and `0` final fallbacks."
    )
    lines.append("")
    if winner is not None:
        w_cost = (
            f"${winner.estimated_cost_per_1000_usd:.3f}"
            if winner.estimated_cost_per_1000_usd is not None
            else "N/A"
        )
        lines.append(
            f"- **Selected default model:** `{winner.model_id}` (`{winner.tier}` tier, "
            f"{winner.first_try_valid_rate * 100:.1f}% first-try valid, "
            f"0 final domain violations, 0 fallbacks, p50 `{winner.latency_p50_ms:.0f} ms`, "
            f"est. `{w_cost}` per 1,000 predictions; {winner.pricing_note})."
        )
    else:
        lines.append("- **Selected default model:** None passed all selection gates automatically.")
    lines.append("")

    # Side-by-side "why" samples across models (highlighting kk and ru, plus en)
    lines.extend(["## 4. Side-by-Side `why` Samples (`kk`, `ru`, `en`)", ""])
    if results:
        sample_match_ids: list[tuple[str, str, str]] = []
        seen_mids: set[str] = set()
        seen_comps: set[str] = set()
        # Pick 1 fixture per league first for broad Top-5 variety
        for s in results[0].samples:
            if s.match_id not in seen_mids and s.competition_code not in seen_comps:
                sample_match_ids.append((s.match_id, s.competition_code, s.match_label))
                seen_mids.add(s.match_id)
                seen_comps.add(s.competition_code)
                if len(sample_match_ids) >= max_why_matches:
                    break
        for s in results[0].samples:
            if len(sample_match_ids) >= max_why_matches:
                break
            if s.match_id not in seen_mids:
                sample_match_ids.append((s.match_id, s.competition_code, s.match_label))
                seen_mids.add(s.match_id)

        lookup: dict[tuple[str, str, str, str], SampleOutcome] = {}
        for r in results:
            for s in r.samples:
                lookup[(r.model_id, r.mode, s.match_id, s.lang)] = s

        ordered_langs = [lg for lg in ("kk", "ru", "en") if lg in langs]
        for mid, comp_code, label in sample_match_ids:
            lines.append(f"### [{comp_code}] {label} (`{mid}`)")
            lines.append("")
            for lg in ordered_langs:
                lines.append(f"**Locale `{lg}`**")
                lines.append("")
                for r in results:
                    item = lookup.get((r.model_id, r.mode, mid, lg))
                    if item is None:
                        continue
                    badge = (
                        "fallback"
                        if item.used_fallback
                        else ("retry-ok" if item.retried else "1st-try")
                    )
                    mode_tag = f" [{r.mode}]" if show_mode_col else ""
                    lines.append(
                        f"- **`{r.model_id}`{mode_tag}** ({badge}, {item.latency_ms:.0f} ms): "
                        f"{item.why_text}"
                    )
                lines.append("")

    lines.extend(
        [
            "## 5. Overriding the Model or Switching Providers",
            "",
            "- Override the model at any time via `LLM_MODEL=<model-id>` in `.env` or "
            "GitHub repository variables (`vars.LLM_MODEL`).",
            "- Switch providers via `LLM_PROVIDER` (`gemini`, `openai`, `anthropic`, or "
            "`openai_compatible` + `LLM_BASE_URL`) and supply the matching `LLM_API_KEY` "
            "secret.",
            "- Re-run this benchmark anytime with:",
            "  ```bash",
            "  PYTHONPATH=etl/src .venv/bin/python -m touchline.llm.eval_harness "
            "--as-of 2026-11-29 --sample-size 30 --output docs/llm-model-eval.md",
            "  ```",
            "",
        ]
    )
    return "\n".join(lines)


def _discover_provider_models(
    settings: Settings,
) -> tuple[list[ProviderModelInfo], GeminiCandidateSelection | None]:
    """Query the live provider list-models endpoint using ``LLM_API_KEY`` from ``.env``."""
    client = create_llm_client(settings)
    if client is None:
        raise RuntimeError(
            "LLM_API_KEY is unset. Add LLM_API_KEY=... to local .env before running "
            "touchline.llm.eval_harness."
        )
    try:
        if isinstance(client, GeminiLlmClient):
            models = client.list_models()
            selection = select_gemini_eval_candidates(models)
            return list(selection.all_generate_models), selection
        if isinstance(client, (OpenAiLlmClient, AnthropicLlmClient)):
            return client.list_models(), None
        raise RuntimeError(f"Unsupported client type for list_models: {type(client).__name__}")
    finally:
        client.close()


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(
        description="Touchline live LLM model discovery & 30-match x en/kk/ru evaluation harness"
    )
    parser.add_argument(
        "--list-models-only",
        action="store_true",
        help="Call provider list-models endpoint and print discovered candidates, then exit",
    )
    parser.add_argument(
        "--as-of",
        default=datetime.now(UTC).strftime("%Y-%m-%d"),
        help="Reference UTC date for upcoming fixture sampling (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--sample-size",
        type=int,
        default=30,
        help="Number of upcoming matches to sample across Top-5 leagues (default: 30)",
    )
    parser.add_argument(
        "--horizon-days",
        type=int,
        default=30,
        help="Horizon in days when sampling upcoming matches (default: 30)",
    )
    parser.add_argument(
        "--langs",
        default="en,kk,ru",
        help="Comma-separated locales to benchmark (default: en,kk,ru)",
    )
    parser.add_argument(
        "--models",
        default=None,
        help="Optional comma-separated model IDs (must appear in live list-models)",
    )
    parser.add_argument(
        "--delay-s",
        type=float,
        default=0.0,
        help="Optional inter-call delay in seconds to stay within low RPM free-tier quotas",
    )
    parser.add_argument(
        "--mode",
        choices=("per-lang", "trilingual", "compare"),
        default="per-lang",
        help=(
            "Evaluation call mode: per-lang (3 calls/match), trilingual (1 call/match), "
            "or compare (side-by-side trilingual vs per-lang)"
        ),
    )
    parser.add_argument(
        "--output",
        default=str(DOCS_DIR / "llm-model-eval.md"),
        help="Path to write Markdown evaluation report (default: docs/llm-model-eval.md)",
    )
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    listed, selection = _discover_provider_models(settings)

    print(f"Provider: {settings.llm_provider}")
    print(f"Listed generate-capable models ({len(listed)}):")
    for m in listed:
        print(f"  - {m.model_id} ({m.display_name})")

    if selection is not None:
        print("\nSelected Gemini candidate tiers:")
        print(f"  - flash-lite: {selection.flash_lite or 'NONE LISTED'}")
        print(f"  - flash:      {selection.flash or 'NONE LISTED'}")
        print(f"  - pro:        {selection.pro or 'NONE LISTED'}")
        if selection.skipped_expected:
            print(f"  - skipped/not listed: {', '.join(selection.skipped_expected)}")

    if args.list_models_only:
        return

    listed_ids = {m.model_id for m in listed}
    candidate_pairs: list[tuple[str, str]] = []
    if args.models:
        for raw_id in args.models.split(","):
            mid = raw_id.strip()
            if not mid:
                continue
            if mid not in listed_ids:
                print(f"SKIPPING unlisted model: {mid}")
                continue
            tier = "flash-lite" if "lite" in mid else ("flash" if "flash" in mid else "pro")
            candidate_pairs.append((tier, mid))
    elif selection is not None:
        candidate_pairs = selection.ordered_candidates()
    else:
        candidate_pairs = [("configured", settings.llm_model)]

    if not candidate_pairs:
        raise SystemExit("No valid listed candidate models available to evaluate.")

    parsed_langs: list[SupportedLang] = []
    for raw in args.langs.split(","):
        code = raw.strip()
        if code in SUPPORTED_LANGS:
            parsed_langs.append(code)
    if not parsed_langs:
        parsed_langs = list(SUPPORTED_LANGS)

    store = TouchlineStore(settings.db_path)
    try:
        packs = sample_upcoming_feature_packs(
            store,
            as_of_date=args.as_of,
            sample_size=args.sample_size,
            horizon_days=args.horizon_days,
        )
    finally:
        store.close()

    if not packs:
        raise SystemExit(f"No upcoming fixtures found in {settings.db_path} as of {args.as_of}.")

    league_counts: dict[str, int] = defaultdict(int)
    for p in packs:
        league_counts[p.competition_code] += 1
    logger.info(
        "Sampled %d upcoming matches across leagues: %s",
        len(packs),
        dict(sorted(league_counts.items())),
    )

    modes_to_run: list[str] = ["trilingual", "per-lang"] if args.mode == "compare" else [args.mode]
    results: list[ModelEvalSummary] = []
    for tier, model_id in candidate_pairs:
        for run_mode in modes_to_run:
            logger.info(
                "Evaluating %s (%s, mode=%s) on %d matches x %d langs...",
                model_id,
                tier,
                run_mode,
                len(packs),
                len(parsed_langs),
            )
            client = create_llm_client(settings, model_override=model_id, temperature=0.1)
            assert client is not None
            try:
                if run_mode == "trilingual":
                    summary = evaluate_model_trilingual_on_packs(
                        client,
                        packs,
                        tier=tier,
                        langs=parsed_langs,
                        inter_call_delay_s=args.delay_s,
                    )
                else:
                    summary = evaluate_model_on_packs(
                        client,
                        packs,
                        tier=tier,
                        langs=parsed_langs,
                        inter_call_delay_s=args.delay_s,
                    )
                results.append(summary)
                bd = summary.per_lang_first_try_breakdown
                bd_str = " ".join(
                    f"{lg}={bd[lg][0]}/{bd[lg][1]}" for lg in ("en", "kk", "ru") if lg in bd
                )
                logger.info(
                    "Finished %s [%s]: first_try=%.1f%% (%s) calls=%d retries=%d dv_final=%d "
                    "fallbacks=%d p50=%.0fms p95=%.0fms",
                    model_id,
                    summary.mode,
                    summary.first_try_valid_rate * 100.0,
                    bd_str,
                    summary.api_calls_made,
                    summary.retry_count,
                    summary.domain_violations_after_retry,
                    summary.final_fallback_count,
                    summary.latency_p50_ms,
                    summary.latency_p95_ms,
                )
            finally:
                client.close()

    winner = select_winning_model(results)
    now_iso = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    report_md = render_eval_markdown(
        generated_at=now_iso,
        as_of_date=args.as_of,
        provider=settings.llm_provider,
        listed_models=listed,
        selection=selection,
        results=results,
        winner=winner,
        sample_matches_count=len(packs),
        langs=parsed_langs,
    )
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report_md, encoding="utf-8")
    print(f"\nWrote evaluation report to {out_path}")
    if winner is not None:
        print(f"SELECTED WINNER: {winner.model_id} ({winner.tier})")
    else:
        print("SELECTED WINNER: NONE (no candidate met all selection gates)")


if __name__ == "__main__":
    main(sys.argv[1:])
