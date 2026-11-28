"""Proper scoring rules, calibration diagnostics, and offline market de-vigging.

Scoring conventions align with ``contracts/definitions.json``:
- Ranked Probability Score (RPS) lies in ``[0, 1]``.
- Multi-class Brier score lies in ``[0, 2]`` (sum of squared errors across Home/Draw/Away).
- Multinomial Log Loss is ``-ln(clip(p_actual, eps, 1.0))``.

Offline odds helpers are strictly for backtesting/calibration benchmarks and are
never exported to public JSON artifacts.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

Outcome = Literal["home_win", "draw", "away_win"]

_EPS = 1e-15


@dataclass(frozen=True)
class OutcomeProbs:
    """Three-way football match outcome probability vector."""

    home_win: float
    draw: float
    away_win: float

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.home_win, self.draw, self.away_win)

    def predicted_outcome(self) -> Outcome:
        if self.home_win >= self.draw and self.home_win >= self.away_win:
            return "home_win"
        if self.away_win >= self.draw and self.away_win > self.home_win:
            return "away_win"
        return "draw"

    def validate(self, tol: float = 1e-6) -> None:
        for name, val in (
            ("home_win", self.home_win),
            ("draw", self.draw),
            ("away_win", self.away_win),
        ):
            if not math.isfinite(val) or val < -tol or val > 1.0 + tol:
                raise ValueError(f"Invalid probability {name}={val!r}")
        total = self.home_win + self.draw + self.away_win
        if abs(total - 1.0) > tol:
            raise ValueError(f"Outcome probabilities must sum to 1.0 (got {total:.9f}: {self!r})")


def normalize_probs(home_win: float, draw: float, away_win: float) -> OutcomeProbs:
    """Clamp small numerical noise and normalize probabilities to sum cleanly to 1.0."""
    h = max(0.0, float(home_win))
    d = max(0.0, float(draw))
    a = max(0.0, float(away_win))
    total = h + d + a
    if total <= 0.0 or not math.isfinite(total):
        raise ValueError(f"Cannot normalize non-positive probabilities ({h}, {d}, {a})")
    return OutcomeProbs(home_win=h / total, draw=d / total, away_win=a / total)


def match_outcome(home_goals: int, away_goals: int) -> Outcome:
    """Classify a finished scoreline into 'home_win', 'draw', or 'away_win'."""
    if home_goals > away_goals:
        return "home_win"
    if home_goals < away_goals:
        return "away_win"
    return "draw"


def outcome_one_hot(outcome: Outcome) -> tuple[float, float, float]:
    if outcome == "home_win":
        return (1.0, 0.0, 0.0)
    if outcome == "draw":
        return (0.0, 1.0, 0.0)
    return (0.0, 0.0, 1.0)


def log_loss_single(probs: OutcomeProbs, outcome: Outcome) -> float:
    """Multinomial negative log-likelihood for one match."""
    probs.validate()
    if outcome == "home_win":
        p = probs.home_win
    elif outcome == "draw":
        p = probs.draw
    else:
        p = probs.away_win
    return -math.log(max(_EPS, min(1.0, p)))


def brier_score_single(probs: OutcomeProbs, outcome: Outcome) -> float:
    """Multi-class Brier score in [0, 2]: sum_k (p_k - y_k)^2."""
    probs.validate()
    yh, yd, ya = outcome_one_hot(outcome)
    return (probs.home_win - yh) ** 2 + (probs.draw - yd) ** 2 + (probs.away_win - ya) ** 2


def ranked_probability_score_single(probs: OutcomeProbs, outcome: Outcome) -> float:
    """Ordered 3-outcome Ranked Probability Score (RPS) in [0, 1].

    Uses canonical ordering (home_win, draw, away_win). Note that reversing the
    ordering produces the exact same value by symmetry.
    """
    probs.validate()
    yh, yd, _ = outcome_one_hot(outcome)
    cdf_p1 = probs.home_win
    cdf_p2 = probs.home_win + probs.draw
    cdf_y1 = yh
    cdf_y2 = yh + yd
    return 0.5 * ((cdf_p1 - cdf_y1) ** 2 + (cdf_p2 - cdf_y2) ** 2)


def de_vig_odds(
    home_odds: float | None,
    draw_odds: float | None,
    away_odds: float | None,
) -> OutcomeProbs | None:
    """Convert decimal 1X2 odds to overround-removed implied probabilities (offline only)."""
    if home_odds is None or draw_odds is None or away_odds is None:
        return None
    if home_odds <= 1.0 or draw_odds <= 1.0 or away_odds <= 1.0:
        return None
    inv_h = 1.0 / home_odds
    inv_d = 1.0 / draw_odds
    inv_a = 1.0 / away_odds
    return normalize_probs(inv_h, inv_d, inv_a)


@dataclass(frozen=True)
class CalibrationBin:
    """Single reliability-diagram bucket."""

    bin_index: int
    lower: float
    upper: float
    count: int
    mean_predicted: float | None
    empirical_rate: float | None


def compute_calibration_bins(
    predicted_probs: Sequence[float],
    binary_outcomes: Sequence[int],
    *,
    n_bins: int = 10,
) -> tuple[list[CalibrationBin], float]:
    """Compute equal-width calibration bins and Expected Calibration Error (ECE)."""
    if len(predicted_probs) != len(binary_outcomes):
        raise ValueError("predicted_probs and binary_outcomes must have equal length")
    n = len(predicted_probs)
    if n == 0:
        return [], 0.0

    bins_pred: list[list[float]] = [[] for _ in range(n_bins)]
    bins_obs: list[list[int]] = [[] for _ in range(n_bins)]
    for p, y in zip(predicted_probs, binary_outcomes, strict=True):
        clipped = max(0.0, min(1.0, float(p)))
        idx = min(n_bins - 1, int(clipped * n_bins))
        bins_pred[idx].append(clipped)
        bins_obs[idx].append(int(y))

    bins: list[CalibrationBin] = []
    ece = 0.0
    for i in range(n_bins):
        lo = i / n_bins
        hi = (i + 1) / n_bins
        cnt = len(bins_pred[i])
        if cnt == 0:
            bins.append(CalibrationBin(i, lo, hi, 0, None, None))
            continue
        mean_p = sum(bins_pred[i]) / cnt
        emp = sum(bins_obs[i]) / cnt
        ece += (cnt / n) * abs(mean_p - emp)
        bins.append(CalibrationBin(i, lo, hi, cnt, mean_p, emp))

    return bins, ece


@dataclass(frozen=True)
class EvaluationSummary:
    """Aggregate out-of-sample evaluation metrics for a model."""

    model_name: str
    n_matches: int
    log_loss: float
    rps: float
    brier: float
    outcome_hit_rate: float
    exact_score_hit_rate: float | None
    ece: float


def summarize_predictions(
    model_name: str,
    probs_list: Sequence[OutcomeProbs],
    actual_scores: Sequence[tuple[int, int]],
    predicted_scores: Sequence[tuple[int, int] | None] | None = None,
    *,
    n_bins: int = 10,
) -> EvaluationSummary:
    """Compute aggregate proper scoring rules, hit rates, and 3-class ECE."""
    if len(probs_list) != len(actual_scores):
        raise ValueError("probs_list and actual_scores must have equal length")
    if predicted_scores is not None and len(predicted_scores) != len(actual_scores):
        raise ValueError("predicted_scores must match actual_scores length")
    n = len(probs_list)
    if n == 0:
        raise ValueError("Cannot summarize zero predictions")

    total_ll = 0.0
    total_rps = 0.0
    total_brier = 0.0
    outcome_hits = 0
    exact_hits = 0
    exact_count = 0

    flat_preds: list[float] = []
    flat_obs: list[int] = []

    for i, (probs, (hg, ag)) in enumerate(zip(probs_list, actual_scores, strict=True)):
        outcome = match_outcome(hg, ag)
        total_ll += log_loss_single(probs, outcome)
        total_rps += ranked_probability_score_single(probs, outcome)
        total_brier += brier_score_single(probs, outcome)
        if probs.predicted_outcome() == outcome:
            outcome_hits += 1
        if predicted_scores is not None:
            ps = predicted_scores[i]
            if ps is not None:
                exact_count += 1
                if ps == (hg, ag):
                    exact_hits += 1
        yh, yd, ya = outcome_one_hot(outcome)
        flat_preds.extend((probs.home_win, probs.draw, probs.away_win))
        flat_obs.extend((int(yh), int(yd), int(ya)))

    _, ece = compute_calibration_bins(flat_preds, flat_obs, n_bins=n_bins)
    return EvaluationSummary(
        model_name=model_name,
        n_matches=n,
        log_loss=total_ll / n,
        rps=total_rps / n,
        brier=total_brier / n,
        outcome_hit_rate=outcome_hits / n,
        exact_score_hit_rate=(exact_hits / exact_count) if exact_count > 0 else None,
        ece=ece,
    )
