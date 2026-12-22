"""Unit tests for Dixon-Coles baseline, Elo prior, single-provider xG guard, and non-leakage."""

from __future__ import annotations

from datetime import date, timedelta

import penaltyblog.models as pbm
import pytest
from touchline.models.dixon_coles import (
    EloOutcomeModel,
    TouchlineDixonColesConfig,
    TouchlineDixonColesModel,
    TrainingMatch,
    XgRateModel,
    _grid_to_prediction,
    select_outcome_aligned_scoreline,
    validate_single_xg_source,
)
from touchline.models.metrics import OutcomeProbs, match_outcome


def _make_synthetic_league(
    *, include_xg: bool = False, xg_source: str | None = "football_data_co_uk"
) -> list[TrainingMatch]:
    """Build a deterministic 6-club double-round-robin synthetic league over 2 seasons."""
    clubs = [
        ("alpha", 1720.0, 2.4, 0.6),
        ("beta", 1640.0, 1.9, 0.9),
        ("gamma", 1560.0, 1.5, 1.2),
        ("delta", 1500.0, 1.2, 1.4),
        ("epsilon", 1440.0, 0.9, 1.7),
        ("zeta", 1360.0, 0.6, 2.2),
    ]
    matches: list[TrainingMatch] = []
    start = date(2024, 8, 17)
    idx = 0
    for season_idx, season_id in enumerate(("2024-25", "2025-26")):
        base_day = start + timedelta(days=365 * season_idx)
        for rep in range(2):
            for i, (h_id, h_elo, h_atk, h_def) in enumerate(clubs):
                for j, (a_id, a_elo, a_atk, a_def) in enumerate(clubs):
                    if i == j:
                        continue
                    idx += 1
                    m_date = (base_day + timedelta(days=(idx % 28) * 7)).isoformat()
                    exp_h = max(0.2, 0.6 * h_atk + 0.4 * a_def + 0.25)
                    exp_a = max(0.2, 0.6 * a_atk + 0.4 * h_def - 0.15)
                    hg = int(round(exp_h + (0.3 if (idx + rep) % 3 == 0 else -0.2)))
                    ag = int(round(exp_a + (0.2 if (idx + rep) % 4 == 0 else -0.2)))
                    hg = max(0, hg)
                    ag = max(0, ag)
                    matches.append(
                        TrainingMatch(
                            match_id=f"syn-{idx}",
                            competition_id="eng-premier-league",
                            season_id=season_id,
                            match_date=m_date,
                            home_club_id=h_id,
                            away_club_id=a_id,
                            home_goals=hg,
                            away_goals=ag,
                            home_xg=round(exp_h, 2) if include_xg else None,
                            away_xg=round(exp_a, 2) if include_xg else None,
                            xg_source=xg_source if include_xg else None,
                            home_elo=h_elo,
                            away_elo=a_elo,
                        )
                    )
    matches.sort(key=lambda m: (m.match_date, m.match_id))
    return matches


def test_single_xg_source_guard_blocks_mixed_providers() -> None:
    m1 = TrainingMatch(
        "m1", "PL", "2026-27", "2026-08-20", "a", "b", 2, 1, 1.8, 0.9, "football_data_co_uk"
    )
    m2 = TrainingMatch("m2", "PL", "2026-27", "2026-08-21", "c", "d", 1, 1, 1.1, 1.0, "fotmob")
    m3 = TrainingMatch("m3", "PL", "2026-27", "2026-08-22", "e", "f", 0, 0, None, None, None)
    m_missing_tag = TrainingMatch(
        "m4", "PL", "2026-27", "2026-08-23", "a", "c", 1, 0, 1.3, 0.4, None
    )

    assert validate_single_xg_source([m1, m3]) == "football_data_co_uk"
    assert validate_single_xg_source([m3]) is None

    with pytest.raises(ValueError, match="Mixed xG providers forbidden"):
        validate_single_xg_source([m1, m2])

    with pytest.raises(ValueError, match="without an explicit xg_source"):
        validate_single_xg_source([m_missing_tag])


