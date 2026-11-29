"""Honest walk-forward Model Card computation and contract-validated export builder.

Computes backtest honesty metrics (outcome accuracy, top-1 / top-3 exact score hit rates,
log loss, RPS, always-home-win context baseline, 5 probability calibration buckets,
deterministic confidence-tier observed hit rates, and per-league breakdowns) conforming
strictly to ``contracts/model-card.schema.json`` (v1.1).

Strictly NEVER exports or references bookmaker odds or odds-derived benchmarks.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from touchline.config import TOP5_COMPETITIONS
from touchline.db.store import TouchlineStore
from touchline.models.backtest import (
    DEFAULT_EVAL_SEASONS,
    BacktestMatchRecord,
    run_walk_forward_backtest,
)
from touchline.models.confidence import (
    DEFAULT_CONFIDENCE_THRESHOLDS,
    ConfidenceThresholds,
    classify_confidence_tier,
    compute_scoreline_entropy,
    top_outcome_probability,
)
from touchline.models.metrics import (
    log_loss_single,
    match_outcome,
    ranked_probability_score_single,
)

logger = logging.getLogger(__name__)

CALIBRATION_BUCKETS: tuple[tuple[str, float, float], ...] = (
    ("<45", 0.0, 0.45),
    ("45-55", 0.45, 0.55),
    ("55-65", 0.55, 0.65),
    ("65-75", 0.65, 0.75),
    (">=75", 0.75, 1.000001),
)
TOP5_LEAGUE_CODES: tuple[str, ...] = ("PL", "PD", "BL1", "SA", "FL1")
MODEL_CARD_CACHE_VERSION = "v1.1-a17"


def _season_to_contract(season_id: str) -> str:
    parts = season_id.split("-")
    if len(parts) == 2 and len(parts[0]) == 4 and len(parts[1]) == 2:
        start = int(parts[0])
        return f"{start}-{start + 1}"
    return season_id


def _top_outcome_label(home_win: float, draw: float, away_win: float) -> str:
    best = max(home_win, draw, away_win)
    if home_win == best:
        return "home_win"
    if away_win == best:
        return "away_win"
    return "draw"


def has_historical_scorer_backtest_coverage(
    store: TouchlineStore,
    eval_seasons: Sequence[str] = DEFAULT_EVAL_SEASONS,
) -> bool:
    """Return True iff SQLite has historical goal events & appearances across ``eval_seasons``."""
    if not eval_seasons:
        return False
    placeholders = ",".join("?" for _ in eval_seasons)
    comp_ids = tuple(c.competition_id for c in TOP5_COMPETITIONS)
    comp_placeholders = ",".join("?" for _ in comp_ids)
    total_row = store.conn.execute(
        f"""
        SELECT COUNT(*) AS n
        FROM matches
        WHERE status = 'FINISHED'
          AND season_id IN ({placeholders})
          AND competition_id IN ({comp_placeholders})
        """,
        (*eval_seasons, *comp_ids),
    ).fetchone()
    total_matches = int(total_row["n"]) if total_row else 0
    if total_matches == 0:
        return False

    covered_row = store.conn.execute(
        f"""
        SELECT COUNT(DISTINCT m.match_id) AS n
        FROM matches m
        WHERE m.status = 'FINISHED'
          AND m.season_id IN ({placeholders})
          AND m.competition_id IN ({comp_placeholders})
          AND EXISTS (SELECT 1 FROM appearances a WHERE a.match_id = m.match_id)
          AND EXISTS (SELECT 1 FROM match_events e WHERE e.match_id = m.match_id)
        """,
        (*eval_seasons, *comp_ids),
    ).fetchone()
    covered_matches = int(covered_row["n"]) if covered_row else 0
    return (covered_matches / total_matches) >= 0.80


def _compute_group_metrics(
    records: Sequence[BacktestMatchRecord],
    *,
    model_key: str,
) -> dict[str, Any]:
    n = len(records)
    if n == 0:
        raise ValueError("Cannot compute model-card metrics on an empty record set")

    outcome_hits = 0
    top1_hits = 0
    top3_hits = 0
    home_wins = 0
    ll_sum = 0.0
    rps_sum = 0.0

    for rec in records:
        pred = rec.predictions[model_key]
        probs = pred.probabilities
        actual_out = match_outcome(rec.home_goals, rec.away_goals)
        pred_out = _top_outcome_label(probs.home_win, probs.draw, probs.away_win)
        if pred_out == actual_out:
            outcome_hits += 1

        actual_score = (rec.home_goals, rec.away_goals)
        top3_scores = {sc for sc, _ in pred.top_scorelines[:3]}
        if actual_score == pred.predicted_score:
            top1_hits += 1
        if actual_score in top3_scores or actual_score == pred.predicted_score:
            top3_hits += 1

        if rec.home_goals > rec.away_goals:
            home_wins += 1

        ll_sum += log_loss_single(probs, actual_out)
        rps_sum += ranked_probability_score_single(probs, actual_out)

    top1_rate = round(top1_hits / n, 6)
    top3_rate = round(max(top1_hits, top3_hits) / n, 6)
    return {
        "outcome_accuracy": round(outcome_hits / n, 6),
        "exact_score_top1_hit_rate": top1_rate,
        "exact_score_top3_hit_rate": top3_rate,
        "log_loss": round(ll_sum / n, 6),
        "rps": round(rps_sum / n, 6),
        "always_home_win_accuracy": round(home_wins / n, 6),
    }


def build_model_card_from_records(
    records: Sequence[BacktestMatchRecord],
    *,
    eval_seasons: Sequence[str] = DEFAULT_EVAL_SEASONS,
    scorer_minute_validated: bool = False,
    generated_at: str | None = None,
    model_key: str = "touchline_hybrid_dc",
    thresholds: ConfidenceThresholds = DEFAULT_CONFIDENCE_THRESHOLDS,
) -> dict[str, Any]:
    """Build contract-valid ``model-card.json`` directly from walk-forward backtest records."""
    if not records:
        raise ValueError("Cannot build model card from empty backtest records")

    now_utc = generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    n_total = len(records)
    start_date = min(r.match_date for r in records)
    end_date = max(r.match_date for r in records)
    seasons_contract = [_season_to_contract(s) for s in eval_seasons]

    headline = _compute_group_metrics(records, model_key=model_key)

    # 1. Calibration buckets by top predicted outcome probability (<45, 45-55, 55-65, 65-75, >=75)
    bucket_probs: dict[str, list[float]] = {label: [] for label, _, _ in CALIBRATION_BUCKETS}
    bucket_hits: dict[str, list[int]] = {label: [] for label, _, _ in CALIBRATION_BUCKETS}

    # 2. Deterministic confidence tiers (low / medium / high)
    tier_hits: dict[str, list[int]] = {"low": [], "medium": [], "high": []}

    # 3. Per-league records
    by_league: dict[str, list[BacktestMatchRecord]] = defaultdict(list)

    for rec in records:
        pred = rec.predictions[model_key]
        probs = pred.probabilities
        top_p = top_outcome_probability(probs)
        actual_out = match_outcome(rec.home_goals, rec.away_goals)
        pred_out = _top_outcome_label(probs.home_win, probs.draw, probs.away_win)
        hit = 1 if pred_out == actual_out else 0

        for label, lo, hi in CALIBRATION_BUCKETS:
            if lo <= top_p < hi:
                bucket_probs[label].append(top_p)
                bucket_hits[label].append(hit)
                break

        ent = compute_scoreline_entropy(pred.score_grid, top_scorelines=pred.top_scorelines)
        tier = classify_confidence_tier(probs, scoreline_entropy=ent, thresholds=thresholds)
        tier_hits[tier].append(hit)
        by_league[rec.competition_code].append(rec)

    calibration_buckets: list[dict[str, Any]] = []
    for label, _, _ in CALIBRATION_BUCKETS:
        b_n = len(bucket_hits[label])
        if b_n == 0:
            calibration_buckets.append(
                {
                    "bucket_label": label,
                    "n": 0,
                    "mean_predicted_probability": None,
                    "observed_hit_rate": None,
                }
            )
        else:
            calibration_buckets.append(
                {
                    "bucket_label": label,
                    "n": b_n,
                    "mean_predicted_probability": round(sum(bucket_probs[label]) / b_n, 6),
                    "observed_hit_rate": round(sum(bucket_hits[label]) / b_n, 6),
                }
            )

    confidence_tiers: dict[str, dict[str, Any]] = {}
    for tier_name in ("low", "medium", "high"):
        t_n = len(tier_hits[tier_name])
        confidence_tiers[tier_name] = {
            "n": t_n,
            "observed_hit_rate": round(sum(tier_hits[tier_name]) / t_n, 6) if t_n > 0 else None,
        }

    per_league: dict[str, dict[str, Any]] = {}
    for code in TOP5_LEAGUE_CODES:
        lg_recs = by_league.get(code, [])
        if not lg_recs:
            raise ValueError(f"Missing backtest records for league {code}; cannot build model card")
        per_league[code] = {
            "n": len(lg_recs),
            **_compute_group_metrics(lg_recs, model_key=model_key),
        }

    return {
        "schema_version": 1,
        "schema_minor_version": 1,
        "generated_at": now_utc,
        "backtest_window": {
            "start_date": start_date,
            "end_date": end_date,
            "seasons": seasons_contract,
            "matches_evaluated": n_total,
        },
        "headline_metrics": headline,
        "calibration_buckets": calibration_buckets,
        "confidence_tiers": confidence_tiers,
        "per_league": per_league,
        "scorer_minute_validated": bool(scorer_minute_validated),
    }


def _store_backtest_fingerprint(
    store: TouchlineStore,
    eval_seasons: Sequence[str],
) -> tuple[bool, str]:
    """Check whether ``store`` has full 5-league backtest data and return cache fingerprint."""
    placeholders = ",".join("?" for _ in eval_seasons)
    comp_ids = tuple(c.competition_id for c in TOP5_COMPETITIONS)
    comp_placeholders = ",".join("?" for _ in comp_ids)
    rows = store.conn.execute(
        f"""
        SELECT competition_id, COUNT(*) AS n
        FROM matches
        WHERE status = 'FINISHED'
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
          AND season_id IN ({placeholders})
          AND competition_id IN ({comp_placeholders})
        GROUP BY competition_id
        """,
        (*eval_seasons, *comp_ids),
    ).fetchall()
    counts = {str(r["competition_id"]): int(r["n"]) for r in rows}
    has_all_five = all(counts.get(cid, 0) >= 30 for cid in comp_ids)
    if not has_all_five:
        return False, ""

    # Also require pre-test history so walk-forward Dixon-Coles has warm-up data
    min_season = min(eval_seasons)
    hist_row = store.conn.execute(
        f"""
        SELECT COUNT(*) AS n
        FROM matches
        WHERE status = 'FINISHED'
          AND home_goals IS NOT NULL
          AND away_goals IS NOT NULL
          AND season_id < ?
          AND competition_id IN ({comp_placeholders})
        """,
        (min_season, *comp_ids),
    ).fetchone()
    if int(hist_row["n"] if hist_row else 0) < 100:
        return False, ""

    scorer_ok = has_historical_scorer_backtest_coverage(store, eval_seasons)
    fp = json.dumps(
        {
            "cache_version": MODEL_CARD_CACHE_VERSION,
            "eval_seasons": list(eval_seasons),
            "counts": dict(sorted(counts.items())),
            "scorer_minute_validated": scorer_ok,
        },
        sort_keys=True,
    )
    return True, fp


def build_or_load_model_card(
    store: TouchlineStore,
    *,
    eval_seasons: tuple[str, ...] = DEFAULT_EVAL_SEASONS,
    generated_at: str | None = None,
    cache_path: Path | None = None,
    force_recompute: bool = False,
) -> dict[str, Any] | None:
    """Compute or load cached walk-forward ``model-card.json`` if 5-league backtest data exists."""
    ready, fingerprint = _store_backtest_fingerprint(store, eval_seasons)
    if not ready:
        return None

    now_utc = generated_at or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    eff_cache = cache_path or (store.db_path.parent / "model-card-cache.json")

    if not force_recompute and eff_cache.exists():
        try:
            cached = json.loads(eff_cache.read_text(encoding="utf-8"))
            if (
                isinstance(cached, dict)
                and cached.get("fingerprint") == fingerprint
                and isinstance(cached.get("model_card"), dict)
            ):
                card = dict(cached["model_card"])
                card["generated_at"] = now_utc
                return card
        except (OSError, ValueError):
            pass

    logger.info("Computing walk-forward model card across %s...", eval_seasons)
    report = run_walk_forward_backtest(
        store,
        eval_seasons=eval_seasons,
        run_elo_tuning=False,
        run_2026_xg_ablation=False,
        hybrid_only=True,
    )
    scorer_ok = has_historical_scorer_backtest_coverage(store, eval_seasons)
    card = build_model_card_from_records(
        report.records,
        eval_seasons=eval_seasons,
        scorer_minute_validated=scorer_ok,
        generated_at=now_utc,
    )
    try:
        eff_cache.parent.mkdir(parents=True, exist_ok=True)
        eff_cache.write_text(
            json.dumps({"fingerprint": fingerprint, "model_card": card}, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning("Could not write model-card cache %s: %s", eff_cache, exc)
    return card
