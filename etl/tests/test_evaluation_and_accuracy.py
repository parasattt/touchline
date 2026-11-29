"""Tests for post-match evaluation ledger, accuracy.json, and prediction export contracts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from touchline.config import REPO_ROOT
from touchline.db.store import TouchlineStore
from touchline.export import export_static_site
from touchline.models.evaluate import build_accuracy_payload, evaluate_finished_predictions
from touchline.reconciliation.matcher import EntityReconciler


def _validator(schema_name: str) -> Draft202012Validator:
    contracts_dir = REPO_ROOT / "contracts"
    defs = json.loads((contracts_dir / "definitions.json").read_text(encoding="utf-8"))
    schema = json.loads((contracts_dir / schema_name).read_text(encoding="utf-8"))
    registry: Registry[Any] = Registry().with_resource(defs["$id"], Resource.from_contents(defs))
    return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())


def _store_pred(
    store: TouchlineStore,
    *,
    match_id: str,
    pred_h: int,
    pred_a: int,
    probs: tuple[float, float, float],
    generated_at: str = "2026-11-20T10:00:00Z",
) -> None:
    for lang, why_txt in (
        ("en", "Grounded baseline preview highlighting expected goals and recent league form."),
        ("kk", "Күтілетін голдар мен соңғы лига көрсеткіштеріне негізделген болжам."),
        ("ru", "Прогноз основан на ожидаемых голах и текущей форме команд в лиге."),
    ):
        envelope = {
            "used_fallback": True,
            "retry_count": 0,
            "output": {
                "predicted_score": {"home": pred_h, "away": pred_a},
                "probabilities": {
                    "home_win": probs[0],
                    "draw": probs[1],
                    "away_win": probs[2],
                },
                "predicted_scorers": [],
                "key_factors": [{"id": "home_edge", "label": f"Factor ({lang})"}],
                "why": why_txt,
            },
            "baseline_snapshot": {
                "model_name": "touchline_hybrid_dc",
                "expected_goals": {"home": 1.55, "away": 1.05},
                "top_scorelines": [
                    {"score": {"home": pred_h, "away": pred_a}, "probability": 0.14},
                    {"score": {"home": 1, "away": 0}, "probability": 0.11},
                ],
                "confidence": max(probs),
                "lineup_status": None,
                "lineups": {"home": None, "away": None},
                "data_gaps": ["shot_xg", "player_xg", "player_xa", "injuries", "suspensions"],
            },
        }
        store.upsert_prediction(
            prediction_id=f"pred-{match_id}-{lang}",
            match_id=match_id,
            version="v1",
            generated_at=generated_at,
            model="deterministic_fallback",
            prompt_version="v1.0",
            inputs_hash="a" * 64,
            lang=lang,
            payload_json=json.dumps(envelope, ensure_ascii=False),
        )


def test_empty_accuracy_ledger_is_honest_and_schema_valid(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "empty.sqlite")
    store.init_schema()
    try:
        payload = build_accuracy_payload(store, generated_at="2026-11-29T08:00:00Z")
        assert payload["evaluated_count"] == 0
        assert payload["outcome_hit_rate"] is None
        assert payload["rps"] is None
        assert payload["brier"] is None
        assert payload["exact_score_hits"] == 0
        assert payload["evaluated_predictions"] == []
        errs = list(_validator("accuracy.schema.json").iter_errors(payload))
        assert errs == []
    finally:
        store.close()


def test_post_match_evaluation_invariants_and_full_export_contracts(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "eval.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    # Seed 3 finished matches (exact draw hit w/ home fav probs, outcome hit, miss) + 1 scheduled
    with store.transaction():
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:manchester-city",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=12,
            kickoff_utc="2026-11-22T16:30:00Z",
            match_date="2026-11-22",
            status="FINISHED",
            home_club_id="arsenal",
            away_club_id="manchester-city",
            home_goals=1,
            away_goals=1,
            venue="Emirates Stadium",
        )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:liverpool:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=12,
            kickoff_utc="2026-11-22T14:00:00Z",
            match_date="2026-11-22",
            status="FINISHED",
            home_club_id="liverpool",
            away_club_id="chelsea",
            home_goals=3,
            away_goals=1,
            venue="Anfield",
        )
        store.upsert_match(
            match_id="esp-la-liga:2026-27:real-madrid:vs:barcelona",
            competition_id="esp-la-liga",
            competition_type="league",
            season_id="2026-27",
            matchweek=12,
            kickoff_utc="2026-11-22T20:00:00Z",
            match_date="2026-11-22",
            status="FINISHED",
            home_club_id="real-madrid",
            away_club_id="barcelona",
            home_goals=0,
            away_goals=2,
            venue="Santiago Bernabéu",
        )
        store.upsert_match(
            match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=13,
            kickoff_utc="2026-11-30T15:00:00Z",
            match_date="2026-11-30",
            status="SCHEDULED",
            home_club_id="chelsea",
            away_club_id="arsenal",
            venue="Stamford Bridge",
        )

    # Edge case: predicted 1-1 exact hit even though home_win prob (0.48) > draw prob (0.28)
    _store_pred(
        store,
        match_id="eng-premier-league:2026-27:arsenal:vs:manchester-city",
        pred_h=1,
        pred_a=1,
        probs=(0.48, 0.28, 0.24),
    )
    # Outcome hit (predicted 2-0 home win, actual 3-1 home win)
    _store_pred(
        store,
        match_id="eng-premier-league:2026-27:liverpool:vs:chelsea",
        pred_h=2,
        pred_a=0,
        probs=(0.60, 0.22, 0.18),
    )
    # Miss (predicted 2-1 home win, actual 0-2 away win)
    _store_pred(
        store,
        match_id="esp-la-liga:2026-27:real-madrid:vs:barcelona",
        pred_h=2,
        pred_a=1,
        probs=(0.55, 0.25, 0.20),
    )
    # Upcoming scheduled fixture prediction
    _store_pred(
        store,
        match_id="eng-premier-league:2026-27:chelsea:vs:arsenal",
        pred_h=1,
        pred_a=2,
        probs=(0.30, 0.26, 0.44),
    )

    try:
        # Evaluate twice -> idempotent, exact 3 finished matches evaluated
        ev1 = evaluate_finished_predictions(store, evaluated_at="2026-11-29T08:00:00Z")
        ev2 = evaluate_finished_predictions(store, evaluated_at="2026-11-29T08:00:00Z")
        assert len(ev1) == 3
        assert len(ev2) == 3

        exports_dir = tmp_path / "exports"
        export_static_site(store, exports_dir, generated_at="2026-11-29T08:00:00Z")

        # 1. Validate accuracy.json against contracts/accuracy.schema.json + exact mean invariants
        acc = json.loads((exports_dir / "accuracy.json").read_text(encoding="utf-8"))
        assert list(_validator("accuracy.schema.json").iter_errors(acc)) == []
        assert acc["evaluated_count"] == 3
        assert acc["exact_score_hits"] == 1
        assert acc["outcome_hit_rate"] == pytest.approx(2 / 3, abs=1e-6)
        rows = acc["evaluated_predictions"]
        assert acc["rps"] == pytest.approx(sum(r["rps"] for r in rows) / 3, abs=1e-6)
        assert acc["brier"] == pytest.approx(sum(r["brier"] for r in rows) / 3, abs=1e-6)
        for row in rows:
            if row["exact_score_hit"]:
                assert row["outcome_hit"] is True

        # 2. Validate finished predicted match has BOTH prediction AND prediction_vs_actual
        fin_doc = json.loads(
            (exports_dir / "match" / "PL_2026-2027_arsenal_vs_manchester-city.json").read_text(
                encoding="utf-8"
            )
        )
        assert list(_validator("match.schema.json").iter_errors(fin_doc)) == []
        assert fin_doc["prediction"] is not None
        assert fin_doc["prediction_vs_actual"] is not None
        assert fin_doc["prediction_vs_actual"]["exact_score_hit"] is True
        assert fin_doc["prediction_vs_actual"]["outcome_hit"] is True

        # 3. Validate upcoming scheduled match has prediction AND null prediction_vs_actual
        sched_doc = json.loads(
            (exports_dir / "match" / "PL_2026-2027_chelsea_vs_arsenal.json").read_text(
                encoding="utf-8"
            )
        )
        assert list(_validator("match.schema.json").iter_errors(sched_doc)) == []
        assert sched_doc["prediction"] is not None
        assert sched_doc["prediction_vs_actual"] is None

        # 4. Validate club page next_fixtures includes non-null prediction_preview
        club_doc = json.loads((exports_dir / "club" / "chelsea.json").read_text(encoding="utf-8"))
        assert list(_validator("club.schema.json").iter_errors(club_doc)) == []
        assert club_doc["next_fixtures"][0]["prediction_preview"] is not None
        assert club_doc["next_fixtures"][0]["prediction_preview"]["predicted_score"] == {
            "home": 1,
            "away": 2,
        }

        # 5. Validate meta.json carries real model_version & prompt_version
        meta_doc = json.loads((exports_dir / "meta.json").read_text(encoding="utf-8"))
        assert list(_validator("meta.schema.json").iter_errors(meta_doc)) == []
        assert meta_doc["model_version"] == "touchline_hybrid_dc+deterministic_fallback"
        assert meta_doc["prompt_version"] == "v1.0"
    finally:
        store.close()
