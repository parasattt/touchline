"""LLM narrative generation orchestrator: prompt grounding, 1 retry, fallback, SQLite cache."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from touchline.db.store import TouchlineStore
from touchline.llm.client import LlmClient, LlmQuotaExhaustedError, LlmTransportError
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
from touchline.models.confidence import (
    classify_confidence_tier,
    compute_scoreline_entropy,
    resolve_predicted_score_probability,
)
from touchline.models.feature_pack import MatchFeaturePack

logger = logging.getLogger(__name__)

PROMPT_VERSION = "v1.1"
PREDICTION_VERSION = "v1"
WhySource = Literal["llm", "template"]

_LANG_NAMES: dict[SupportedLang, str] = {
    "en": "English",
    "kk": "Kazakh (Cyrillic script)",
    "ru": "Russian",
}


@dataclass(frozen=True)
class GeneratedPrediction:
    """Single cached or newly generated localized match prediction."""

    prediction_id: str
    match_id: str
    lang: SupportedLang
    inputs_hash: str
    generated_at: str
    model: str
    prompt_version: str
    used_fallback: bool
    retry_count: int
    cache_hit: bool
    output: LlmNarrativeOutput
    why_source: WhySource = "template"
    llm_calls_made: int = 0
    quota_exhausted: bool = False


@dataclass(frozen=True)
class TrilingualPredictionResult:
    """Merged en/kk/ru localized predictions assembled into the v1 match contract block."""

    match_id: str
    inputs_hash: str
    by_lang: dict[SupportedLang, GeneratedPrediction]
    contract_prediction: dict[str, Any]


def build_prompts(pack: MatchFeaturePack, lang: SupportedLang) -> tuple[str, str]:
    """Build strict grounded system & user prompts for a single language."""
    lang_label = _LANG_NAMES[lang]
    illustrative_phrase = {
        "en": "illustrative scenario",
        "ru": "иллюстративный сценарий",
        "kk": "иллюстративті сценарий",
    }[lang]
    det_tier = str(pack.baseline.get("confidence_tier") or "low")
    system_prompt = (
        "You are Touchline's football match analyst. Return ONLY a single valid JSON object "
        "matching the exact schema requested. Never invent statistics, injuries, or players "
        "outside the provided feature pack. Never mention bookmakers, odds, or betting. "
        "Never add confidence or confidence_tier keys (confidence is strictly deterministic). "
        "Hard invariants:\n"
        "1. predicted_score MUST be one of baseline.top_scorelines (top 5).\n"
        "2. probabilities MUST be copied verbatim from baseline.probabilities.\n"
        "3. predicted_scorers MUST contain exact goal counts matching predicted_score for home "
        "and away, using ONLY player_id/player_name present in lineups or top_scorer_candidates, "
        "sorted chronologically with minute in 1..90 and added_time null or 1..5 (total <= 95). "
        "If a side has no lineups and empty top_scorer_candidates (e.g. MW1 or newly promoted "
        "club), emit 0 scorer events for that side — NEVER invent player IDs or names.\n"
        f"4. Write key_factors[*].label and why strictly in {lang_label}. "
        "Each key_factors[*].label MUST be a short UI chip (2-6 words, strictly <= 60 characters, "
        "2-4 chips total) with a unique ASCII snake_case id (e.g. home_edge, form_gap). "
        "Write why as 2-3 crisp plain-language sentences (<= 500 characters) citing concrete "
        "grounded facts from the feature pack. Avoid betting/wagering terminology (including "
        "idioms like 'ставка' in Russian). When keeping baseline.predicted_score, reuse the exact "
        "predicted_scorers list from the feature pack verbatim.\n"
        f"5. Honest framing (REQUIRED): In why, cite the baseline outcome probabilities as '%' "
        f"percentages, stay consistent with the deterministic confidence tier ('{det_tier}'), and "
        f"explicitly describe projected scorers/minutes using the phrase '{illustrative_phrase}'. "
        "For 'low' and 'medium' confidence, NEVER use certainty language ('will win', "
        "'guaranteed', 'certain', 'no doubt', 'точно победит', 'гарантированно', 'сөзсіз жеңеді', "
        "'кепілді').\n"
        "6. If recent_prediction_feedback is non-null and records recent missed predictions or "
        "goal-scoring bias for either club, learn from those misses by choosing a calibrated "
        "scoreline inside baseline.top_scorelines and noting upset/vulnerability risk in why "
        "(while keeping probabilities copied verbatim from baseline)."
    )
    payload = pack.to_llm_prompt_dict()
    base_p = pack.baseline["probabilities"]
    h_pct = round(float(base_p["home_win"]) * 100)
    d_pct = round(float(base_p["draw"]) * 100)
    a_pct = round(float(base_p["away_win"]) * 100)
    user_prompt = (
        f"Target language: {lang_label} (code: {lang}).\n"
        f"Mandatory `why` checklist: (a) cite baseline probabilities with '%' "
        f"(home {h_pct}%, draw {d_pct}%, away {a_pct}%), "
        f"(b) align tone with deterministic confidence_tier='{det_tier}' "
        "(never use certainty language if low or medium), "
        f"(c) include the exact phrase '{illustrative_phrase}' for projected scorers/minutes.\n"
        "Required JSON schema:\n"
        '{"predicted_score": {"home": int, "away": int}, '
        '"probabilities": {"home_win": float, "draw": float, "away_win": float}, '
        '"predicted_scorers": [{"player_id": str, "player_name": str, "team": "home"|"away", '
        '"minute": int, "added_time": int|null, "confidence": float}], '
        '"key_factors": [{"id": str, "label": str}], '
        '"why": str}\n\n'
        "Grounded feature pack (use ONLY these facts):\n"
        f"{json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}"
    )
    return system_prompt, user_prompt


def _build_repair_feedback(errors: list[str], lang: SupportedLang) -> str:
    bullet_list = "\n".join(f"- {e}" for e in errors)
    return (
        "Your previous JSON failed strict validation with these exact errors:\n"
        f"{bullet_list}\n\n"
        f"Fix every error above and return ONLY the corrected JSON object in {_LANG_NAMES[lang]}."
    )


def build_trilingual_prompts(pack: MatchFeaturePack) -> tuple[str, str]:
    """Build strict grounded system & user prompts returning en, kk, and ru in ONE call."""
    det_tier = str(pack.baseline.get("confidence_tier") or "low")
    system_prompt = (
        "You are Touchline's football match analyst. Return ONLY a single valid JSON object "
        "matching the exact trilingual schema requested (en, kk, and ru together in one response). "
        "Never invent statistics, injuries, or players outside the provided feature pack. "
        "Never mention bookmakers, odds, or betting in any language. "
        "Never add confidence or confidence_tier keys (confidence is strictly deterministic). "
        "Hard invariants:\n"
        "1. predicted_score MUST be one of baseline.top_scorelines (top 5).\n"
        "2. probabilities MUST be copied verbatim from baseline.probabilities.\n"
        "3. predicted_scorers MUST contain exact goal counts matching predicted_score for home "
        "and away, using ONLY player_id/player_name present in lineups or top_scorer_candidates, "
        "sorted chronologically with minute in 1..90 and added_time null or 1..5 (total <= 95). "
        "If a side has no lineups and empty top_scorer_candidates (e.g. MW1 or newly promoted "
        "club), emit 0 scorer events for that side — NEVER invent player IDs or names. "
        "When keeping baseline.predicted_score, reuse the exact predicted_scorers list from the "
        "feature pack verbatim.\n"
        "4. Produce 2-4 key_factors with unique ASCII snake_case ids (e.g. home_edge, form_gap) "
        "and localized short UI chip labels (2-6 words, strictly <= 60 chars) in ALL three keys: "
        "label.en (English), label.kk (natural Kazakh in Cyrillic script), and label.ru (Russian). "
        "Write why.en, why.kk, and why.ru independently as 2-3 crisp natural sentences "
        "(each <= 500 characters) citing concrete grounded facts from the feature pack. "
        "Do NOT mix languages (no English phrases inside why.kk or why.ru; write proper Kazakh "
        "Cyrillic in why.kk). Avoid betting/wagering terminology in all languages (including "
        "idioms like 'ставка' in Russian or 'бәс тігу' in Kazakh).\n"
        "5. Honest framing (REQUIRED in EVERY language — en, kk, AND ru): In EACH of why.en, "
        "why.kk, and why.ru, (a) cite the baseline outcome probabilities with '%' percentages, "
        f"(b) stay consistent with deterministic confidence_tier='{det_tier}', and "
        "(c) explicitly include the exact localized illustrative phrase: "
        "'illustrative scenario' in why.en, 'иллюстративті сценарий' in why.kk, and "
        "'иллюстративный сценарий' in why.ru. "
        "For 'low' and 'medium' confidence, NEVER use certainty language in ANY locale "
        "('will win', 'guaranteed', 'certain', 'no doubt', 'точно победит', 'гарантированно', "
        "'несомненно', 'без сомнений', 'сөзсіз', 'кепілді', 'күмәнсіз').\n"
        "6. If recent_prediction_feedback is non-null and records recent missed predictions or "
        "goal-scoring bias for either club, learn from those misses by choosing a calibrated "
        "scoreline inside baseline.top_scorelines and noting upset/vulnerability risk in why "
        "(while keeping probabilities copied verbatim from baseline)."
    )
    payload = pack.to_llm_prompt_dict()
    base_p = pack.baseline["probabilities"]
    h_pct = round(float(base_p["home_win"]) * 100)
    d_pct = round(float(base_p["draw"]) * 100)
    a_pct = round(float(base_p["away_win"]) * 100)
    user_prompt = (
        "Target languages: English (en), Kazakh Cyrillic (kk), and Russian (ru) — ALL THREE "
        "in one JSON response.\n"
        "Mandatory checklist (follow strictly to avoid validation failure):\n"
        f"(a) copy baseline.probabilities verbatim and cite them with '%' in EACH of "
        f"why.en, why.kk, why.ru (home {h_pct}%, draw {d_pct}%, away {a_pct}%),\n"
        "(b) when keeping baseline.predicted_score, copy feature-pack predicted_scorers verbatim "
        "(exact player_id, player_name, team, minute — never change a player's team),\n"
        "(c) keep EACH of why.en, why.kk, and why.ru concise (2-3 short sentences, strictly "
        "<= 420 characters each, never exceeding 500 characters),\n"
        f"(d) align tone with deterministic confidence_tier='{det_tier}' — if 'low' or 'medium', "
        "NEVER use words like 'certain', 'certainly', 'guaranteed', 'will win', 'no doubt', "
        "'высокая уверенность', 'точно победит', 'гарантированно', 'несомненно', 'сөзсіз', "
        "'кепілді' anywhere in en, kk, or ru (even negated),\n"
        "(e) include the EXACT verbatim phrase 'illustrative scenario' in why.en, "
        "'иллюстративті сценарий' in why.kk (Kazakh), and 'иллюстративный сценарий' in why.ru "
        "(Russian — never write Kazakh 'иллюстративті' inside why.ru).\n"
        "Required JSON schema:\n"
        '{"predicted_score": {"home": int, "away": int}, '
        '"probabilities": {"home_win": float, "draw": float, "away_win": float}, '
        '"predicted_scorers": [{"player_id": str, "player_name": str, "team": "home"|"away", '
        '"minute": int, "added_time": int|null, "confidence": float}], '
        '"key_factors": [{"id": str, "label": {"en": str, "kk": str, "ru": str}}], '
        '"why": {"en": str, "kk": str, "ru": str}}\n\n'
        "Grounded feature pack (use ONLY these facts):\n"
        f"{json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}"
    )
    return system_prompt, user_prompt


def _build_trilingual_repair_feedback(errors: list[str]) -> str:
    bullet_list = "\n".join(f"- {e}" for e in errors)
    return (
        "Your previous trilingual JSON failed strict validation with these exact errors:\n"
        f"{bullet_list}\n\n"
        "Fix EVERY error above while keeping all valid locales (en, kk, ru) intact and return "
        "ONLY the corrected trilingual JSON object."
    )


def _try_reuse_valid_prior_llm_prediction(
    store: TouchlineStore,
    pack: MatchFeaturePack,
    *,
    lang: SupportedLang,
    version: str,
) -> tuple[LlmNarrativeOutput, str, str] | None:
    """Return ``(validated_output, model_tag, prompt_version)`` if a prior LLM narrative still
    satisfies 100% of current ``pack`` invariants (probabilities, scoreline, squad, framing).
    """
    latest = store.get_latest_predictions_for_match(pack.match_id, version=version).get(lang)
    if latest is None:
        return None
    try:
        saved = json.loads(str(latest["payload_json"]))
    except ValueError:
        return None
    used_fb = bool(saved.get("used_fallback", False))
    raw_src = saved.get("why_source")
    is_llm = (raw_src == "llm") or (raw_src is None and not used_fb)
    if not is_llm or not isinstance(saved.get("output"), dict):
        return None
    try:
        validated = validate_llm_output_against_feature_pack(
            json.dumps(saved["output"], ensure_ascii=False), pack, lang
        )
    except LlmValidationError:
        return None
    return validated, str(latest["model"]), str(latest["prompt_version"])


def generate_localized_prediction(
    store: TouchlineStore,
    pack: MatchFeaturePack,
    *,
    lang: SupportedLang = "en",
    client: LlmClient | None = None,
    version: str = PREDICTION_VERSION,
    prompt_version: str = PROMPT_VERSION,
    force_refresh: bool = False,
    generated_at: str | None = None,
    allow_retry: bool = True,
    preserve_cached_llm_on_skip: bool = False,
    retry_cached_fallback: bool = False,
) -> GeneratedPrediction:
    """Generate or fetch cached localized prediction by ``(match_id, inputs_hash, lang)``.

    Workflow:
    1. Check SQLite ``predictions`` cache by ``(match_id, inputs_hash, lang, version)``.
    2. If configured ``client`` is present, request JSON and validate strictly against ``pack``.
    3. On validation failure, perform **at most 1 error-feedback retry** with exact errors
       (unless ``allow_retry=False`` due to remaining call budget).
    4. If client is absent, quota-exhausted, errors out, or retry fails validation, reuse a
       prior validated ``why_source='llm'`` narrative when ``preserve_cached_llm_on_skip=True``
       (if it still satisfies every current ``pack`` invariant), else fall back deterministically.
    5. Persist validated payload in SQLite cache and return.
    """
    if not force_refresh:
        cached = store.get_cached_prediction(
            match_id=pack.match_id,
            inputs_hash=pack.inputs_hash,
            lang=lang,
            version=version,
        )
        if cached is not None:
            saved = json.loads(str(cached["payload_json"]))
            output = LlmNarrativeOutput.model_validate(saved["output"])
            used_fb = bool(saved.get("used_fallback", False))
            raw_src = saved.get("why_source")
            why_src: WhySource = (
                "llm"
                if raw_src == "llm"
                else ("template" if raw_src == "template" else ("template" if used_fb else "llm"))
            )
            should_upgrade_template = (
                retry_cached_fallback
                and why_src == "template"
                and client is not None
                and client.is_configured
            )
            if not should_upgrade_template:
                return GeneratedPrediction(
                    prediction_id=str(cached["prediction_id"]),
                    match_id=pack.match_id,
                    lang=lang,
                    inputs_hash=pack.inputs_hash,
                    generated_at=str(cached["generated_at"]),
                    model=str(cached["model"]),
                    prompt_version=str(cached["prompt_version"]),
                    used_fallback=used_fb,
                    retry_count=int(saved.get("retry_count", 0)),
                    cache_hit=True,
                    output=output,
                    why_source=why_src,
                    llm_calls_made=0,
                    quota_exhausted=False,
                )

    now_utc = generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    pred_id = f"pred-{pack.match_id}-{pack.inputs_hash[:12]}-{lang}-{version}"

    used_fallback = False
    retry_count = 0
    llm_calls_made = 0
    quota_exhausted = False
    reused_prior_llm = False
    eff_prompt_version = prompt_version
    model_tag = "deterministic_fallback"
    validated: LlmNarrativeOutput | None = None

    def _invoke_client(
        llm_client: LlmClient,
        *,
        sys_prompt: str,
        usr_prompt: str,
        repairs: list[tuple[str, str]] | None = None,
    ) -> str:
        if getattr(llm_client, "supports_response_schema", False):
            # Provider adapters accept native structured-output JSON schema directly.
            gen_fn: Any = llm_client.generate_json
            return str(
                gen_fn(
                    system_prompt=sys_prompt,
                    user_prompt=usr_prompt,
                    repair_turns=repairs,
                    response_schema=build_narrative_json_schema(),
                )
            )
        return str(
            llm_client.generate_json(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                repair_turns=repairs,
            )
        )

    if client is not None and client.is_configured:
        system_prompt, user_prompt = build_prompts(pack, lang)
        provider_model = f"{client.provider_name}:{client.model_name}"
        try:
            llm_calls_made += 1
            raw_first = _invoke_client(
                client,
                sys_prompt=system_prompt,
                usr_prompt=user_prompt,
            )
            try:
                validated = validate_llm_output_against_feature_pack(raw_first, pack, lang)
                model_tag = provider_model
            except LlmValidationError as first_err:
                if not allow_retry:
                    logger.warning(
                        "LLM output for %s (%s) failed validation (%s); retry skipped due to "
                        "remaining call budget, falling back deterministically.",
                        pack.match_id,
                        lang,
                        first_err,
                    )
                    used_fallback = True
                    model_tag = f"deterministic_fallback(budget:{provider_model})"
                else:
                    retry_count = 1
                    logger.warning(
                        "LLM output for %s (%s) failed validation (%s); attempting 1 retry.",
                        pack.match_id,
                        lang,
                        first_err,
                    )
                    repair_msg = _build_repair_feedback(first_err.errors, lang)
                    llm_calls_made += 1
                    raw_second = _invoke_client(
                        client,
                        sys_prompt=system_prompt,
                        usr_prompt=user_prompt,
                        repairs=[(raw_first, repair_msg)],
                    )
                    try:
                        validated = validate_llm_output_against_feature_pack(raw_second, pack, lang)
                        model_tag = provider_model
                    except LlmValidationError as second_err:
                        logger.warning(
                            "LLM retry for %s (%s) also failed validation (%s); "
                            "falling back deterministically.",
                            pack.match_id,
                            lang,
                            second_err,
                        )
                        used_fallback = True
                        model_tag = f"deterministic_fallback(from:{provider_model})"
        except LlmQuotaExhaustedError as exc:
            logger.warning(
                "LLM quota exhausted for %s (%s): %s; halting further live calls and falling back.",
                pack.match_id,
                lang,
                exc,
            )
            quota_exhausted = True
            used_fallback = True
            model_tag = f"deterministic_fallback(quota:{provider_model})"
        except LlmTransportError as exc:
            logger.warning(
                "LLM transport error for %s (%s): %s; falling back deterministically.",
                pack.match_id,
                lang,
                exc,
            )
            used_fallback = True
            model_tag = f"deterministic_fallback(error:{provider_model})"
    else:
        used_fallback = True

    if validated is None and preserve_cached_llm_on_skip and not force_refresh:
        prior = _try_reuse_valid_prior_llm_prediction(store, pack, lang=lang, version=version)
        if prior is not None:
            validated, model_tag, eff_prompt_version = prior
            used_fallback = False
            reused_prior_llm = True

    if validated is None:
        fallback_obj = build_deterministic_fallback(pack, lang)
        # Self-validate fallback so every stored prediction obeys 100% of invariants
        validated = validate_llm_output_against_feature_pack(
            fallback_obj.model_dump_json(), pack, lang
        )

    det_entropy = float(
        pack.baseline.get(
            "scoreline_entropy",
            compute_scoreline_entropy(top_scorelines=pack.baseline["top_scorelines"]),
        )
    )
    raw_tier = pack.baseline.get("confidence_tier")
    det_tier = (
        raw_tier
        if raw_tier in {"low", "medium", "high"}
        else classify_confidence_tier(pack.baseline["probabilities"], scoreline_entropy=det_entropy)
    )
    chosen_score_prob = resolve_predicted_score_probability(
        (validated.predicted_score.home, validated.predicted_score.away),
        pack.baseline["top_scorelines"],
    )
    why_source: WhySource = "template" if used_fallback else "llm"
    stored_envelope = {
        "used_fallback": used_fallback,
        "why_source": why_source,
        "retry_count": retry_count,
        "output": validated.model_dump(),
        "baseline_snapshot": {
            "model_name": pack.baseline.get("model_name"),
            "expected_goals": pack.baseline["expected_goals"],
            "top_scorelines": pack.baseline["top_scorelines"],
            "predicted_score_probability": chosen_score_prob,
            "confidence": pack.baseline["confidence"],
            "confidence_tier": det_tier,
            "scoreline_entropy": det_entropy,
            "lineup_status": pack.lineup_status,
            "lineups": {
                "home": pack.home_lineup.to_contract_dict() if pack.home_lineup else None,
                "away": pack.away_lineup.to_contract_dict() if pack.away_lineup else None,
            },
            "data_gaps": list(pack.data_gaps),
        },
    }
    store.upsert_prediction(
        prediction_id=pred_id,
        match_id=pack.match_id,
        version=version,
        generated_at=now_utc,
        model=model_tag,
        prompt_version=eff_prompt_version,
        inputs_hash=pack.inputs_hash,
        lang=lang,
        payload_json=json.dumps(stored_envelope, ensure_ascii=False),
    )
    return GeneratedPrediction(
        prediction_id=pred_id,
        match_id=pack.match_id,
        lang=lang,
        inputs_hash=pack.inputs_hash,
        generated_at=now_utc,
        model=model_tag,
        prompt_version=eff_prompt_version,
        used_fallback=used_fallback,
        retry_count=retry_count,
        cache_hit=reused_prior_llm,
        output=validated,
        why_source=why_source,
        llm_calls_made=llm_calls_made,
        quota_exhausted=quota_exhausted,
    )


def assemble_contract_prediction(
    pack: MatchFeaturePack,
    by_lang: dict[SupportedLang, GeneratedPrediction],
) -> dict[str, Any]:
    """Merge localized predictions into a contract-compliant ``match.schema.json#prediction``."""
    anchor_lang: SupportedLang = "en" if "en" in by_lang else next(iter(by_lang))
    anchor = by_lang[anchor_lang]

    # Align key factors across languages using fallback labels if a language omits a factor id
    fallback_labels_by_id: dict[str, dict[SupportedLang, str]] = {}
    for lang in SUPPORTED_LANGS:
        fb = build_deterministic_fallback(pack, lang)
        for kf in fb.key_factors:
            fallback_labels_by_id.setdefault(kf.id, {})[lang] = kf.label

    lang_factor_maps: dict[SupportedLang, dict[str, str]] = {
        lang: {kf.id: kf.label for kf in pred.output.key_factors} for lang, pred in by_lang.items()
    }
    contract_factors: list[dict[str, Any]] = []
    for idx, kf in enumerate(anchor.output.key_factors):
        labels: dict[str, str] = {}
        for lang in SUPPORTED_LANGS:
            if lang in lang_factor_maps and kf.id in lang_factor_maps[lang]:
                labels[lang] = lang_factor_maps[lang][kf.id]
            elif lang in by_lang and idx < len(by_lang[lang].output.key_factors):
                labels[lang] = by_lang[lang].output.key_factors[idx].label
            elif kf.id in fallback_labels_by_id and lang in fallback_labels_by_id[kf.id]:
                labels[lang] = fallback_labels_by_id[kf.id][lang]
            else:
                labels[lang] = kf.label
        contract_factors.append({"id": kf.id, "label": labels})

    why_map: dict[str, str | None] = {
        lang: (by_lang[lang].output.why if lang in by_lang else None) for lang in SUPPORTED_LANGS
    }
    why_source_map: dict[str, WhySource | None] = {
        lang: (by_lang[lang].why_source if lang in by_lang else None) for lang in SUPPORTED_LANGS
    }
    scorers_contract = [
        {
            "player": {"id": ev.player_id, "name": ev.player_name},
            "team": ev.team,
            "minute": ev.minute,
            "added_time": ev.added_time,
            "confidence": ev.confidence,
        }
        for ev in anchor.output.predicted_scorers
    ]
    top_scorelines = pack.baseline["top_scorelines"]
    pred_score_prob = resolve_predicted_score_probability(
        (anchor.output.predicted_score.home, anchor.output.predicted_score.away),
        top_scorelines,
    )
    det_entropy = float(
        pack.baseline.get(
            "scoreline_entropy",
            compute_scoreline_entropy(top_scorelines=top_scorelines),
        )
    )
    raw_tier = pack.baseline.get("confidence_tier")
    det_tier = (
        raw_tier
        if raw_tier in {"low", "medium", "high"}
        else classify_confidence_tier(pack.baseline["probabilities"], scoreline_entropy=det_entropy)
    )

    return {
        "generated_at": anchor.generated_at,
        "predicted_score": {
            "home": anchor.output.predicted_score.home,
            "away": anchor.output.predicted_score.away,
        },
        "probabilities": {
            "home_win": anchor.output.probabilities.home_win,
            "draw": anchor.output.probabilities.draw,
            "away_win": anchor.output.probabilities.away_win,
        },
        "top_scorelines": top_scorelines,
        "predicted_score_probability": pred_score_prob,
        "expected_goals": pack.baseline["expected_goals"],
        "confidence": pack.baseline["confidence"],
        "confidence_tier": det_tier,
        "key_factors": contract_factors,
        "why": why_map,
        "why_source": why_source_map,
        "predicted_scorers": scorers_contract,
        "lineup_status": pack.lineup_status,
        "lineups": {
            "home": pack.home_lineup.to_contract_dict() if pack.home_lineup else None,
            "away": pack.away_lineup.to_contract_dict() if pack.away_lineup else None,
        },
        "data_gaps": list(pack.data_gaps),
    }


