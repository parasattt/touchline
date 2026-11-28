"""Unit tests for proper scoring rules, calibration bins, and offline odds de-vigging."""

from __future__ import annotations

import math

import pytest
from touchline.models.metrics import (
    OutcomeProbs,
    brier_score_single,
    compute_calibration_bins,
    de_vig_odds,
    log_loss_single,
    match_outcome,
    normalize_probs,
    ranked_probability_score_single,
    summarize_predictions,
)


def test_outcome_probs_validation_and_normalization() -> None:
    p = normalize_probs(0.5, 0.25, 0.25)
    p.validate()
    assert p.home_win + p.draw + p.away_win == pytest.approx(1.0, abs=1e-12)
    assert p.predicted_outcome() == "home_win"

    with pytest.raises(ValueError, match="sum to 1.0"):
        OutcomeProbs(0.5, 0.3, 0.3).validate()
    with pytest.raises(ValueError, match="Invalid probability"):
        OutcomeProbs(-0.1, 0.6, 0.5).validate()
    with pytest.raises(ValueError, match="Invalid probability"):
        OutcomeProbs(float("nan"), 0.5, 0.5).validate()


def test_proper_scoring_rules_exact_values_and_symmetry() -> None:
    # Perfect prediction -> 0 on all proper scoring rules
    perfect_h = OutcomeProbs(1.0, 0.0, 0.0)
    assert log_loss_single(perfect_h, "home_win") == pytest.approx(0.0, abs=1e-12)
    assert brier_score_single(perfect_h, "home_win") == pytest.approx(0.0, abs=1e-12)
    assert ranked_probability_score_single(perfect_h, "home_win") == pytest.approx(0.0, abs=1e-12)

    # Worst-case opposite certainty -> RPS = 1.0, Brier = 2.0
    assert ranked_probability_score_single(perfect_h, "away_win") == pytest.approx(1.0)
    assert brier_score_single(perfect_h, "away_win") == pytest.approx(2.0)

    # Uniform prediction [1/3, 1/3, 1/3]
    unif = OutcomeProbs(1 / 3, 1 / 3, 1 / 3)
    assert log_loss_single(unif, "draw") == pytest.approx(math.log(3.0))
    assert brier_score_single(unif, "home_win") == pytest.approx(2 / 3)
    # RPS for home win on uniform: 0.5 * ((1/3 - 1)^2 + (2/3 - 1)^2) = 5/18
    assert ranked_probability_score_single(unif, "home_win") == pytest.approx(5 / 18)
    # RPS for draw on uniform: 0.5 * ((1/3 - 0)^2 + (2/3 - 1)^2) = 1/9
    assert ranked_probability_score_single(unif, "draw") == pytest.approx(1 / 9)

    # RPS ordinal symmetry: swapping home & away must give identical score
    p1 = OutcomeProbs(0.62, 0.23, 0.15)
    p1_rev = OutcomeProbs(0.15, 0.23, 0.62)
    assert ranked_probability_score_single(p1, "home_win") == pytest.approx(
        ranked_probability_score_single(p1_rev, "away_win")
    )
    assert ranked_probability_score_single(p1, "draw") == pytest.approx(
        ranked_probability_score_single(p1_rev, "draw")
    )


def test_de_vig_odds_removes_bookmaker_overround() -> None:
    # Overround = 1/2.0 + 1/3.4 + 1/3.8 = 1.05727...
    probs = de_vig_odds(2.0, 3.4, 3.8)
    assert probs is not None
    probs.validate(tol=1e-9)
    assert probs.home_win > probs.draw > probs.away_win
    assert de_vig_odds(None, 3.4, 3.8) is None
    assert de_vig_odds(0.95, 3.4, 3.8) is None


def test_calibration_bins_and_summary_metrics() -> None:
    bins, ece = compute_calibration_bins([0.15, 0.15, 0.85, 0.85], [0, 0, 1, 1], n_bins=10)
    assert len(bins) == 10
    # Predicted 0.15 vs empirical 0.0 -> |0.15|; predicted 0.85 vs empirical 1.0 -> |0.15|
    assert ece == pytest.approx(0.15)

    probs = [OutcomeProbs(0.7, 0.2, 0.1), OutcomeProbs(0.2, 0.3, 0.5)]
    actuals = [(2, 0), (1, 2)]
    pred_scores = [(2, 0), (0, 1)]
    summary = summarize_predictions("test_model", probs, actuals, pred_scores)
    assert summary.n_matches == 2
    assert summary.outcome_hit_rate == pytest.approx(1.0)
    assert summary.exact_score_hit_rate == pytest.approx(0.5)
    assert match_outcome(2, 0) == "home_win"
    assert match_outcome(1, 1) == "draw"
    assert match_outcome(0, 2) == "away_win"
