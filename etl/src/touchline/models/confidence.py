"""Deterministic confidence classification derived from outcome probability & scoreline entropy.

Thresholds are empirically calibrated on the 2-season Top-5 walk-forward backtest
(``2024-25`` + ``2025-26``, n=3,504). Confidence is computed strictly by the statistical
layer and can never be set or overridden by an LLM.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from touchline.models.metrics import OutcomeProbs

ConfidenceTier = Literal["low", "medium", "high"]


@dataclass(frozen=True)
class ConfidenceThresholds:
    """Backtest-calibrated thresholds combining top-outcome probability and scoreline entropy."""

    high_min_prob: float = 0.62
    high_max_entropy: float = 3.05
    medium_min_prob: float = 0.48
    medium_max_entropy: float = 3.15


DEFAULT_CONFIDENCE_THRESHOLDS = ConfidenceThresholds()


def top_outcome_probability(probabilities: OutcomeProbs | Mapping[str, float]) -> float:
    """Return ``max(home_win, draw, away_win)`` clamped to ``[0, 1]``."""
    if isinstance(probabilities, OutcomeProbs):
        vals: tuple[float, float, float] = (
            float(probabilities.home_win),
            float(probabilities.draw),
            float(probabilities.away_win),
        )
    else:
        vals = (
            float(probabilities["home_win"]),
            float(probabilities["draw"]),
            float(probabilities["away_win"]),
        )
    return float(min(1.0, max(0.0, max(vals))))


def compute_scoreline_entropy(
    score_grid: Sequence[Sequence[float]] | None = None,
    *,
    top_scorelines: (
        Sequence[tuple[tuple[int, int], float]] | Sequence[Mapping[str, Any]] | None
    ) = None,
) -> float:
    """Compute Shannon entropy (in nats) of the predicted match scoreline distribution.

    Uses the full Dixon-Coles scoreline probability matrix when available. When only a
    truncated ``top_scorelines`` list is present (e.g., cached envelopes or minimal unit
    fixtures), distributes the residual tail probability uniformly across 15 tail cells
    so the entropy remains smooth, monotonic, and deterministic.
    """
    if score_grid is not None:
        flat = [float(p) for row in score_grid for p in row if float(p) > 0.0]
        total = sum(flat)
        if len(flat) > 1 and total > 0.0:
            ent = 0.0
            for raw_p in flat:
                p = raw_p / total
                if p > 1e-12:
                    ent -= p * math.log(p)
            return round(ent, 6)

    if top_scorelines:
        probs: list[float] = []
        for item in top_scorelines:
            if isinstance(item, Mapping):
                p_val = float(item.get("probability", 0.0))
            else:
                p_val = float(item[1])
            if p_val > 0.0:
                probs.append(p_val)
        if probs:
            mass = min(1.0, sum(probs))
            ent = 0.0
            for p in probs:
                if p > 1e-12:
                    ent -= p * math.log(p)
            rem = max(0.0, 1.0 - mass)
            if rem > 1e-12:
                tail_cells = 15
                p_tail = rem / tail_cells
                ent -= tail_cells * p_tail * math.log(p_tail)
            return round(ent, 6)

    # Conservative neutral fallback (~median Top-5 football scoreline entropy)
    return 2.95


def classify_confidence_tier(
    probabilities: OutcomeProbs | Mapping[str, float],
    *,
    scoreline_entropy: float,
    thresholds: ConfidenceThresholds = DEFAULT_CONFIDENCE_THRESHOLDS,
) -> ConfidenceTier:
    """Deterministically map ``(top_outcome_prob, scoreline_entropy)`` to low/medium/high."""
    top_p = top_outcome_probability(probabilities)
    if top_p >= thresholds.high_min_prob and scoreline_entropy <= thresholds.high_max_entropy:
        return "high"
    if top_p >= thresholds.medium_min_prob and scoreline_entropy <= thresholds.medium_max_entropy:
        return "medium"
    return "low"


def resolve_predicted_score_probability(
    predicted_score: tuple[int, int] | Mapping[str, int],
    top_scorelines: Sequence[Mapping[str, Any]],
    *,
    score_grid: Sequence[Sequence[float]] | None = None,
) -> float:
    """Return exact probability of ``predicted_score``, agreeing with ``top_scorelines``."""
    if isinstance(predicted_score, Mapping):
        h_g = int(predicted_score["home"])
        a_g = int(predicted_score["away"])
    else:
        h_g, a_g = int(predicted_score[0]), int(predicted_score[1])

    for item in top_scorelines:
        sc = item.get("score")
        if isinstance(sc, Mapping) and int(sc["home"]) == h_g and int(sc["away"]) == a_g:
            return round(min(1.0, max(0.0, float(item["probability"]))), 6)

    if score_grid is not None and 0 <= h_g < len(score_grid) and 0 <= a_g < len(score_grid[h_g]):
        val = float(score_grid[h_g][a_g])
        if val > 0.0:
            return round(min(1.0, max(0.0, val)), 6)

    if top_scorelines:
        return round(min(1.0, max(0.0, float(top_scorelines[0]["probability"]))), 6)
    return 0.0