def _read_cached_prediction(
    store: TouchlineStore,
    pack: MatchFeaturePack,
    *,
    lang: SupportedLang,
    version: str,
    client: LlmClient | None,
    retry_cached_fallback: bool,
) -> GeneratedPrediction | None:
    """Return cached ``GeneratedPrediction`` unless a template fallback should be upgraded."""
    cached = store.get_cached_prediction(
        match_id=pack.match_id,
        inputs_hash=pack.inputs_hash,
        lang=lang,
        version=version,
    )
    if cached is None:
        return None
    saved = json.loads(str(cached["payload_json"]))
    output = LlmNarrativeOutput.model_validate(saved["output"])
    used_fb = bool(saved.get("used_fallback", False))
    raw_src = saved.get("why_source")
    why_src: WhySource = (
        "llm"
        if raw_src == "llm"
        else ("template" if raw_src == "template" else ("template" if used_fb else "llm"))
    )
    should_upgrade_template = (
        retry_cached_fallback
        and why_src == "template"
        and client is not None
        and client.is_configured
    )
    if should_upgrade_template:
        return None
    return GeneratedPrediction(
        prediction_id=str(cached["prediction_id"]),
        match_id=pack.match_id,
        lang=lang,
        inputs_hash=pack.inputs_hash,
        generated_at=str(cached["generated_at"]),
        model=str(cached["model"]),
        prompt_version=str(cached["prompt_version"]),
        used_fallback=used_fb,
        retry_count=int(saved.get("retry_count", 0)),
        cache_hit=True,
        output=output,
        why_source=why_src,
        llm_calls_made=0,
        quota_exhausted=False,
    )