def test_temporal_leakage_guard_rejects_future_matches() -> None:
    matches = _make_synthetic_league(include_xg=True)
    cutoff = matches[len(matches) // 2].match_date

    with pytest.raises(ValueError, match="Temporal leakage detected"):
        TouchlineDixonColesModel.fit(matches, as_of_date=cutoff)
    with pytest.raises(ValueError, match="Temporal leakage detected"):
        EloOutcomeModel.fit(matches, as_of_date=cutoff)
    with pytest.raises(ValueError, match="Temporal leakage detected"):
        XgRateModel.fit(matches, as_of_date=cutoff)


def test_hybrid_dixon_coles_invariants_and_promoted_club_fallback() -> None:
    matches = _make_synthetic_league(include_xg=False)
    as_of = "2026-08-01"
    cfg = TouchlineDixonColesConfig(
        xi=0.0018,
        lookback_days=1095,
        max_dc_weight=0.55,
        dc_shrink_matches=10.0,
        max_xg_weight=0.0,
    )
    model = TouchlineDixonColesModel.fit(matches, as_of_date=as_of, config=cfg)

    # 1. Strong home favorite vs weak visitor
    pred = model.predict("alpha", "zeta", home_elo=1720.0, away_elo=1360.0)
    pred.probabilities.validate(tol=1e-6)
    assert pred.probabilities.home_win > 0.65
    assert pred.home_xg > pred.away_xg
    assert pred.dc_weight_used > 0.0
    assert pred.xg_source_used is None
    assert pred.xg_weight_used == 0.0

    # Score grid invariants
    grid_mass = sum(sum(row) for row in pred.score_grid)
    assert grid_mass == pytest.approx(1.0, abs=1e-9)
    assert all(val >= 0.0 for row in pred.score_grid for val in row)
    # Top scorelines strictly descending & consistent with predicted_score
    assert len(pred.top_scorelines) == 5
    assert pred.predicted_score == pred.top_scorelines[0][0]
    probs_top = [p for _, p in pred.top_scorelines]
    assert probs_top == sorted(probs_top, reverse=True)

    # 2. Newly promoted unseen club gracefully uses Tier-2 Elo prior without crashing
    promo_pred = model.predict("alpha", "promoted-fc", home_elo=1720.0, away_elo=1380.0)
    promo_pred.probabilities.validate(tol=1e-6)
    assert promo_pred.dc_weight_used == pytest.approx(0.0)
    assert promo_pred.probabilities.home_win > 0.60


def test_single_provider_xg_rate_model_blends_continuous_xg() -> None:
    matches = _make_synthetic_league(include_xg=True, xg_source="football_data_co_uk")
    as_of = "2026-08-01"
    cfg = TouchlineDixonColesConfig(
        max_dc_weight=0.50,
        max_xg_weight=0.35,
        xg_shrink_matches=8.0,
    )
    model = TouchlineDixonColesModel.fit(matches, as_of_date=as_of, config=cfg)
    pred = model.predict("alpha", "zeta", home_elo=1720.0, away_elo=1360.0)
    pred.probabilities.validate(tol=1e-6)
    assert pred.xg_source_used == "football_data_co_uk"
    assert pred.xg_weight_used > 0.0
    assert pred.home_xg > pred.away_xg


def test_bivariate_poisson_comparison_variant_obeys_invariants() -> None:
    matches = _make_synthetic_league(include_xg=False)
    as_of = "2026-08-01"
    cfg = TouchlineDixonColesConfig(
        max_dc_weight=1.0,
        dc_shrink_matches=0.0,
        max_xg_weight=0.0,
        use_bivariate_poisson=True,
        model_name="bivariate_poisson",
    )
    model = TouchlineDixonColesModel.fit(matches, as_of_date=as_of, config=cfg)
    pred = model.predict("alpha", "zeta")
    pred.probabilities.validate(tol=1e-6)
    assert pred.probabilities.home_win > pred.probabilities.away_win
    assert pred.model_name == "bivariate_poisson"


def test_outcome_aligned_scoreline_eliminates_clear_favorite_draw_contradictions() -> None:
    """When a clear favorite has 1-1 as raw Poisson mode, predicted_score aligns with favorite."""
    # mu_h=1.11, mu_a=1.56 mimics Everton vs Liverpool (away_win ~47%, draw ~27%, mode=1-1)
    grid = pbm.create_dixon_coles_grid(1.11, 1.56, rho=-0.06, max_goals=11)
    pred = _grid_to_prediction(
        grid,
        home_club_id="everton",
        away_club_id="liverpool",
        rho=-0.06,
        model_name="touchline_hybrid_dc",
        xg_source_used="football_data_co_uk",
        dc_weight_used=0.65,
        xg_weight_used=0.35,
    )
    assert pred.probabilities.away_win > pred.probabilities.home_win + 0.15
    # top_scorelines stays strictly sorted descending by raw cell probability (1-1 first)
    assert pred.top_scorelines[0][0] == (1, 1)
    probs_top = [p for _, p in pred.top_scorelines]
    assert probs_top == sorted(probs_top, reverse=True)
    # Headline predicted_score aligns with favored away_win AND remains inside top_scorelines[:5]
    assert match_outcome(*pred.predicted_score) == "away_win"
    assert pred.predicted_score in [sc for sc, _ in pred.top_scorelines]


def test_outcome_aligned_scoreline_keeps_draw_on_genuine_tossup() -> None:
    """Dead-even fixtures (|H - A| <= 0.04, draw >= 0.25) preserve the draw scoreline mode."""
    top_sl = (
        ((1, 1), 0.132),
        ((1, 0), 0.105),
        ((0, 1), 0.101),
        ((0, 0), 0.095),
        ((2, 1), 0.084),
    )
    # Coin-flip: 37% home, 27% draw, 36% away -> keep 1-1
    tossup = select_outcome_aligned_scoreline(OutcomeProbs(0.37, 0.27, 0.36), top_sl)
    assert tossup == (1, 1)

    # Clear edge: 44% home, 26% draw, 30% away -> align to highest-prob home win (1-0)
    home_edge = select_outcome_aligned_scoreline(OutcomeProbs(0.44, 0.26, 0.30), top_sl)
    assert home_edge == (1, 0)

    # Clear edge: 29% home, 26% draw, 45% away -> align to highest-prob away win (0-1)
    away_edge = select_outcome_aligned_scoreline(OutcomeProbs(0.29, 0.26, 0.45), top_sl)
    assert away_edge == (0, 1)
