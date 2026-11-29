"""Tests for rolling 2-day ESPN freshness, T-2h lineup polling, and LLM loss-learning feedback."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from touchline.adapters.espn import scoreboard_ttl_seconds
from touchline.config import CURRENT_SEASON
from touchline.db.store import TouchlineStore
from touchline.llm import generate_trilingual_prediction
from touchline.models.dixon_coles import MatchPrediction
from touchline.models.evaluate import evaluate_finished_predictions
from touchline.models.feature_pack import build_match_feature_pack
from touchline.models.metrics import OutcomeProbs
from touchline.pipeline import should_fetch_espn_detail
from touchline.reconciliation.matcher import EntityReconciler


def test_espn_scoreboard_rolling_2_day_freshness_window() -> None:
    now = datetime(2026, 11, 29, 4, 0, 0, tzinfo=UTC)
    # Historical seasons are always immutable
    assert scoreboard_ttl_seconds("20251128", "2025-26", now) is None
    # Strictly older than 2 UTC days -> immutable
    assert scoreboard_ttl_seconds("20261126", CURRENT_SEASON, now) is None
    # Rolling 2-day matchday window (2026-11-27 through 2026-11-30) -> 10-min TTL
    assert scoreboard_ttl_seconds("20261127", CURRENT_SEASON, now) == pytest.approx(600.0)
    assert scoreboard_ttl_seconds("20261128", CURRENT_SEASON, now) == pytest.approx(600.0)
    assert scoreboard_ttl_seconds("20261129", CURRENT_SEASON, now) == pytest.approx(600.0)
    assert scoreboard_ttl_seconds("20261130", CURRENT_SEASON, now) == pytest.approx(600.0)
    # Farther future current-season dates -> 6-hour TTL for schedule changes
    assert scoreboard_ttl_seconds("20261210", CURRENT_SEASON, now) == pytest.approx(3600.0 * 6)


def test_espn_t_minus_2h_prematch_lineup_polling_window() -> None:
    now = datetime(2026, 11, 29, 14, 0, 0, tzinfo=UTC)
    assert should_fetch_espn_detail("FINISHED", "2026-11-20T15:00:00Z", now) is True
    assert should_fetch_espn_detail("IN_PLAY", "2026-11-29T13:30:00Z", now) is True
    # 1 hour before kickoff -> fetch confirmed lineups!
    assert should_fetch_espn_detail("TIMED", "2026-11-29T15:00:00Z", now) is True
    # 2 hours past kickoff (maybe status hasn't flipped yet) -> fetch!
    assert should_fetch_espn_detail("SCHEDULED", "2026-11-29T12:00:00Z", now) is True
    # 24 hours away -> do not poll summary yet
    assert should_fetch_espn_detail("SCHEDULED", "2026-11-30T15:00:00Z", now) is False
    # Date-only sentinel -> skip
    assert should_fetch_espn_detail("SCHEDULED", "2026-11-29T00:00:00Z", now) is False


def test_llm_loss_learning_feedback_flows_leak_free_into_feature_pack_and_narratives(
    tmp_path: Path,
) -> None:
    store = TouchlineStore(tmp_path / "feedback.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    # 1. Real Madrid vs Alaves predicted 2-0, actually finished 1-2 on 2026-11-28
    with store.transaction():
        store.upsert_match(
            match_id="esp-la-liga:2026-27:real-madrid:vs:deportivo-alaves",
            competition_id="esp-la-liga",
            competition_type="league",
            season_id="2026-27",
            matchweek=14,
            kickoff_utc="2026-11-28T20:00:00Z",
            match_date="2026-11-28",
            status="FINISHED",
            home_club_id="real-madrid",
            away_club_id="deportivo-alaves",
            home_goals=1,
            away_goals=2,
            venue="Santiago Bernabéu",
        )
        # Next Real Madrid match on 2026-12-06
        store.upsert_match(
            match_id="esp-la-liga:2026-27:real-madrid:vs:getafe",
            competition_id="esp-la-liga",
            competition_type="league",
            season_id="2026-27",
            matchweek=15,
            kickoff_utc="2026-12-06T20:00:00Z",
            match_date="2026-12-06",
            status="SCHEDULED",
            home_club_id="real-madrid",
            away_club_id="getafe",
            venue="Santiago Bernabéu",
        )
        # Future evaluated match ON/AFTER 2026-12-06 must NOT leak into 2026-12-06 feedback
        store.upsert_match(
            match_id="esp-la-liga:2026-27:real-madrid:vs:sevilla",
            competition_id="esp-la-liga",
            competition_type="league",
            season_id="2026-27",
            matchweek=16,
            kickoff_utc="2026-12-12T20:00:00Z",
            match_date="2026-12-12",
            status="FINISHED",
            home_club_id="real-madrid",
            away_club_id="sevilla",
            home_goals=0,
            away_goals=3,
        )

    for mid in (
        "esp-la-liga:2026-27:real-madrid:vs:deportivo-alaves",
        "esp-la-liga:2026-27:real-madrid:vs:sevilla",
    ):
        envelope = {
            "used_fallback": True,
            "retry_count": 0,
            "output": {
                "predicted_score": {"home": 2, "away": 0},
                "probabilities": {"home_win": 0.75, "draw": 0.16, "away_win": 0.09},
                "predicted_scorers": [],
                "key_factors": [{"id": "home_edge", "label": "Home edge"}],
                "why": "Real Madrid are strong home favourites based on expected goals.",
            },
            "baseline_snapshot": {
                "expected_goals": {"home": 2.4, "away": 0.7},
                "top_scorelines": [{"score": {"home": 2, "away": 0}, "probability": 0.16}],
                "confidence": 0.75,
            },
        }
        store.upsert_prediction(
            prediction_id=f"pred-{mid}-en",
            match_id=mid,
            version="v1",
            generated_at="2026-11-27T12:00:00Z",
            model="deterministic_fallback",
            prompt_version="v1.0",
            inputs_hash="c" * 64,
            lang="en",
            payload_json=json.dumps(envelope),
        )

    try:
        evaluate_finished_predictions(store, evaluated_at="2026-11-29T05:00:00Z")

        pred = MatchPrediction(
            home_club_id="real-madrid",
            away_club_id="getafe",
            probabilities=OutcomeProbs(0.68, 0.20, 0.12),
            home_xg=2.05,
            away_xg=0.78,
            predicted_score=(0, 0),
            top_scorelines=(((0, 0), 0.12), ((1, 0), 0.11)),
            score_grid=((0.0,),),
            rho=-0.04,
            model_name="touchline_hybrid_dc",
            xg_source_used=None,
            dc_weight_used=0.65,
            xg_weight_used=0.0,
        )

        # Build feature pack as of 2026-12-06 -> must include 2026-11-28 miss ONLY (no 12-12 leak)
        pack = build_match_feature_pack(
            store,
            match_id="esp-la-liga:2026-27:real-madrid:vs:getafe",
            baseline_prediction=pred,
            all_appearances=[],
            form_ratings={},
            goal_timings=[],
            as_of_date="2026-12-06",
        )
        fb = pack.prediction_feedback
        assert fb is not None
        assert fb.global_evaluated_count == 1
        assert fb.home_club_feedback.evaluated_matches == 1
        assert fb.home_club_feedback.outcome_hits == 0
        assert fb.home_club_feedback.mean_goal_error == pytest.approx(1.0)
        assert len(fb.home_club_feedback.recent_misses) == 1
        assert fb.home_club_feedback.recent_misses[0].actual_score == "1-2"
        assert fb.home_club_feedback.recent_misses[0].predicted_score == "2-0"

        # Verify trilingual generation consumes the miss cleanly in en/kk/ru and passes validation
        res = generate_trilingual_prediction(store, pack, client=None)
        for lang in ("en", "kk", "ru"):
            out = res.by_lang[lang].output
            assert "1-2" in out.why
            assert any(kf.id == "recent_upset_caution" for kf in out.key_factors)
    finally:
        store.close()


def test_predict_pipeline_evaluates_before_generating_and_surfaces_upset_chip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """predict_pipeline must score finished matches BEFORE predicting so misses feed in at once."""
    from dataclasses import replace

    from touchline import predict_pipeline as pp
    from touchline.config import Settings

    call_order: list[str] = []

    def fake_evaluate(store: TouchlineStore, **_kwargs: object) -> list[object]:
        call_order.append("evaluate")
        return []

    def fake_elo(*_args: object, **_kwargs: object) -> tuple[dict[str, float], list[object]]:
        call_order.append("elo")
        return {}, []

    monkeypatch.setattr(pp, "evaluate_finished_predictions", fake_evaluate)
    monkeypatch.setattr(pp, "compute_chronological_elo", fake_elo)

    store = TouchlineStore(tmp_path / "order.sqlite")
    store.init_schema()
    store.seed_competitions_and_seasons()
    try:
        settings = replace(
            Settings.from_env(),
            db_path=tmp_path / "order.sqlite",
            raw_cache_dir=tmp_path / "raw",
            llm_api_key=None,
        )
        pp.run_prediction_and_evaluation_pipeline(
            store,
            settings,
            as_of_date="2026-11-29",
            export_json=False,
        )
        assert call_order[:2] == ["evaluate", "elo"]
    finally:
        store.close()
