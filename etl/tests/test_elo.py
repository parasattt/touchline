"""Chronological Elo engine tests: leak-free pre-match snapshots and Tier-2 promotion carryover."""

from __future__ import annotations

import pytest
from touchline.elo import EloConfig, EloMatchInput, compute_chronological_elo


def test_elo_is_strictly_leak_free_and_zero_sum() -> None:
    cfg = EloConfig(k_factor=20.0, home_advantage=65.0, tier1_init=1550.0, season_reversion=0.20)
    matches = [
        EloMatchInput(
            "m1", "eng-premier-league", 1, "2025-26", "2025-08-16", "arsenal", "chelsea", 3, 0
        ),
        EloMatchInput(
            "m2", "eng-premier-league", 1, "2025-26", "2025-08-23", "chelsea", "arsenal", 1, 1
        ),
    ]
    latest, daily = compute_chronological_elo(matches, config=cfg, as_of_date="2025-09-01")
    snap = {(cid, dt): elo for cid, dt, elo, *_ in daily}

    # Before m1 on 2025-08-16 both clubs must have exact initial rating (zero look-ahead!)
    assert snap[("arsenal", "2025-08-16")] == pytest.approx(1550.0)
    assert snap[("chelsea", "2025-08-16")] == pytest.approx(1550.0)

    # After 3-0 Arsenal home win, Arsenal rises & Chelsea falls by equal amount before m2
    assert snap[("arsenal", "2025-08-23")] > 1550.0
    assert snap[("chelsea", "2025-08-23")] < 1550.0
    assert snap[("arsenal", "2025-08-23")] + snap[("chelsea", "2025-08-23")] == pytest.approx(
        3100.0, abs=0.05
    )

    # Sum of latest post-match ratings remains conserved within same season
    assert latest["arsenal"] + latest["chelsea"] == pytest.approx(3100.0, abs=0.05)


def test_tier2_promoted_club_carries_earned_rating_into_tier1() -> None:
    cfg = EloConfig(
        k_factor=20.0,
        home_advantage=65.0,
        tier1_init=1550.0,
        tier2_init=1350.0,
        season_reversion=0.20,
    )
    # Coventry dominates EFL Championship (tier=2) in 2025-26, then enters PL (tier=1) in 2026-27
    matches = [
        EloMatchInput(
            f"c{i}",
            "eng-championship",
            2,
            "2025-26",
            f"2025-09-{10 + i:02d}",
            "coventry-city",
            "t2-eng-millwall",
            2,
            0,
        )
        for i in range(6)
    ] + [
        EloMatchInput(
            "p1", "eng-premier-league", 1, "2026-27", "2026-08-21", "arsenal", "coventry-city", 3, 0
        )
    ]
    _, daily = compute_chronological_elo(matches, config=cfg)
    snap = {(cid, dt): elo for cid, dt, elo, *_ in daily}

    cov_t2_start = snap[("coventry-city", "2025-09-10")]
    cov_t1_debut = snap[("coventry-city", "2026-08-21")]
    # Started at tier2_init (1350), earned Elo in Championship, carried into PL (< 1550 init).
    assert cov_t2_start == pytest.approx(1350.0)
    assert 1380.0 < cov_t1_debut < 1545.0