def _persist_localized_prediction(
    store: TouchlineStore,
    pack: MatchFeaturePack,
    *,
    lang: SupportedLang,
    version: str,
    now_utc: str,
    model_tag: str,
    prompt_version: str,
    used_fallback: bool,
    retry_count: int,
    reused_prior_llm: bool,
    validated: LlmNarrativeOutput,
    llm_calls_made: int,
    quota_exhausted: bool,
) -> GeneratedPrediction:
    """Store one standard ``(match_id, inputs_hash, lang, version)`` prediction row in SQLite."""
    pred_id = f"pred-{pack.match_id}-{pack.inputs_hash[:12]}-{lang}-{version}"
    det_entropy = float(
        pack.baseline.get(
            "scoreline_entropy",
            compute_scoreline_entropy(top_scorelines=pack.baseline["top_scorelines"]),
        )
    )
    raw_tier = pack.baseline.get("confidence_tier")
    det_tier = (
        raw_tier
        if raw_tier in {"low", "medium", "high"}
        else classify_confidence_tier(pack.baseline["probabilities"], scoreline_entropy=det_entropy)
    )
    chosen_score_prob = resolve_predicted_score_probability(
        (validated.predicted_score.home, validated.predicted_score.away),
        pack.baseline["top_scorelines"],
    )
    why_source: WhySource = "template" if used_fallback else "llm"
    stored_envelope = {
        "used_fallback": used_fallback,
        "why_source": why_source,
        "retry_count": retry_count,
        "output": validated.model_dump(),
        "baseline_snapshot": {
            "model_name": pack.baseline.get("model_name"),
            "expected_goals": pack.baseline["expected_goals"],
            "top_scorelines": pack.baseline["top_scorelines"],
            "predicted_score_probability": chosen_score_prob,
            "confidence": pack.baseline["confidence"],
            "confidence_tier": det_tier,
            "scoreline_entropy": det_entropy,
            "lineup_status": pack.lineup_status,
            "lineups": {
                "home": pack.home_lineup.to_contract_dict() if pack.home_lineup else None,
                "away": pack.away_lineup.to_contract_dict() if pack.away_lineup else None,
            },
            "data_gaps": list(pack.data_gaps),
        },
    }
    store.upsert_prediction(
        prediction_id=pred_id,
        match_id=pack.match_id,
        version=version,
        generated_at=now_utc,
        model=model_tag,
        prompt_version=prompt_version,
        inputs_hash=pack.inputs_hash,
        lang=lang,
        payload_json=json.dumps(stored_envelope, ensure_ascii=False),
    )
    return GeneratedPrediction(
        prediction_id=pred_id,
        match_id=pack.match_id,
        lang=lang,
        inputs_hash=pack.inputs_hash,
        generated_at=now_utc,
        model=model_tag,
        prompt_version=prompt_version,
        used_fallback=used_fallback,
        retry_count=retry_count,
        cache_hit=reused_prior_llm,
        output=validated,
        why_source=why_source,
        llm_calls_made=llm_calls_made,
        quota_exhausted=quota_exhausted,
    )


