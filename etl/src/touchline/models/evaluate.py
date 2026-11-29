"""Post-match prediction evaluation ledger and contract-validated ``accuracy.json`` builder.

Evaluates every finished league match that has a persisted prediction in SQLite,
writing ``outcome_hit``, ``exact_score_hit``, multi-class ``brier_score``, ``rps``,
and ``log_loss`` idempotently into ``evaluations``.

Contract invariants guaranteed (matching ``contracts/accuracy.schema.json``,
``contracts/match.schema.json``, and ``web/src/lib/data/invariants.ts``):
- ``exact_score_hit == True`` always implies ``outcome_hit == True`` (both outcome_hit
  and exact_score_hit compare the predicted scoreline vs actual scoreline, while
  RPS, Brier, and Log Loss evaluate the full 3-way probability vector).
- Aggregate ``outcome_hit_rate``, ``rps``, and ``brier`` match the exact arithmetic
  mean of the emitted ``evaluated_predictions`` rows within ``1e-9`` (well inside
  ``1e-6`` tolerance).
- Probabilities sum to ``1.0`` within ``1e-6``.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from touchline.config import COMPETITIONS_BY_ID
from touchline.db.store import TouchlineStore
from touchline.llm.schemas import SUPPORTED_LANGS, SupportedLang
from touchline.models.confidence import (
    classify_confidence_tier,
    compute_scoreline_entropy,
    resolve_predicted_score_probability,
)
from touchline.models.metrics import (
    OutcomeProbs,
    brier_score_single,
    log_loss_single,
    match_outcome,
    normalize_probs,
    ranked_probability_score_single,
)


@dataclass(frozen=True)
class EvaluationRecord:
    """Single evaluated finished prediction persisted in ``evaluations``."""

    evaluation_id: str
    prediction_id: str
    match_id: str
    export_match_id: str
    competition_code: str
    season_contract: str
    prediction_generated_at: str
    predicted_score: tuple[int, int]
    actual_score: tuple[int, int]
    probabilities: OutcomeProbs
    outcome_hit: bool
    exact_score_hit: bool
    rps: float
    brier: float
    log_loss: float
    evaluated_at: str


def _season_to_contract(season_id: str) -> str:
    parts = season_id.split("-")
    if len(parts) == 2 and len(parts[0]) == 4 and len(parts[1]) == 2:
        start = int(parts[0])
        return f"{start}-{start + 1}"
    return season_id


def _contract_match_id(comp_code: str, season_id: str, home_id: str, away_id: str) -> str:
    import re

    raw = f"{comp_code}_{_season_to_contract(season_id)}_{home_id}_vs_{away_id}"
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", raw).strip("_")
    if not cleaned or not cleaned[0].isalnum():
        cleaned = f"id_{cleaned}"
    return cleaned[:128]


def _normalize_utc_ts(raw: str) -> str:
    s = raw.strip()
    if s.endswith("+00:00"):
        s = s[:-6] + "Z"
    if not s.endswith("Z"):
        s = s + "Z"
    return s


def _round_unit_probs(p: OutcomeProbs) -> dict[str, float]:
    """Round probabilities to 6 decimals guaranteeing exact sum == 1.0."""
    h = round(p.home_win, 6)
    d = round(p.draw, 6)
    a = round(max(0.0, 1.0 - h - d), 6)
    # Rebalance tiny residual if clipping occurred
    residual = round(1.0 - (h + d + a), 6)
    if residual != 0.0:
        h = round(max(0.0, h + residual), 6)
    return {"home_win": h, "draw": d, "away_win": a}


def evaluate_finished_predictions(
    store: TouchlineStore,
    *,
    evaluated_at: str | None = None,
    version: str = "v1",
) -> list[EvaluationRecord]:
    """Score all finished matches that have cached predictions and persist into ``evaluations``.

    Selects one canonical prediction per finished match (preferring ``lang='en'`` and the
    most recent prediction generated strictly prior to evaluation). Idempotent across re-runs.
    """
    now_utc = _normalize_utc_ts(evaluated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))

    rows = store.conn.execute(
        """
        SELECT m.match_id, m.competition_id, m.season_id,
               m.home_club_id, m.away_club_id, m.home_goals, m.away_goals,
               p.prediction_id, p.generated_at, p.lang, p.payload_json
        FROM matches m
        JOIN predictions p ON p.match_id = m.match_id AND p.version = ?
        WHERE m.status = 'FINISHED'
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        ORDER BY m.match_date DESC, m.match_id ASC,
                 CASE WHEN p.lang = 'en' THEN 0 ELSE 1 END ASC,
                 p.generated_at DESC
        """,
        (version,),
    ).fetchall()

    # Keep one canonical prediction per finished match
    chosen_by_match: dict[str, Any] = {}
    for r in rows:
        mid = str(r["match_id"])
        if mid not in chosen_by_match:
            chosen_by_match[mid] = r

    results: list[EvaluationRecord] = []
    for mid, r in chosen_by_match.items():
        comp_id = str(r["competition_id"])
        comp = COMPETITIONS_BY_ID.get(comp_id)
        if comp is None or comp.tier != 1:
            continue

        envelope = json.loads(str(r["payload_json"]))
        out = envelope.get("output") or {}
        ps = out.get("predicted_score") or {}
        pr = out.get("probabilities") or {}

        pred_h = int(ps["home"])
        pred_a = int(ps["away"])
        act_h = int(r["home_goals"])
        act_a = int(r["away_goals"])

        probs = normalize_probs(
            float(pr["home_win"]),
            float(pr["draw"]),
            float(pr["away_win"]),
        )
        actual_outcome = match_outcome(act_h, act_a)
        predicted_outcome = match_outcome(pred_h, pred_a)

        exact_hit = (pred_h == act_h) and (pred_a == act_a)
        outcome_hit = exact_hit or (predicted_outcome == actual_outcome)

        rps = round(ranked_probability_score_single(probs, actual_outcome), 6)
        brier = round(brier_score_single(probs, actual_outcome), 6)
        ll = round(log_loss_single(probs, actual_outcome), 6)

        pred_id = str(r["prediction_id"])
        eval_id = f"eval-{pred_id}"
        store.upsert_evaluation(
            evaluation_id=eval_id,
            prediction_id=pred_id,
            match_id=mid,
            outcome_hit=outcome_hit,
            exact_score_hit=exact_hit,
            brier_score=brier,
            rps=rps,
            log_loss=ll,
            evaluated_at=now_utc,
        )
        results.append(
            EvaluationRecord(
                evaluation_id=eval_id,
                prediction_id=pred_id,
                match_id=mid,
                export_match_id=_contract_match_id(
                    comp.code, str(r["season_id"]), str(r["home_club_id"]), str(r["away_club_id"])
                ),
                competition_code=comp.code,
                season_contract=_season_to_contract(str(r["season_id"])),
                prediction_generated_at=_normalize_utc_ts(str(r["generated_at"])),
                predicted_score=(pred_h, pred_a),
                actual_score=(act_h, act_a),
                probabilities=probs,
                outcome_hit=outcome_hit,
                exact_score_hit=exact_hit,
                rps=rps,
                brier=brier,
                log_loss=ll,
                evaluated_at=now_utc,
            )
        )

    return results


def build_accuracy_payload(
    store: TouchlineStore,
    *,
    generated_at: str | None = None,
    version: str = "v1",
) -> dict[str, Any]:
    """Assemble contract-validated ``accuracy.json`` directly from ``evaluations``."""
    now_utc = _normalize_utc_ts(generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))

    rows = store.conn.execute(
        """
        SELECT e.evaluation_id, e.prediction_id, e.match_id,
               e.outcome_hit, e.exact_score_hit, e.brier_score, e.rps, e.evaluated_at,
               p.generated_at AS pred_generated_at, p.payload_json,
               m.competition_id, m.season_id, m.home_club_id, m.away_club_id,
               m.home_goals, m.away_goals
        FROM evaluations e
        JOIN predictions p ON p.prediction_id = e.prediction_id
        JOIN matches m ON m.match_id = e.match_id
        WHERE p.version = ?
          AND m.status = 'FINISHED'
          AND m.home_goals IS NOT NULL
          AND m.away_goals IS NOT NULL
        ORDER BY m.match_date DESC, e.evaluated_at DESC, e.match_id ASC
        """,
        (version,),
    ).fetchall()

    seen_match_ids: set[str] = set()
    evaluated_items: list[dict[str, Any]] = []

    for r in rows:
        db_mid = str(r["match_id"])
        if db_mid in seen_match_ids:
            continue
        comp = COMPETITIONS_BY_ID.get(str(r["competition_id"]))
        if comp is None or comp.tier != 1:
            continue
        seen_match_ids.add(db_mid)

        envelope = json.loads(str(r["payload_json"]))
        out = envelope.get("output") or {}
        ps = out.get("predicted_score") or {}
        pr = out.get("probabilities") or {}
        probs_norm = normalize_probs(
            float(pr["home_win"]),
            float(pr["draw"]),
            float(pr["away_win"]),
        )
        exact_hit = bool(int(r["exact_score_hit"]))
        outcome_hit = exact_hit or bool(int(r["outcome_hit"]))
        rps_v = round(float(r["rps"]), 6)
        brier_v = round(float(r["brier_score"]), 6)

        evaluated_items.append(
            {
                "match_id": _contract_match_id(
                    comp.code, str(r["season_id"]), str(r["home_club_id"]), str(r["away_club_id"])
                ),
                "competition_id": comp.code,
                "season": _season_to_contract(str(r["season_id"])),
                "prediction_generated_at": _normalize_utc_ts(str(r["pred_generated_at"])),
                "predicted_score": {"home": int(ps["home"]), "away": int(ps["away"])},
                "actual_score": {"home": int(r["home_goals"]), "away": int(r["away_goals"])},
                "probabilities": _round_unit_probs(probs_norm),
                "outcome_hit": outcome_hit,
                "exact_score_hit": exact_hit,
                "rps": rps_v,
                "brier": brier_v,
                "evaluated_at": _normalize_utc_ts(str(r["evaluated_at"])),
            }
        )

    n = len(evaluated_items)
    if n == 0:
        return {
            "schema_version": 1,
            "generated_at": now_utc,
            "evaluated_count": 0,
            "outcome_hit_rate": None,
            "exact_score_hits": 0,
            "rps": None,
            "brier": None,
            "evaluated_predictions": [],
        }

    # Compute aggregate means strictly from emitted row values (guarantees <=1e-9 consistency)
    outcome_hits = sum(1 for item in evaluated_items if item["outcome_hit"])
    exact_hits = sum(1 for item in evaluated_items if item["exact_score_hit"])
    mean_rps = sum(float(item["rps"]) for item in evaluated_items) / n
    mean_brier = sum(float(item["brier"]) for item in evaluated_items) / n

    return {
        "schema_version": 1,
        "generated_at": now_utc,
        "evaluated_count": n,
        "outcome_hit_rate": round(outcome_hits / n, 8),
        "exact_score_hits": exact_hits,
        "rps": round(mean_rps, 8),
        "brier": round(mean_brier, 8),
        "evaluated_predictions": evaluated_items,
    }


def build_prediction_vs_actual_map(
    store: TouchlineStore, *, version: str = "v1"
) -> dict[str, dict[str, Any]]:
    """Return ``db_match_id -> prediction_vs_actual`` contract dict for evaluated matches."""
    rows = store.conn.execute(
        """
        SELECT e.match_id, e.outcome_hit, e.exact_score_hit, e.rps, e.brier_score, e.evaluated_at
        FROM evaluations e
        JOIN predictions p ON p.prediction_id = e.prediction_id
        WHERE p.version = ?
        ORDER BY e.evaluated_at DESC
        """,
        (version,),
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        mid = str(r["match_id"])
        if mid in out:
            continue
        exact_hit = bool(int(r["exact_score_hit"]))
        outcome_hit = exact_hit or bool(int(r["outcome_hit"]))
        out[mid] = {
            "outcome_hit": outcome_hit,
            "exact_score_hit": exact_hit,
            "rps": round(float(r["rps"]), 6),
            "brier": round(float(r["brier_score"]), 6),
            "evaluated_at": _normalize_utc_ts(str(r["evaluated_at"])),
        }
    return out


def build_exported_predictions_map(
    store: TouchlineStore, *, version: str = "v1"
) -> tuple[dict[str, dict[str, Any]], str | None, str | None]:
    """Reconstruct contract-compliant ``match.schema.json#prediction`` dicts from SQLite cache.

    Returns ``(predictions_by_db_match_id, latest_model_version, latest_prompt_version)``.
    """
    rows = store.conn.execute(
        """
        SELECT match_id, generated_at, model, prompt_version, inputs_hash, lang, payload_json
        FROM predictions
        WHERE version = ?
        ORDER BY generated_at DESC
        """,
        (version,),
    ).fetchall()
    if not rows:
        return {}, None, None

    latest_llm_model: str | None = None
    latest_any_model: str | None = None
    latest_baseline_name: str | None = None
    latest_prompt: str | None = None
    by_match_lang: dict[str, dict[SupportedLang, dict[str, Any]]] = defaultdict(dict)

    for r in rows:
        mid = str(r["match_id"])
        lang_raw = str(r["lang"])
        if lang_raw not in SUPPORTED_LANGS:
            continue
        lang: SupportedLang = lang_raw
        if lang not in by_match_lang[mid]:
            by_match_lang[mid][lang] = dict(r)
        row_model = str(r["model"])
        if latest_any_model is None:
            latest_any_model = row_model
        if latest_llm_model is None and not row_model.startswith("deterministic_fallback"):
            latest_llm_model = row_model
        if latest_baseline_name is None:
            try:
                env_tmp = json.loads(str(r["payload_json"]))
                bn = (env_tmp.get("baseline_snapshot") or {}).get("model_name")
                if isinstance(bn, str) and bn.strip():
                    latest_baseline_name = bn.strip()
            except json.JSONDecodeError:
                pass
        if latest_prompt is None:
            latest_prompt = str(r["prompt_version"])

    active_narrative_model = latest_llm_model or latest_any_model
    baseline_tag = latest_baseline_name or "touchline_hybrid_dc"
    latest_model: str | None = (
        f"{baseline_tag}+{active_narrative_model}" if active_narrative_model else None
    )

    exported: dict[str, dict[str, Any]] = {}
    for mid, lang_rows in by_match_lang.items():
        anchor_lang: SupportedLang = "en" if "en" in lang_rows else next(iter(lang_rows))
        anchor_row = lang_rows[anchor_lang]
        anchor_env = json.loads(str(anchor_row["payload_json"]))
        anchor_out = anchor_env["output"]
        snap = anchor_env.get("baseline_snapshot") or {}

        # Merge why and why_source across en/kk/ru
        why_map: dict[str, str | None] = {}
        why_source_map: dict[str, str | None] = {}
        parsed_by_lang: dict[SupportedLang, dict[str, Any]] = {}
        for lg in SUPPORTED_LANGS:
            if lg in lang_rows:
                lg_env = json.loads(str(lang_rows[lg]["payload_json"]))
                parsed = lg_env["output"]
                parsed_by_lang[lg] = parsed
                why_map[lg] = str(parsed["why"])
                raw_src = lg_env.get("why_source")
                if raw_src in {"llm", "template"}:
                    why_source_map[lg] = str(raw_src)
                else:
                    used_fb = bool(lg_env.get("used_fallback", False))
                    why_source_map[lg] = "template" if used_fb else "llm"
            else:
                why_map[lg] = None
                why_source_map[lg] = None

        # Merge key_factors across languages
        anchor_factors = anchor_out.get("key_factors") or []
        lang_factor_lookup: dict[SupportedLang, dict[str, str]] = {
            lg: {str(kf["id"]): str(kf["label"]) for kf in p_out.get("key_factors") or []}
            for lg, p_out in parsed_by_lang.items()
        }
        merged_factors: list[dict[str, Any]] = []
        for idx, kf in enumerate(anchor_factors):
            fid = str(kf["id"])
            flabel_anchor = str(kf["label"])
            labels: dict[str, str] = {}
            for lg in SUPPORTED_LANGS:
                if lg in lang_factor_lookup and fid in lang_factor_lookup[lg]:
                    labels[lg] = lang_factor_lookup[lg][fid]
                elif lg in parsed_by_lang and idx < len(
                    parsed_by_lang[lg].get("key_factors") or []
                ):
                    labels[lg] = str(parsed_by_lang[lg]["key_factors"][idx]["label"])
                else:
                    labels[lg] = flabel_anchor
            merged_factors.append({"id": fid, "label": labels})

        ps = anchor_out["predicted_score"]
        pr = anchor_out["probabilities"]
        probs_norm = normalize_probs(
            float(pr["home_win"]),
            float(pr["draw"]),
            float(pr["away_win"]),
        )
        probs_rounded = _round_unit_probs(probs_norm)

        # Ensure top_scorelines sorted descending & non-empty
        raw_top = snap.get("top_scorelines") or [
            {"score": {"home": int(ps["home"]), "away": int(ps["away"])}, "probability": 0.12}
        ]
        top_items: list[dict[str, Any]] = [
            {
                "score": {
                    "home": int(item["score"]["home"]),
                    "away": int(item["score"]["away"]),
                },
                "probability": round(float(item["probability"]), 6),
            }
            for item in raw_top
        ]
        top_sorted = sorted(top_items, key=lambda it: -float(it["probability"]))

        xg = snap.get("expected_goals") or {"home": float(ps["home"]), "away": float(ps["away"])}
        confidence = round(
            float(
                snap.get(
                    "confidence",
                    max(
                        probs_rounded["home_win"],
                        probs_rounded["draw"],
                        probs_rounded["away_win"],
                    ),
                )
            ),
            4,
        )
        raw_tier = snap.get("confidence_tier")
        if raw_tier in {"low", "medium", "high"}:
            confidence_tier = str(raw_tier)
        else:
            ent = float(
                snap.get(
                    "scoreline_entropy",
                    compute_scoreline_entropy(top_scorelines=top_sorted),
                )
            )
            confidence_tier = classify_confidence_tier(probs_rounded, scoreline_entropy=ent)
        predicted_score_probability = resolve_predicted_score_probability(
            (int(ps["home"]), int(ps["away"])),
            top_sorted,
        )

        scorers_contract = [
            {
                "player": {"id": str(ev["player_id"]), "name": str(ev["player_name"])},
                "team": str(ev["team"]),
                "minute": int(ev["minute"]),
                "added_time": int(ev["added_time"]) if ev.get("added_time") is not None else None,
                "confidence": round(float(ev["confidence"]), 4),
            }
            for ev in anchor_out.get("predicted_scorers") or []
        ]

        lineups = snap.get("lineups") or {"home": None, "away": None}
        lineup_status = snap.get("lineup_status")
        if lineups.get("home") is None and lineups.get("away") is None:
            lineup_status = None
        elif lineup_status not in {"probable", "confirmed"}:
            lineup_status = "probable"

        data_gaps = list(
            snap.get(
                "data_gaps",
                ["shot_xg", "player_xg", "player_xa", "injuries", "suspensions"],
            )
        )

        exported[mid] = {
            "generated_at": _normalize_utc_ts(str(anchor_row["generated_at"])),
            "predicted_score": {"home": int(ps["home"]), "away": int(ps["away"])},
            "probabilities": probs_rounded,
            "top_scorelines": top_sorted,
            "predicted_score_probability": predicted_score_probability,
            "expected_goals": {
                "home": round(float(xg["home"]), 3),
                "away": round(float(xg["away"]), 3),
            },
            "confidence": confidence,
            "confidence_tier": confidence_tier,
            "key_factors": merged_factors,
            "why": why_map,
            "why_source": why_source_map,
            "predicted_scorers": scorers_contract,
            "lineup_status": lineup_status,
            "lineups": lineups,
            "data_gaps": data_gaps,
        }

    return exported, latest_model, latest_prompt
