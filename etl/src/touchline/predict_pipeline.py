"""Phase 3 Prediction, Evaluation, and Static Export CLI pipeline.

Fits the tuned hybrid Dixon-Coles baseline per Top-5 league, computes Form Ratings,
Probable XIs, coherent scorer scenarios, and localized (en/kk/ru) cached predictions
for upcoming fixtures, scores finished predicted matches into ``evaluations``, emits
GitHub Actions step summaries & fail-loud fallback warnings, and exports
contract-validated static JSON under ``data/exports/``.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import TextIO

from touchline.config import CURRENT_SEASON, TOP5_COMPETITIONS, Settings
from touchline.db.store import TouchlineStore
from touchline.elo import compute_chronological_elo
from touchline.export import DEFAULT_EXPORTS_DIR, export_static_site
from touchline.llm import (
    SUPPORTED_LANGS,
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
from touchline.models.feature_pack import build_match_feature_pack
from touchline.models.form_rating import compute_form_ratings, load_appearances_from_store
from touchline.models.scorer_allocator import load_goal_timings_from_store

logger = logging.getLogger("touchline.predict_pipeline")

FALLBACK_WARNING_THRESHOLD = 0.10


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
        f"total_fallbacks={total_fallbacks}/{total_localized}, calls_made={llm_calls_made})."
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
        lines = [
            f"### Touchline Prediction Run (`as_of={as_of_date}`)",
            "",
            "| Metric | Value |",
            "| --- | --- |",
            f"| Model used | `{model_used}` |",
            f"| Upcoming matches processed | {predicted_matches} |",
            f"| LLM API calls made | {llm_calls_made} |",
            f"| LLM predictions generated | {llm_generated} |",
            f"| SQLite cache hits | {cache_hits} |",
            f"| Fallback count (fresh / total) | {fallback_generated} / {total_fallbacks} |",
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
    langs: Sequence[SupportedLang] = SUPPORTED_LANGS,
    export_json: bool = True,
    exports_dir: Path = DEFAULT_EXPORTS_DIR,
    season_id: str = CURRENT_SEASON,
    force_refresh: bool = False,
    now_utc: datetime | None = None,
    step_summary_path: Path | None = None,
    annotation_stream: TextIO | None = None,
) -> dict[str, int]:
    """Evaluate finished predictions, generate cached upcoming predictions, and export JSON."""
    logger.info("Running Phase 3 prediction & evaluation pipeline as_of=%s", as_of_date)
    # Score newly finished pre-match predictions FIRST so any recent misses immediately
    # feed into upcoming MatchFeaturePack.prediction_feedback on the same pipeline run.
    evals = evaluate_finished_predictions(store)

    all_elo = load_elo_match_inputs(store)
    _, daily = compute_chronological_elo(all_elo, config=TUNED_ELO_CONFIG, as_of_date=as_of_date)
    elo_map = {(cid, dt): val for cid, dt, val, *_ in daily}
    xg_map, _ = _load_xg_and_offline_odds(store)

    apps = load_appearances_from_store(store, as_of_date=as_of_date, season_ids=(season_id,))
    ratings = compute_form_ratings(apps, as_of_date=as_of_date)
    timings = load_goal_timings_from_store(store, as_of_date=as_of_date, season_ids=(season_id,))

    horizon_end = (date.fromisoformat(as_of_date) + timedelta(days=horizon_days)).isoformat()
    client = create_llm_client(settings)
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

    try:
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
            model = TouchlineDixonColesModel.fit(
                hist, as_of_date=as_of_date, config=TUNED_HYBRID_CONFIG
            )

            upcoming = store.conn.execute(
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

            for row in upcoming:
                mid = str(row["match_id"])
                pack = build_match_feature_pack(
                    store,
                    match_id=mid,
                    baseline_model=model,
                    all_appearances=apps,
                    form_ratings=ratings,
                    goal_timings=timings,
                    as_of_date=as_of_date,
                    now_utc=now_utc,
                )
                trilingual = generate_trilingual_prediction(
                    store,
                    pack,
                    langs=langs,
                    client=client,
                    force_refresh=force_refresh,
                )
                generated_matches += 1
                for gp in trilingual.by_lang.values():
                    llm_calls_made += gp.llm_calls_made
                    if gp.cache_hit:
                        cache_hits += 1
                        if gp.used_fallback:
                            cached_fallbacks += 1
                    elif gp.used_fallback:
                        fallbacks += 1
                    else:
                        llm_generated += 1
    finally:
        if client is not None:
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
            langs=parsed_langs or SUPPORTED_LANGS,
            export_json=not args.skip_export,
            force_refresh=args.force_refresh,
            now_utc=now_dt,
        )
        print("Prediction & evaluation completed:", summary)
    finally:
        store.close()


if __name__ == "__main__":
    main(sys.argv[1:])