def generate_trilingual_prediction(
    store: TouchlineStore,
    pack: MatchFeaturePack,
    *,
    langs: Sequence[SupportedLang] = SUPPORTED_LANGS,
    client: LlmClient | None = None,
    version: str = PREDICTION_VERSION,
    prompt_version: str = PROMPT_VERSION,
    force_refresh: bool = False,
    generated_at: str | None = None,
    max_llm_calls: int | None = None,
    preserve_cached_llm_on_skip: bool = False,
    retry_cached_fallback: bool = False,
    single_call_trilingual: bool = True,
) -> TrilingualPredictionResult:
    """Generate/load localized predictions and assemble the v1.1 contract block.

    When ``single_call_trilingual=True`` and at least two requested locales are uncached,
    sends ``MatchFeaturePack`` once to generate ``en``, ``kk``, and ``ru`` together (3× fewer
    API calls) with at most 1 error-feedback retry and partial-language graceful fallback,
    while persisting the exact same per-language SQLite cache rows for 100% compatibility.
    """
    if max_llm_calls is not None and max_llm_calls < 0:
        raise ValueError(f"max_llm_calls must be >= 0 (got {max_llm_calls})")
    remaining: int | None = max_llm_calls
    quota_hit = False
    by_lang: dict[SupportedLang, GeneratedPrediction] = {}

    if single_call_trilingual and len(langs) > 1:
        missing_langs: list[SupportedLang] = []
        for lang in langs:
            if not force_refresh:
                cached_gp = _read_cached_prediction(
                    store,
                    pack,
                    lang=lang,
                    version=version,
                    client=client if (remaining is None or remaining > 0) else None,
                    retry_cached_fallback=retry_cached_fallback,
                )
                if cached_gp is not None:
                    by_lang[lang] = cached_gp
                    continue
            missing_langs.append(lang)

        if len(missing_langs) >= 2 and (
            client is not None and client.is_configured and (remaining is None or remaining > 0)
        ):
            now_utc = generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            provider_model = f"{client.provider_name}:{client.model_name}"
            sys_prompt, usr_prompt = build_trilingual_prompts(pack)
            tri_schema = build_trilingual_narrative_json_schema()

            def _invoke_trilingual(repairs: list[tuple[str, str]] | None = None) -> str:
                if getattr(client, "supports_response_schema", False):
                    gen_fn: Any = client.generate_json
                    return str(
                        gen_fn(
                            system_prompt=sys_prompt,
                            user_prompt=usr_prompt,
                            repair_turns=repairs,
                            response_schema=tri_schema,
                        )
                    )
                return str(
                    client.generate_json(
                        system_prompt=sys_prompt,
                        user_prompt=usr_prompt,
                        repair_turns=repairs,
                    )
                )

            calls_made = 0
            retry_count = 0
            chosen_valid: dict[SupportedLang, LlmNarrativeOutput] = {}
            failure_tag_reason = "from"
            try:
                calls_made += 1
                raw_first = _invoke_trilingual()
                res1 = evaluate_trilingual_llm_output(raw_first, pack)
                first_missing_ok = all(lg in res1.valid_by_lang for lg in missing_langs)
                if not res1.shared_errors and first_missing_ok:
                    chosen_valid = dict(res1.valid_by_lang)
                else:
                    allow_retry = remaining is None or remaining >= 2
                    if not allow_retry:
                        chosen_valid = dict(res1.valid_by_lang) if not res1.shared_errors else {}
                        failure_tag_reason = "budget"
                        logger.warning(
                            "Trilingual LLM output for %s failed validation (%s); retry skipped "
                            "due to remaining call budget.",
                            pack.match_id,
                            "; ".join(res1.all_errors),
                        )
                    else:
                        retry_count = 1
                        logger.warning(
                            "Trilingual LLM output for %s failed validation (%s); "
                            "attempting 1 retry.",
                            pack.match_id,
                            "; ".join(res1.all_errors),
                        )
                        repair_msg = _build_trilingual_repair_feedback(res1.all_errors)
                        calls_made += 1
                        raw_second = _invoke_trilingual(repairs=[(raw_first, repair_msg)])
                        res2 = evaluate_trilingual_llm_output(raw_second, pack)
                        if not res2.shared_errors and all(
                            lg in res2.valid_by_lang for lg in missing_langs
                        ):
                            chosen_valid = dict(res2.valid_by_lang)
                        else:
                            # Partial-language graceful preservation: keep valid locales that share
                            # an identical (score, scorers) payload, else pick whichever attempt
                            # validated more requested locales cleanly.
                            v1 = dict(res1.valid_by_lang) if not res1.shared_errors else {}
                            v2 = dict(res2.valid_by_lang) if not res2.shared_errors else {}
                            if v2 and v1:
                                ref_out = next(iter(v2.values()))
                                ref_key = (
                                    ref_out.predicted_score.model_dump(),
                                    [e.model_dump() for e in ref_out.predicted_scorers],
                                )
                                merged = dict(v2)
                                for lg, out in v1.items():
                                    if (
                                        lg not in merged
                                        and (
                                            out.predicted_score.model_dump(),
                                            [e.model_dump() for e in out.predicted_scorers],
                                        )
                                        == ref_key
                                    ):
                                        merged[lg] = out
                                chosen_valid = merged
                            else:
                                c1 = sum(1 for lg in missing_langs if lg in v1)
                                c2 = sum(1 for lg in missing_langs if lg in v2)
                                chosen_valid = v2 if c2 >= c1 else v1
                            logger.warning(
                                "Trilingual LLM retry for %s still had errors (%s); "
                                "preserved valid locales=%s, falling back on remaining.",
                                pack.match_id,
                                "; ".join(res2.all_errors),
                                sorted(chosen_valid.keys()),
                            )
            except LlmQuotaExhaustedError as exc:
                logger.warning(
                    "Trilingual LLM quota exhausted for %s: %s; halting further live calls.",
                    pack.match_id,
                    exc,
                )
                quota_hit = True
                failure_tag_reason = "quota"
            except LlmTransportError as exc:
                logger.warning(
                    "Trilingual LLM transport error for %s: %s; falling back deterministically.",
                    pack.match_id,
                    exc,
                )
                failure_tag_reason = "error"

            for idx, lang in enumerate(missing_langs):
                # Attribute real HTTP calls to the first generated locale only so summing
                # gp.llm_calls_made across languages equals exact API requests consumed.
                lang_calls = calls_made if idx == 0 else 0
                if lang in chosen_valid:
                    by_lang[lang] = _persist_localized_prediction(
                        store,
                        pack,
                        lang=lang,
                        version=version,
                        now_utc=now_utc,
                        model_tag=provider_model,
                        prompt_version=prompt_version,
                        used_fallback=False,
                        retry_count=retry_count,
                        reused_prior_llm=False,
                        validated=chosen_valid[lang],
                        llm_calls_made=lang_calls,
                        quota_exhausted=quota_hit,
                    )
                    continue

                reused_prior = False
                eff_prompt_v = prompt_version
                eff_model = f"deterministic_fallback({failure_tag_reason}:{provider_model})"
                validated_out: LlmNarrativeOutput | None = None
                used_fb = True
                if preserve_cached_llm_on_skip and not force_refresh:
                    prior = _try_reuse_valid_prior_llm_prediction(
                        store, pack, lang=lang, version=version
                    )
                    if prior is not None:
                        validated_out, eff_model, eff_prompt_v = prior
                        used_fb = False
                        reused_prior = True
                if validated_out is None:
                    fb_obj = build_deterministic_fallback(pack, lang)
                    validated_out = validate_llm_output_against_feature_pack(
                        fb_obj.model_dump_json(), pack, lang
                    )
                by_lang[lang] = _persist_localized_prediction(
                    store,
                    pack,
                    lang=lang,
                    version=version,
                    now_utc=now_utc,
                    model_tag=eff_model,
                    prompt_version=eff_prompt_v,
                    used_fallback=used_fb,
                    retry_count=retry_count,
                    reused_prior_llm=reused_prior,
                    validated=validated_out,
                    llm_calls_made=lang_calls,
                    quota_exhausted=quota_hit,
                )

            contract_pred = assemble_contract_prediction(pack, by_lang)
            return TrilingualPredictionResult(
                match_id=pack.match_id,
                inputs_hash=pack.inputs_hash,
                by_lang=by_lang,
                contract_prediction=contract_pred,
            )

        # 0 or 1 missing language (or unconfigured/budget=0): fall through cleanly
        for lang in missing_langs:
            lang_client = (
                client if (not quota_hit and (remaining is None or remaining > 0)) else None
            )
            allow_retry = remaining is None or remaining >= 2
            gp = generate_localized_prediction(
                store,
                pack,
                lang=lang,
                client=lang_client,
                version=version,
                prompt_version=prompt_version,
                force_refresh=force_refresh,
                generated_at=generated_at,
                allow_retry=allow_retry,
                preserve_cached_llm_on_skip=preserve_cached_llm_on_skip,
                retry_cached_fallback=retry_cached_fallback,
            )
            by_lang[lang] = gp
            if remaining is not None:
                remaining = max(0, remaining - gp.llm_calls_made)
            if gp.quota_exhausted:
                quota_hit = True
        contract_pred = assemble_contract_prediction(pack, by_lang)
        return TrilingualPredictionResult(
            match_id=pack.match_id,
            inputs_hash=pack.inputs_hash,
            by_lang=by_lang,
            contract_prediction=contract_pred,
        )

    for lang in langs:
        lang_client = client if (not quota_hit and (remaining is None or remaining > 0)) else None
        allow_retry = remaining is None or remaining >= 2
        gp = generate_localized_prediction(
            store,
            pack,
            lang=lang,
            client=lang_client,
            version=version,
            prompt_version=prompt_version,
            force_refresh=force_refresh,
            generated_at=generated_at,
            allow_retry=allow_retry,
            preserve_cached_llm_on_skip=preserve_cached_llm_on_skip,
            retry_cached_fallback=retry_cached_fallback,
        )
        by_lang[lang] = gp
        if remaining is not None:
            remaining = max(0, remaining - gp.llm_calls_made)
        if gp.quota_exhausted:
            quota_hit = True
    contract_pred = assemble_contract_prediction(pack, by_lang)
    return TrilingualPredictionResult(
        match_id=pack.match_id,
        inputs_hash=pack.inputs_hash,
        by_lang=by_lang,
        contract_prediction=contract_pred,
    )
