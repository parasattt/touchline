"""Phase 3 Prediction, Evaluation, and Static Export CLI pipeline.

Fits the tuned hybrid Dixon-Coles baseline per Top-5 league, computes Form Ratings,
Probable XIs, coherent scorer scenarios, and localized (en/kk/ru) cached predictions
for upcoming fixtures, scores finished predicted matches into ``evaluations``, emits
GitHub Actions step summaries & fail-loud fallback warnings, and exports
contract-validated static JSON under ``data/exports/``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TextIO

from touchline.config import (
    CURRENT_SEASON,
    PRIMARY_COMPETITIONS,
    TOP5_COMPETITIONS,
    UEFA_COMPETITIONS,
    Settings,
)
from touchline.db.store import TouchlineStore
from touchline.elo import compute_chronological_elo
from touchline.export import DEFAULT_EXPORTS_DIR, export_static_site
from touchline.llm import (
    PREDICTION_VERSION,
    SUPPORTED_LANGS,
    LlmClient,
    SupportedLang,
    create_llm_client,
    generate_trilingual_prediction,
)
from touchline.models.backtest import (
    TUNED_ELO_CONFIG,
    TUNED_HYBRID_CONFIG,
    _load_xg_and_offline_odds,
    load_elo_match_inputs,
)
from touchline.models.dixon_coles import TouchlineDixonColesModel, TrainingMatch
from touchline.models.evaluate import evaluate_finished_predictions
from touchline.models.feature_pack import (
    build_match_feature_pack,
    resolve_player_history_seasons,
)
from touchline.models.form_rating import compute_form_ratings, load_appearances_from_store
from touchline.models.scorer_allocator import load_goal_timings_from_store

logger = logging.getLogger("touchline.predict_pipeline")

FALLBACK_WARNING_THRESHOLD = 0.10


@dataclass(frozen=True)
class UpcomingFixture:
    """Scheduled fixture queued globally in nearest-kickoff-first order across all leagues."""

    match_id: str
    competition_id: str
    match_date: str
    kickoff_utc: str


def collect_upcoming_fixtures_chronological(
    store: TouchlineStore,
    *,
    competition_ids: Sequence[str],
    season_id: str,
    as_of_date: str,
    horizon_days: int,
) -> list[UpcomingFixture]:
    """Return upcoming fixtures across ``competition_ids`` sorted globally nearest-kickoff-first."""
    if not competition_ids:
        return []
    horizon_end = (date.fromisoformat(as_of_date) + timedelta(days=horizon_days)).isoformat()
    placeholders = ",".join("?" for _ in competition_ids)
    rows = store.conn.execute(
        f"""
        SELECT match_id, competition_id, match_date, kickoff_utc
        FROM matches
        WHERE competition_id IN ({placeholders})
          AND season_id = ?
          AND status IN ('SCHEDULED', 'TIMED', 'POSTPONED')
          AND match_date >= ?
          AND match_date <= ?
        ORDER BY match_date ASC, kickoff_utc ASC, match_id ASC
        """,
        [*competition_ids, season_id, as_of_date, horizon_end],
    ).fetchall()
    return [
        UpcomingFixture(
            match_id=str(r["match_id"]),
            competition_id=str(r["competition_id"]),
            match_date=str(r["match_date"]),
            kickoff_utc=str(r["kickoff_utc"]),
        )
        for r in rows
    ]


def emit_step_summary_and_warnings(
    *,
    as_of_date: str,
    model_used: str,
    predicted_matches: int,
    llm_calls_made: int,
    llm_generated: int,
    cache_hits: int,
    fallback_generated: int,
    cached_fallbacks: int,
    evaluated_predictions: int,
    max_llm_calls: int | None = None,
    budget_exhausted: bool = False,
    quota_exhausted: bool = False,
    budget_deferred_fallbacks: int = 0,
    step_summary_path: Path | None = None,
    annotation_stream: TextIO | None = None,
) -> tuple[float, bool]:
    """Write telemetry to ``GITHUB_STEP_SUMMARY`` and emit ``::warning::`` if fallback > 10%.

    Returns ``(effective_fallback_rate, warning_emitted)``.
    """
    total_localized = cache_hits + llm_generated + fallback_generated
    total_fallbacks = fallback_generated + cached_fallbacks
    fresh_attempts = llm_generated + fallback_generated

    overall_fallback_rate = (total_fallbacks / total_localized) if total_localized > 0 else 0.0
    fresh_fallback_rate = (fallback_generated / fresh_attempts) if fresh_attempts > 0 else 0.0
    effective_rate = max(overall_fallback_rate, fresh_fallback_rate)

    warning_emitted = total_localized > 0 and effective_rate > FALLBACK_WARNING_THRESHOLD
    warning_msg = (
        f"LLM fallback rate {effective_rate * 100:.1f}% exceeded 10.0% threshold "
        f"(model={model_used}, fresh_fallbacks={fallback_generated}/{fresh_attempts}, "
        f"total_fallbacks={total_fallbacks}/{total_localized}, calls_made={llm_calls_made}, "
        f"budget_capped={budget_deferred_fallbacks}, quota_exhausted={quota_exhausted})."
    )
    if warning_emitted:
        logger.warning(warning_msg)
        stream = annotation_stream if annotation_stream is not None else sys.stdout
        print(
            f"::warning title=Touchline LLM fallback rate exceeded 10%::{warning_msg}", file=stream
        )

    target_path = step_summary_path
    if target_path is None:
        env_summary = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
        if env_summary:
            target_path = Path(env_summary)

    if target_path is not None:
        status_badge = "WARNING (>10% fallback)" if warning_emitted else "OK"
        budget_display = (
            f"{llm_calls_made} / {max_llm_calls}" + (" (reached)" if budget_exhausted else "")
            if max_llm_calls is not None
            else "unlimited"
        )
        lines = [
            f"### Touchline Prediction Run (`as_of={as_of_date}`)",
            "",
            "| Metric | Value |",
            "| --- | --- |",
            f"| Model used | `{model_used}` |",
            f"| Upcoming matches processed | {predicted_matches} |",
            f"| LLM API calls made | {llm_calls_made} |",
            f"| LLM call budget | {budget_display} |",
            f"| Quota exhausted (HTTP 429 hard cap) | {'yes' if quota_exhausted else 'no'} |",
            f"| LLM predictions generated | {llm_generated} |",
            f"| SQLite cache hits | {cache_hits} |",
            f"| Fallback count (fresh / total) | {fallback_generated} / {total_fallbacks} |",
            f"| Budget/horizon-capped fallbacks | {budget_deferred_fallbacks} |",
            f"| Fallback rate | {effective_rate * 100:.1f}% ({status_badge}) |",
            f"| Finished predictions evaluated | {evaluated_predictions} |",
            "",
        ]
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with target_path.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    return effective_rate, warning_emitted


def run_prediction_and_evaluation_pipeline(
    store: TouchlineStore,
    settings: Settings,
    *,
    as_of_date: str = "2026-11-28",
    horizon_days: int = 18,
    llm_horizon_days: int | None = None,
    max_llm_calls: int | None = None,
    langs: Sequence[SupportedLang] = SUPPORTED_LANGS,
    export_json: bool = True,
    exports_dir: Path = DEFAULT_EXPORTS_DIR,
    season_id: str = CURRENT_SEASON,
    force_refresh: bool = False,
    now_utc: datetime | None = None,
    llm_client: LlmClient | None = None,
    step_summary_path: Path | None = None,
    annotation_stream: TextIO | None = None,
    single_call_trilingual: bool | None = None,
) -> dict[str, int]:
    """Evaluate finished predictions, generate cached upcoming predictions, and export JSON.

    Upcoming fixtures across all fitted Top-5 leagues are processed globally in
    nearest-kickoff-first order so a tight ``max_llm_calls`` budget or provider quota
    always prioritizes the next matchday/matchweek across all 5 leagues.
    """
    eff_max_calls = max_llm_calls if max_llm_calls is not None else settings.llm_max_calls_per_run
    eff_single_call = (
        single_call_trilingual
        if single_call_trilingual is not None
        else settings.llm_single_call_trilingual
    )
    if eff_max_calls is not None and eff_max_calls < 0:
        raise ValueError(f"max_llm_calls must be >= 0 (got {eff_max_calls})")
    if llm_horizon_days is not None and llm_horizon_days < 0:
        raise ValueError(f"llm_horizon_days must be >= 0 (got {llm_horizon_days})")

    logger.info(
        "Running Phase 3 prediction & evaluation pipeline as_of=%s (horizon=%dd, max_llm_calls=%s)",
        as_of_date,
        horizon_days,
        eff_max_calls if eff_max_calls is not None else "unlimited",
    )
    # Score newly finished pre-match predictions FIRST so any recent misses immediately
    # feed into upcoming MatchFeaturePack.prediction_feedback on the same pipeline run.
    evals = evaluate_finished_predictions(store)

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

    eff_llm_horizon = (
        horizon_days if llm_horizon_days is None else min(horizon_days, llm_horizon_days)
    )
    llm_horizon_end = (date.fromisoformat(as_of_date) + timedelta(days=eff_llm_horizon)).isoformat()

    owns_client = llm_client is None
    client = llm_client if llm_client is not None else create_llm_client(settings)
    model_used = (
        f"{client.provider_name}:{client.model_name}"
        if client is not None and client.is_configured
        else f"deterministic_fallback(unconfigured:{settings.llm_provider}:{settings.llm_model})"
    )

    generated_matches = 0
    cache_hits = 0
    cached_fallbacks = 0
    llm_generated = 0
    llm_calls_made = 0
    fallbacks = 0
    budget_deferred_fallbacks = 0
    remaining_budget: int | None = eff_max_calls
    budget_exhausted = eff_max_calls == 0
    quota_exhausted = False

    try:
        # 1. Fit statistical baseline models for all Top-5 leagues first
        models_by_comp: dict[str, TouchlineDixonColesModel] = {}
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

        # 1b. Fit unified pan-European model for UEFA competitions (CL / EL / ECL) across
        # all Top-5 + UEFA historical matches so cross-league clubs share one connected graph.
        primary_comp_ids = {c.competition_id for c in PRIMARY_COMPETITIONS}
        uefa_comp_ids = {c.competition_id for c in UEFA_COMPETITIONS}
        has_uefa_history = any(
            m.competition_id in uefa_comp_ids and m.match_date < as_of_date for m in all_elo
        )
        if has_uefa_history:
            euro_hist = [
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
                if m.competition_id in primary_comp_ids and m.match_date < as_of_date
            ]
            if len(euro_hist) >= 30:
                euro_model = TouchlineDixonColesModel.fit(
                    euro_hist, as_of_date=as_of_date, config=TUNED_HYBRID_CONFIG
                )
                for comp in UEFA_COMPETITIONS:
                    models_by_comp[comp.competition_id] = euro_model

        # 2. Collect ALL upcoming fixtures across all fitted leagues sorted nearest-kickoff-first
        upcoming = collect_upcoming_fixtures_chronological(
            store,
            competition_ids=list(models_by_comp.keys()),
            season_id=season_id,
            as_of_date=as_of_date,
            horizon_days=horizon_days,
        )

        # 3. Process fixtures chronologically while enforcing budget & hard quota short-circuit
        for fixture in upcoming:
            pack = build_match_feature_pack(
                store,
                match_id=fixture.match_id,
                baseline_model=models_by_comp[fixture.competition_id],
                all_appearances=apps,
                form_ratings=ratings,
                goal_timings=timings,
                as_of_date=as_of_date,
                now_utc=now_utc,
            )

            if force_refresh:
                uncached_langs = len(langs)
            else:
                uncached_langs = 0
                for lang in langs:
                    cached_row = store.get_cached_prediction(
                        match_id=pack.match_id,
                        inputs_hash=pack.inputs_hash,
                        lang=lang,
                        version=PREDICTION_VERSION,
                    )
                    if cached_row is None:
                        uncached_langs += 1
                    else:
                        saved = json.loads(str(cached_row["payload_json"]))
                        used_fb = bool(saved.get("used_fallback", False))
                        raw_src = saved.get("why_source")
                        is_tpl = (raw_src == "template") or (raw_src is None and used_fb)
                        if is_tpl:
                            # Cached template fallbacks from prior budget-capped runs remain
                            # eligible to upgrade to live LLM once fresh budget is available.
                            uncached_langs += 1

            within_llm_horizon = fixture.match_date <= llm_horizon_end
            has_live_client = client is not None and client.is_configured
            deferred_by_budget_or_horizon = False
            calls_needed = 1 if (eff_single_call and uncached_langs >= 2) else uncached_langs

            if not has_live_client or quota_exhausted or not within_llm_horizon:
                match_client: LlmClient | None = None
                if has_live_client and not quota_exhausted and not within_llm_horizon:
                    deferred_by_budget_or_horizon = True
            elif (
                calls_needed > 0
                and remaining_budget is not None
                and remaining_budget < calls_needed
            ):
                if not budget_exhausted:
                    logger.info(
                        "LLM call budget reached (remaining=%d < needed=%d for %s); "
                        "remaining distant fixtures will use cached LLM or deterministic fallback.",
                        remaining_budget,
                        calls_needed,
                        fixture.match_id,
                    )
                budget_exhausted = True
                match_client = None
                deferred_by_budget_or_horizon = True
            else:
                match_client = client

            trilingual = generate_trilingual_prediction(
                store,
                pack,
                langs=langs,
                client=match_client,
                force_refresh=force_refresh,
                max_llm_calls=remaining_budget if match_client is not None else 0,
                preserve_cached_llm_on_skip=True,
                retry_cached_fallback=True,
                single_call_trilingual=eff_single_call,
            )
            generated_matches += 1
            for gp in trilingual.by_lang.values():
                llm_calls_made += gp.llm_calls_made
                if remaining_budget is not None:
                    remaining_budget = max(0, remaining_budget - gp.llm_calls_made)
                if gp.quota_exhausted:
                    quota_exhausted = True
                if gp.cache_hit:
                    cache_hits += 1
                    if gp.used_fallback:
                        cached_fallbacks += 1
                elif gp.used_fallback:
                    fallbacks += 1
                    if deferred_by_budget_or_horizon or (
                        remaining_budget is not None
                        and remaining_budget == 0
                        and not quota_exhausted
                    ):
                        budget_deferred_fallbacks += 1
                else:
                    llm_generated += 1

            if remaining_budget is not None and remaining_budget == 0:
                budget_exhausted = True
    finally:
        if owns_client and client is not None:
            client.close()

    export_counts: dict[str, int] = {}
    if export_json:
        export_counts = export_static_site(store, exports_dir)

    emit_step_summary_and_warnings(
        as_of_date=as_of_date,
        model_used=model_used,
        predicted_matches=generated_matches,
        llm_calls_made=llm_calls_made,
        llm_generated=llm_generated,
        cache_hits=cache_hits,
        fallback_generated=fallbacks,
        cached_fallbacks=cached_fallbacks,
        evaluated_predictions=len(evals),
        max_llm_calls=eff_max_calls,
        budget_exhausted=budget_exhausted,
        quota_exhausted=quota_exhausted,
        budget_deferred_fallbacks=budget_deferred_fallbacks,
        step_summary_path=step_summary_path,
        annotation_stream=annotation_stream,
    )

    summary = {
        "predicted_matches": generated_matches,
        "cache_hits": cache_hits,
        "llm_calls_made": llm_calls_made,
        "llm_generated": llm_generated,
        "fallback_generated": fallbacks,
        "cached_fallbacks": cached_fallbacks,
        "budget_deferred_fallbacks": budget_deferred_fallbacks,
        "budget_exhausted": int(budget_exhausted),
        "quota_exhausted": int(quota_exhausted),
        "evaluated_predictions": len(evals),
        **{f"exported_{k}": v for k, v in export_counts.items()},
    }
    logger.info("Phase 3 prediction/evaluation pipeline summary: %s", summary)
    return summary


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(description="Touchline Phase 3 Prediction & Evaluation CLI")
    parser.add_argument("--as-of", default="2026-11-28", help="Reference UTC date (YYYY-MM-DD)")
    parser.add_argument(
        "--horizon-days",
        type=int,
        default=18,
        help="Generate predictions for fixtures within N days of --as-of (default: 18)",
    )
    parser.add_argument(
        "--llm-horizon-days",
        type=int,
        default=None,
        help="Shorter day window for live LLM calls (baseline still covers --horizon-days)",
    )
    parser.add_argument(
        "--max-llm-calls",
        type=int,
        default=None,
        help="Cap live LLM network calls per run (cache hits excluded; env LLM_MAX_CALLS_PER_RUN)",
    )
    parser.add_argument(
        "--langs",
        default="en,kk,ru",
        help="Comma-separated languages to generate (default: en,kk,ru)",
    )
    parser.add_argument("--skip-export", action="store_true", help="Skip static JSON export")
    parser.add_argument(
        "--force-refresh", action="store_true", help="Bypass SQLite prediction cache"
    )
    parser.add_argument(
        "--now-utc",
        default=None,
        help="Optional reference UTC timestamp (ISO-8601) for T-24h / T-1h cache windowing",
    )
    parser.add_argument(
        "--single-call-trilingual",
        action="store_true",
        default=None,
        help="Generate en/kk/ru in 1 LLM call/match (env LLM_SINGLE_CALL_TRILINGUAL)",
    )
    parser.add_argument(
        "--per-lang-calls",
        action="store_false",
        dest="single_call_trilingual",
        help="Force 3 separate per-language LLM calls per match",
    )
    args = parser.parse_args(argv)

    parsed_langs: list[SupportedLang] = []
    for raw in args.langs.split(","):
        code = raw.strip()
        if code in SUPPORTED_LANGS:
            parsed_langs.append(code)

    now_dt: datetime
    if args.now_utc:
        now_dt = datetime.fromisoformat(args.now_utc.replace("Z", "+00:00"))
        if now_dt.tzinfo is None:
            now_dt = now_dt.replace(tzinfo=UTC)
    else:
        now_dt = datetime.now(UTC)

    settings = Settings.from_env()
    store = TouchlineStore(settings.db_path)
    try:
        summary = run_prediction_and_evaluation_pipeline(
            store,
            settings,
            as_of_date=args.as_of,
            horizon_days=args.horizon_days,
            llm_horizon_days=args.llm_horizon_days,
            max_llm_calls=args.max_llm_calls,
            langs=parsed_langs or SUPPORTED_LANGS,
            export_json=not args.skip_export,
            force_refresh=args.force_refresh,
            now_utc=now_dt,
            single_call_trilingual=args.single_call_trilingual,
        )
        print("Prediction & evaluation completed:", summary)
    finally:
        store.close()


if __name__ == "__main__":
    main(sys.argv[1:])
