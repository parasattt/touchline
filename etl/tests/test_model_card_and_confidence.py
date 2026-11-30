"""Unit & contract tests for A17: deterministic confidence, model-card.json, & honest narrative."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource
from touchline.config import REPO_ROOT
from touchline.db.store import TouchlineStore
from touchline.export import export_static_site
from touchline.llm.fallback import build_deterministic_fallback
from touchline.llm.schemas import (
    LlmValidationError,
    SupportedLang,
    validate_llm_output_against_feature_pack,
)
from touchline.llm.service import generate_trilingual_prediction
from touchline.models.backtest import BacktestMatchRecord
from touchline.models.confidence import (
    DEFAULT_CONFIDENCE_THRESHOLDS,
    classify_confidence_tier,
    compute_scoreline_entropy,
    resolve_predicted_score_probability,
)
from touchline.models.dixon_coles import MatchPrediction
from touchline.models.evaluate import build_exported_predictions_map
from touchline.models.feature_pack import MatchFeaturePack, build_match_feature_pack
from touchline.models.form_rating import AppearanceRecord, compute_form_ratings
from touchline.models.metrics import OutcomeProbs
from touchline.models.model_card import (
    build_model_card_from_records,
    has_historical_scorer_backtest_coverage,
)
from touchline.reconciliation.matcher import EntityReconciler


def _contract_validator(schema_name: str) -> Draft202012Validator:
    contracts_dir = REPO_ROOT / "contracts"
    defs = json.loads((contracts_dir / "definitions.json").read_text(encoding="utf-8"))
    schema = json.loads((contracts_dir / schema_name).read_text(encoding="utf-8"))
    registry: Registry[Any] = Registry().with_resource(defs["$id"], Resource.from_contents(defs))
    return Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())


def _make_score_grid(sharp: bool) -> tuple[tuple[float, ...], ...]:
    """Return a normalized 4x4 scoreline probability grid (sharp=low entropy vs flat=high)."""
    if sharp:
        raw = [
            [0.04, 0.02, 0.01, 0.005],
            [0.34, 0.08, 0.02, 0.005],
            [0.26, 0.07, 0.015, 0.005],
            [0.09, 0.03, 0.005, 0.005],
        ]
    else:
        raw = [[1.0 / 16.0] * 4 for _ in range(4)]
    total = sum(sum(row) for row in raw)
    return tuple(tuple(v / total for v in row) for row in raw)


def _seed_pack_with_probs(
    tmp_path: Path,
    *,
    probs: OutcomeProbs,
    score_grid: tuple[tuple[float, ...], ...] | None = None,
    predicted_score: tuple[int, int] = (2, 1),
    top_scorelines: tuple[tuple[tuple[int, int], float], ...] | None = None,
) -> tuple[TouchlineStore, MatchFeaturePack]:
    store = TouchlineStore(tmp_path / "a17_pack.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    with store.transaction():
        store.upsert_match(
            match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
            competition_id="eng-premier-league",
            competition_type="league",
            season_id="2026-27",
            matchweek=13,
            kickoff_utc="2026-12-05T15:00:00Z",
            match_date="2026-12-05",
            status="SCHEDULED",
            home_club_id="arsenal",
            away_club_id="chelsea",
            venue="Emirates Stadium",
        )
        store.upsert_elo_batch(
            [
                ("arsenal", "2026-12-04", 1780.0, "eng-premier-league", 12, "internal_v2"),
                ("chelsea", "2026-12-04", 1630.0, "eng-premier-league", 12, "internal_v2"),
            ]
        )

    apps: list[AppearanceRecord] = []
    for cid in ("arsenal", "chelsea"):
        squad = [
            (f"{cid}-gk", f"{cid} GK", "GK", 1, True),
            (f"{cid}-lb", f"{cid} LB", "DF", 3, True),
            (f"{cid}-lcb", f"{cid} LCB", "DF", 6, True),
            (f"{cid}-rcb", f"{cid} RCB", "DF", 5, True),
            (f"{cid}-rb", f"{cid} RB", "DF", 2, True),
            (f"{cid}-ldm", f"{cid} LDM", "MF", 8, True),
            (f"{cid}-rdm", f"{cid} RDM", "MF", 4, True),
            (f"{cid}-lw", f"{cid} LW", "MF", 11, True),
            (f"{cid}-cam", f"{cid} CAM", "MF", 10, True),
            (f"{cid}-rw", f"{cid} RW", "MF", 7, True),
            (f"{cid}-st", f"{cid} Striker", "FW", 9, True),
        ]
        for i in range(4):
            dt = (date(2026, 10, 1) + timedelta(days=7 * i)).isoformat()
            mid = f"{cid}-hist-{i}"
            for pid, pname, pos, fp, starter in squad:
                apps.append(
                    AppearanceRecord(
                        match_id=mid,
                        match_date=dt,
                        player_id=pid,
                        player_name=pname,
                        club_id=cid,
                        position=pos,
                        primary_position=pos,
                        formation_place=fp,
                        started=starter,
                        minutes_played=90,
                        goals=1 if pid.endswith("-st") else 0,
                        assists=1 if pid.endswith("-cam") else 0,
                        shots=4 if pid.endswith("-st") else 1,
                        shots_on_target=2 if pid.endswith("-st") else 0,
                        yellow_cards=0,
                        red_cards=0,
                        fouls_committed=1,
                        fouls_suffered=1,
                        saves=3 if pos == "GK" else 0,
                        goals_conceded=1 if pos == "GK" else 0,
                        team_goals_for=2,
                        team_goals_against=1,
                    )
                )

    ratings = compute_form_ratings(apps, as_of_date="2026-12-04")
    eff_top = top_scorelines or (
        (predicted_score, 0.145),
        ((1, 0), 0.118),
        ((1, 1), 0.104),
        ((2, 0), 0.095),
        ((0, 0), 0.082),
    )
    eff_grid = score_grid if score_grid is not None else _make_score_grid(sharp=True)
    pred = MatchPrediction(
        home_club_id="arsenal",
        away_club_id="chelsea",
        probabilities=probs,
        home_xg=1.82,
        away_xg=0.94,
        predicted_score=predicted_score,
        top_scorelines=eff_top,
        score_grid=eff_grid,
        rho=-0.04,
        model_name="touchline_hybrid_dc",
        xg_source_used="football_data_co_uk",
        dc_weight_used=0.65,
        xg_weight_used=0.35,
    )
    pack = build_match_feature_pack(
        store,
        match_id="eng-premier-league:2026-27:arsenal:vs:chelsea",
        baseline_prediction=pred,
        all_appearances=apps,
        form_ratings=ratings,
        goal_timings=[],
        as_of_date="2026-12-04",
    )
    return store, pack


def test_deterministic_confidence_thresholds_and_entropy() -> None:
    sharp_ent = compute_scoreline_entropy(_make_score_grid(sharp=True))
    flat_ent = compute_scoreline_entropy(_make_score_grid(sharp=False))
    assert sharp_ent < flat_ent

    # High requires BOTH top_p >= high_min_prob AND entropy <= high_max_entropy
    assert (
        classify_confidence_tier(
            OutcomeProbs(0.70, 0.18, 0.12),
            scoreline_entropy=2.70,
            thresholds=DEFAULT_CONFIDENCE_THRESHOLDS,
        )
        == "high"
    )
    # High probability with noisy scoreline distribution (entropy > 3.05, <= 3.15) downgrades
    assert (
        classify_confidence_tier(
            OutcomeProbs(0.70, 0.18, 0.12),
            scoreline_entropy=3.10,
            thresholds=DEFAULT_CONFIDENCE_THRESHOLDS,
        )
        == "medium"
    )
    # Very noisy scoreline distribution (entropy > 3.15) downgrades all the way to low
    assert (
        classify_confidence_tier(
            OutcomeProbs(0.70, 0.18, 0.12),
            scoreline_entropy=3.35,
            thresholds=DEFAULT_CONFIDENCE_THRESHOLDS,
        )
        == "low"
    )
    # Medium band
    assert (
        classify_confidence_tier(
            OutcomeProbs(0.54, 0.25, 0.21),
            scoreline_entropy=2.90,
            thresholds=DEFAULT_CONFIDENCE_THRESHOLDS,
        )
        == "medium"
    )
    # Low band (< 0.48)
    assert (
        classify_confidence_tier(
            OutcomeProbs(0.42, 0.29, 0.29),
            scoreline_entropy=2.50,
            thresholds=DEFAULT_CONFIDENCE_THRESHOLDS,
        )
        == "low"
    )

    # Exact scoreline probability lookup agrees with top_scorelines
    top_sl = [
        {"score": {"home": 2, "away": 1}, "probability": 0.145},
        {"score": {"home": 1, "away": 0}, "probability": 0.118},
    ]
    assert resolve_predicted_score_probability((2, 1), top_sl) == pytest.approx(0.145, abs=1e-6)
    assert resolve_predicted_score_probability((1, 0), top_sl) == pytest.approx(0.118, abs=1e-6)


def test_llm_cannot_set_or_override_deterministic_confidence(tmp_path: Path) -> None:
    """LLM outputs attempting to inject confidence/confidence_tier are rejected & never win."""
    store, pack = _seed_pack_with_probs(
        tmp_path,
        probs=OutcomeProbs(0.42, 0.29, 0.29),  # Deterministic tier MUST be 'low'
        score_grid=_make_score_grid(sharp=True),
    )
    try:
        assert pack.baseline["confidence_tier"] == "low"
        good = build_deterministic_fallback(pack, "en").model_dump()

        # 1. Attempting to inject 'confidence_tier': 'high' fails strict Pydantic schema
        injected_tier = {**good, "confidence_tier": "high"}
        with pytest.raises(LlmValidationError, match="Extra inputs are not permitted"):
            validate_llm_output_against_feature_pack(json.dumps(injected_tier), pack, "en")

        # 2. Attempting to inject numeric 'confidence': 0.99 also fails strict schema
        injected_num = {**good, "confidence": 0.99}
        with pytest.raises(LlmValidationError, match="Extra inputs are not permitted"):
            validate_llm_output_against_feature_pack(json.dumps(injected_num), pack, "en")

        # 3. Even if a stubborn LLM tries twice to override confidence, service falls back &
        #    emits the deterministic statistical tier ('low') both in memory and after SQLite export
        class _TamperingClient:
            @property
            def provider_name(self) -> str:
                return "gemini"

            @property
            def model_name(self) -> str:
                return "gemini-3.5-flash-lite"

            @property
            def is_configured(self) -> bool:
                return True

            def generate_json(
                self,
                *,
                system_prompt: str,
                user_prompt: str,
                repair_turns: list[tuple[str, str]] | None = None,
            ) -> str:
                return json.dumps({**good, "confidence_tier": "high"})

            def close(self) -> None:
                pass

        res = generate_trilingual_prediction(
            store, pack, client=_TamperingClient(), generated_at="2026-12-04T12:00:00Z"
        )
        assert res.contract_prediction["confidence_tier"] == "low"
        assert res.contract_prediction["why_source"] == {
            "en": "template",
            "kk": "template",
            "ru": "template",
        }
        exported_map, _, _ = build_exported_predictions_map(store)
        exported_pred = exported_map[pack.match_id]
        assert exported_pred["confidence_tier"] == "low"
        assert exported_pred["predicted_score_probability"] == pytest.approx(0.145, abs=1e-6)
    finally:
        store.close()


def test_model_card_computation_schema_invariants_and_zero_odds(tmp_path: Path) -> None:
    """model-card.json computes honest metrics, validates against C12 schema, & never leaks odds."""
    sharp_grid = _make_score_grid(sharp=True)

    def _rec(
        idx: int,
        comp_id: str,
        code: str,
        season: str,
        match_date: str,
        actual: tuple[int, int],
        probs: OutcomeProbs,
        top_scorelines: tuple[tuple[tuple[int, int], float], ...],
    ) -> BacktestMatchRecord:
        pred = MatchPrediction(
            home_club_id=f"home-{idx}",
            away_club_id=f"away-{idx}",
            probabilities=probs,
            home_xg=1.5,
            away_xg=1.0,
            predicted_score=top_scorelines[0][0],
            top_scorelines=top_scorelines,
            score_grid=sharp_grid,
            rho=-0.04,
            model_name="touchline_hybrid_dc",
            xg_source_used=None,
            dc_weight_used=0.65,
            xg_weight_used=0.0,
        )
        return BacktestMatchRecord(
            match_id=f"{comp_id}:{season}:h{idx}:vs:a{idx}",
            competition_id=comp_id,
            competition_code=code,
            season_id=season,
            match_date=match_date,
            home_club_id=f"home-{idx}",
            away_club_id=f"away-{idx}",
            home_goals=actual[0],
            away_goals=actual[1],
            is_promoted_involved=False,
            predictions={"touchline_hybrid_dc": pred},
            # Intentionally populate offline market odds to verify ZERO leakage into model-card
            offline_market_probs=OutcomeProbs(0.50, 0.25, 0.25),
        )

    top_std = (((2, 1), 0.14), ((1, 0), 0.12), ((1, 1), 0.10), ((2, 0), 0.09), ((0, 1), 0.08))
    records = [
        # PL: <45 bucket (low), actual 2-1 -> outcome hit + top-1 hit + home win
        _rec(
            1,
            "eng-premier-league",
            "PL",
            "2024-25",
            "2024-08-18",
            (2, 1),
            OutcomeProbs(0.40, 0.30, 0.30),
            top_std,
        ),
        # PD: 45-55 bucket (medium), actual 1-0 -> outcome hit + top-3 hit (not top-1) + home win
        _rec(
            2,
            "esp-la-liga",
            "PD",
            "2024-25",
            "2024-09-22",
            (1, 0),
            OutcomeProbs(0.52, 0.26, 0.22),
            top_std,
        ),
        # BL1: 55-65 bucket (medium), actual 0-2 -> miss, not home win
        _rec(
            3,
            "ger-bundesliga",
            "BL1",
            "2025-26",
            "2025-10-10",
            (0, 2),
            OutcomeProbs(0.58, 0.22, 0.20),
            top_std,
        ),
        # SA: 65-75 bucket (high), actual 2-0 -> outcome hit, not in top-3, home win
        _rec(
            4,
            "ita-serie-a",
            "SA",
            "2025-26",
            "2025-11-15",
            (2, 0),
            OutcomeProbs(0.68, 0.19, 0.13),
            top_std,
        ),
        # FL1: <45 bucket (low), actual 1-1 -> outcome miss (home_win fav), top-3 hit, not home win
        _rec(
            5,
            "fra-ligue-1",
            "FL1",
            "2025-26",
            "2026-05-20",
            (1, 1),
            OutcomeProbs(0.42, 0.31, 0.27),
            top_std,
        ),
    ]
    # Note: >=75 bucket intentionally has n=0 to exercise nullable contract invariant!
    card = build_model_card_from_records(
        records,
        eval_seasons=("2024-25", "2025-26"),
        scorer_minute_validated=False,
        generated_at="2026-11-29T12:00:00Z",
    )

    # 1. Strict Draft 2020-12 contract validation
    validator = _contract_validator("model-card.schema.json")
    errors = list(validator.iter_errors(card))
    assert errors == [], f"model-card schema errors: {[e.message for e in errors]}"

    # 2. Exact mathematical verification
    assert card["backtest_window"] == {
        "start_date": "2024-08-18",
        "end_date": "2026-05-20",
        "seasons": ["2024-2025", "2025-2026"],
        "matches_evaluated": 5,
    }
    hm = card["headline_metrics"]
    assert hm["outcome_accuracy"] == pytest.approx(3 / 5, abs=1e-6)
    assert hm["exact_score_top1_hit_rate"] == pytest.approx(1 / 5, abs=1e-6)
    assert hm["exact_score_top3_hit_rate"] == pytest.approx(3 / 5, abs=1e-6)
    assert hm["always_home_win_accuracy"] == pytest.approx(3 / 5, abs=1e-6)
    assert hm["exact_score_top1_hit_rate"] <= hm["exact_score_top3_hit_rate"]
    assert card["scorer_minute_validated"] is False

    # 3. Bucket & tier & per-league sum invariants (matching web/src/lib/data/invariants.ts)
    buckets = card["calibration_buckets"]
    assert [b["bucket_label"] for b in buckets] == ["<45", "45-55", "55-65", "65-75", ">=75"]
    assert sum(b["n"] for b in buckets) == 5
    empty_top = buckets[-1]
    assert empty_top == {
        "bucket_label": ">=75",
        "n": 0,
        "mean_predicted_probability": None,
        "observed_hit_rate": None,
    }
    assert sum(t["n"] for t in card["confidence_tiers"].values()) == 5
    assert sum(lg["n"] for lg in card["per_league"].values()) == 5

    # 4. Zero-odds boundary: offline_market_probs must NEVER appear in model-card.json
    dumped = json.dumps(card).lower()
    for forbidden in ("odds", "bookmaker", "market", "bet365", "pinnacle", "wager"):
        assert forbidden not in dumped

    # 5. Exporter writes model-card.json cleanly when provided
    store = TouchlineStore(tmp_path / "export_card.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()
    try:
        out_dir = tmp_path / "exports"
        written = export_static_site(
            store,
            out_dir,
            matchweek_seasons=("2026-27",),
            match_detail_seasons=("2026-27",),
            model_card=card,
        )
        assert written["model_card"] == 1
        written_card = json.loads((out_dir / "model-card.json").read_text(encoding="utf-8"))
        assert list(validator.iter_errors(written_card)) == []
    finally:
        store.close()


def test_historical_scorer_coverage_check_honestly_detects_missing_events(tmp_path: Path) -> None:
    """Returns False when backtest seasons lack historical match_events/appearances."""
    store = TouchlineStore(tmp_path / "cov.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()
    try:
        with store.transaction():
            store.upsert_match(
                match_id="eng-premier-league:2024-25:arsenal:vs:chelsea",
                competition_id="eng-premier-league",
                competition_type="league",
                season_id="2024-25",
                matchweek=1,
                kickoff_utc="2024-08-18T15:00:00Z",
                match_date="2024-08-18",
                status="FINISHED",
                home_club_id="arsenal",
                away_club_id="chelsea",
                home_goals=2,
                away_goals=1,
            )
        # No historical events or appearances -> MUST report False
        assert has_historical_scorer_backtest_coverage(store, ("2024-25",)) is False

        # Adding both appearances and events for >= 80% of matches flips it to True
        with store.transaction():
            store.upsert_player(
                player_id="p-1",
                canonical_name="Bukayo Saka",
                normalized_name="bukayo saka",
                current_club_id="arsenal",
                primary_position="FW",
            )
            store.upsert_appearance(
                match_id="eng-premier-league:2024-25:arsenal:vs:chelsea",
                player_id="p-1",
                club_id="arsenal",
                position="FW",
                formation_place=7,
                started=True,
                in_squad=True,
                minute_in=0,
                minute_out=90,
                minutes_played=90,
                goals=1,
                assists=0,
                shots=3,
                shots_on_target=2,
                yellow_cards=0,
                red_cards=0,
                fouls_committed=0,
                fouls_suffered=1,
                saves=0,
                goals_conceded=0,
                source="espn",
            )
            store.upsert_match_event(
                event_id="ev-1",
                match_id="eng-premier-league:2024-25:arsenal:vs:chelsea",
                club_id="arsenal",
                minute=30,
                minute_added=0,
                event_type="goal",
                player_id="p-1",
                player_name="Bukayo Saka",
                related_player_id=None,
                related_player_name=None,
                detail="Goal",
                source="espn",
            )
        assert has_historical_scorer_backtest_coverage(store, ("2024-25",)) is True
    finally:
        store.close()


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
def test_honest_narrative_validator_enforces_rules_in_all_three_locales(
    tmp_path: Path, lang: SupportedLang
) -> None:
    """Validator enforces probability citation, illustrative scenario, & anti-overconfidence."""
    # Medium confidence fixture (home_win=0.54, draw=0.25, away_win=0.21)
    store, pack = _seed_pack_with_probs(
        tmp_path,
        probs=OutcomeProbs(0.54, 0.25, 0.21),
        score_grid=_make_score_grid(sharp=True),
    )
    try:
        assert pack.baseline["confidence_tier"] == "medium"
        good = build_deterministic_fallback(pack, lang).model_dump()
        # Deterministic fallback must pass cleanly
        validate_llm_output_against_feature_pack(json.dumps(good), pack, lang)

        # 1. Missing probability '%' citation -> rejected
        no_pct_why = {
            "en": (
                "Arsenal hold a clear home edge over Chelsea on recent form, with projected "
                "scorers and minutes shown as an illustrative scenario."
            ),
            "ru": (
                "Арсенал имеет заметное преимущество дома против Челси по текущей форме; "
                "авторы голов и минуты показаны как иллюстративный сценарий."
            ),
            "kk": (
                "Арсенал өз алаңында Челси клубына қарсы басымдыққа ие, ал гол авторлары "
                "мен минуттары иллюстративті сценарий ретінде берілген."
            ),
        }[lang]
        with pytest.raises(LlmValidationError, match="probabilities"):
            validate_llm_output_against_feature_pack(
                json.dumps({**good, "why": no_pct_why}), pack, lang
            )

        # 2. Hallucinated percentage far from baseline (91% vs 54%/25%/21%/14.5%) -> rejected
        bad_pct_why = {
            "en": (
                "Arsenal hold a 91% chance against Chelsea on recent league form, with "
                "scorers and minutes listed as an illustrative scenario."
            ),
            "ru": (
                "Арсенал оценивается в 91% против Челси по текущей форме; авторы голов "
                "и минуты приведены как иллюстративный сценарий."
            ),
            "kk": (
                "Арсенал Челси клубына қарсы 91% мүмкіндікке ие; гол авторлары мен "
                "минуттары иллюстративті сценарий ретінде берілген."
            ),
        }[lang]
        with pytest.raises(LlmValidationError, match="do not match baseline"):
            validate_llm_output_against_feature_pack(
                json.dumps({**good, "why": bad_pct_why}), pack, lang
            )

        # 3. Missing localized 'illustrative scenario' phrasing -> rejected
        no_illus_why = {
            "en": (
                "Arsenal hold a 54% home win probability (25% draw, 21% away) against Chelsea "
                "with expected goals at 1.82–0.94 and 2–1 as the top projected scoreline."
            ),
            "ru": (
                "Арсенал имеет 54% вероятности победы дома против Челси (ничья 25%, гости 21%) "
                "при ожидаемых голах 1.82–0.94 и наиболее вероятном счёте 2–1."
            ),
            "kk": (
                "Арсенал өз алаңында Челси клубына қарсы 54% жеңіс ықтималдығына ие "
                "(тең ойын 25%, қонақтар 21%), күтілетін голдар 1.82–0.94 және есеп 2–1."
            ),
        }[lang]
        with pytest.raises(LlmValidationError, match="illustrative|иллюстратив"):
            validate_llm_output_against_feature_pack(
                json.dumps({**good, "why": no_illus_why}), pack, lang
            )

        # 4. Overconfident certainty language rejected for medium (and low) confidence
        overconfident_samples: dict[SupportedLang, list[str]] = {
            "en": [
                (
                    "Arsenal will win this match (54% home, 25% draw); "
                    "scorers are an illustrative scenario."
                ),
                (
                    "An Arsenal home victory is guaranteed at 54%, "
                    "with scorers as an illustrative scenario."
                ),
                (
                    "Arsenal are certain to take the points (54% home); "
                    "scorers are an illustrative scenario."
                ),
            ],
            "ru": [
                (
                    "Арсенал точно победит Челси (54% победа дома, ничья 25%), "
                    "а голы — иллюстративный сценарий."
                ),
                (
                    "Победа Арсенала гарантированно состоится (54% дома), "
                    "минуты голов — иллюстративный сценарий."
                ),
                (
                    "Арсенал несомненно сильнее при 54% вероятности дома; "
                    "авторы голов — иллюстративный сценарий."
                ),
            ],
            "kk": [
                (
                    "Арсенал Челси клубын сөзсіз жеңеді (54% өз алаңында), "
                    "голдар — иллюстративті сценарий."
                ),
                (
                    "Арсенал үшін жеңіс кепілді (54% ықтималдық), "
                    "ал минуттар — иллюстративті сценарий."
                ),
                (
                    "Арсенал күмәнсіз басым (54% өз алаңында), "
                    "гол авторлары — иллюстративті сценарий."
                ),
            ],
        }
        for bad_why in overconfident_samples[lang]:
            with pytest.raises(LlmValidationError, match="overconfident certainty"):
                validate_llm_output_against_feature_pack(
                    json.dumps({**good, "why": bad_why}), pack, lang
                )

        # 5. Benign non-certainty phrases ('rather than certain', 'точный счёт', 'нақты есеп')
        benign_why = {
            "en": (
                "The outcome remains speculative rather than certain despite Arsenal's 54% home "
                "probability (25% draw); projected scorers and minutes are an "
                "illustrative scenario."
            ),
            "ru": (
                "Арсенал оценивается в 54% дома (ничья 25%), а точный счёт 2–1 и минуты голов "
                "приведены как иллюстративный сценарий."
            ),
            "kk": (
                "Арсенал 54% жеңіс ықтималдығына ие (тең ойын 25%), ал 2–1 нақты есеп пен "
                "гол минуттары иллюстрациялық сценарий ретінде берілген."
            ),
        }[lang]
        validate_llm_output_against_feature_pack(
            json.dumps({**good, "why": benign_why}), pack, lang
        )
    finally:
        store.close()


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
def test_confidence_tier_consistency_and_fallback_across_all_tiers_and_goalless(
    tmp_path: Path, lang: SupportedLang
) -> None:
    """Tier mismatches fail validation; deterministic fallback passes for low/medium/high & 0-0."""
    # Low confidence + 0-0 scoreline
    store_low, pack_low = _seed_pack_with_probs(
        tmp_path / "low",
        probs=OutcomeProbs(0.38, 0.32, 0.30),
        predicted_score=(0, 0),
        top_scorelines=(
            ((0, 0), 0.14),
            ((1, 1), 0.13),
            ((1, 0), 0.11),
            ((0, 1), 0.10),
            ((2, 1), 0.08),
        ),
    )
    # High confidence
    store_high, pack_high = _seed_pack_with_probs(
        tmp_path / "high",
        probs=OutcomeProbs(0.72, 0.17, 0.11),
        score_grid=_make_score_grid(sharp=True),
    )
    try:
        assert pack_low.baseline["confidence_tier"] == "low"
        assert pack_high.baseline["confidence_tier"] == "high"

        fb_low = build_deterministic_fallback(pack_low, lang)
        validate_llm_output_against_feature_pack(fb_low.model_dump_json(), pack_low, lang)
        fb_high = build_deterministic_fallback(pack_high, lang)
        validate_llm_output_against_feature_pack(fb_high.model_dump_json(), pack_high, lang)

        # Claiming high confidence on a 'low' fixture -> rejected
        claim_high = {
            "en": (
                "We have high confidence in Arsenal at 38% home probability (32% draw); "
                "scorers and minutes represent an illustrative scenario."
            ),
            "ru": (
                "Модель показывает высокую уверенность в Арсенале при 38% дома (ничья 32%); "
                "минуты голов приведены как иллюстративный сценарий."
            ),
            "kk": (
                "Модель Арсеналға жоғары сенімділік береді (38% өз алаңында, 32% тең ойын); "
                "гол минуттары иллюстративті сценарий ретінде көрсетілген."
            ),
        }[lang]
        with pytest.raises(LlmValidationError, match="high confidence"):
            validate_llm_output_against_feature_pack(
                json.dumps({**fb_low.model_dump(), "why": claim_high}), pack_low, lang
            )

        # Claiming low confidence on a 'high' fixture -> rejected
        claim_low = {
            "en": (
                "This is a low confidence projection despite Arsenal's 72% home probability; "
                "scorers and minutes represent an illustrative scenario."
            ),
            "ru": (
                "Это прогноз с низкой уверенностью, несмотря на 72% у Арсенала дома; "
                "минуты голов приведены как иллюстративный сценарий."
            ),
            "kk": (
                "Арсеналдың 72% мүмкіндігіне қарамастан төмен сенімділік байқалады; "
                "гол минуттары иллюстративті сценарий ретінде берілген."
            ),
        }[lang]
        with pytest.raises(LlmValidationError, match="low confidence"):
            validate_llm_output_against_feature_pack(
                json.dumps({**fb_high.model_dump(), "why": claim_low}), pack_high, lang
            )
    finally:
        store_low.close()
        store_high.close()
