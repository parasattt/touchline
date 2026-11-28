"""Unit tests for position-peer z-score Form Rating (0-10)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from touchline.adapters.espn import _normalize_position
from touchline.models.form_rating import (
    POSITION_WEIGHTS,
    AppearanceRecord,
    FormRatingConfig,
    compute_form_ratings,
    resolve_player_position,
)


def _app(
    *,
    day_offset: int,
    pid: str,
    name: str,
    pos: str,
    club_id: str = "arsenal",
    started: bool = True,
    fp: int | None = None,
    minutes: int = 90,
    goals: int = 0,
    assists: int = 0,
    shots: int = 0,
    sot: int = 0,
    yc: int = 0,
    rc: int = 0,
    fs: int = 1,
    saves: int = 0,
    gc: int = 0,
    team_gf: int = 2,
    team_ga: int = 1,
) -> AppearanceRecord:
    dt = (date(2026, 8, 15) + timedelta(days=7 * day_offset)).isoformat()
    return AppearanceRecord(
        match_id=f"m-{day_offset}",
        match_date=dt,
        player_id=pid,
        player_name=name,
        club_id=club_id,
        position=pos,
        primary_position=pos,
        formation_place=fp,
        started=started,
        minutes_played=minutes,
        goals=goals,
        assists=assists,
        shots=shots,
        shots_on_target=sot,
        yellow_cards=yc,
        red_cards=rc,
        fouls_committed=1,
        fouls_suffered=fs,
        saves=saves,
        goals_conceded=gc,
        team_goals_for=team_gf,
        team_goals_against=team_ga,
    )


def test_position_weights_sum_to_one_and_sub_normalization_fixed() -> None:
    for pos, weights in POSITION_WEIGHTS.items():
        total_abs = sum(abs(w) for w in weights.values())
        assert total_abs == pytest.approx(1.0, abs=1e-9), f"{pos} weights sum to {total_abs}"
    assert _normalize_position("SUB") is None
    assert _normalize_position("G") == "GK"
    assert _normalize_position("CB") == "DF"
    assert _normalize_position("CM") == "MF"
    assert _normalize_position("ST") == "FW"


def test_form_rating_orders_peers_correctly_and_stays_in_0_to_10() -> None:
    records: list[AppearanceRecord] = []
    # Build 6 forwards with distinct scoring/shot profiles over 6 matches
    profiles = [
        ("fw-elite", "Elite Striker", 2, 1, 5, 3, 2, 3, 0),
        ("fw-strong", "Strong Striker", 1, 1, 4, 2, 2, 2, 1),
        ("fw-avg-1", "Average Striker 1", 0, 1, 2, 1, 1, 1, 1),
        ("fw-avg-2", "Average Striker 2", 1, 0, 2, 1, 1, 1, 1),
        ("fw-cold", "Cold Striker", 0, 0, 1, 0, 0, 0, 2),
        ("fw-slump", "Slump Striker", 0, 0, 0, 0, 0, 0, 3),
    ]
    for i in range(6):
        for pid, name, g, a, sh, sot, fs, tgf, tga in profiles:
            records.append(
                _app(
                    day_offset=i,
                    pid=pid,
                    name=name,
                    pos="FW",
                    fp=9,
                    goals=g if (i % 2 == 0 or pid == "fw-elite") else max(0, g - 1),
                    assists=a if i % 2 == 0 else 0,
                    shots=sh,
                    sot=sot,
                    fs=fs,
                    team_gf=tgf,
                    team_ga=tga,
                )
            )

    # Also add an unused bench player (0 minutes) -> form_rating MUST be None (never invented)
    records.append(
        _app(day_offset=0, pid="fw-unused", name="Unused Sub", pos="FW", started=False, minutes=0)
    )

    ratings = compute_form_ratings(records, as_of_date="2026-12-01")
    for r in ratings.values():
        if r.form_rating is not None:
            assert 0.0 <= r.form_rating <= 10.0

    assert ratings["fw-unused"].form_rating is None
    elite = ratings["fw-elite"].form_rating
    strong = ratings["fw-strong"].form_rating
    slump = ratings["fw-slump"].form_rating
    assert elite is not None and strong is not None and slump is not None
    assert elite > strong > slump
    assert elite > 7.2
    assert slump < 6.0


def test_recency_weighting_and_minutes_shrinkage() -> None:
    records: list[AppearanceRecord] = []
    # Two forwards with equal total goals (3 in 6 matches), one scoring recently and one early
    for i in range(6):
        recent_hot_g = 1 if i >= 3 else 0
        early_hot_g = 1 if i < 3 else 0
        records.append(
            _app(
                day_offset=i,
                pid="fw-rising",
                name="Rising",
                pos="FW",
                fp=9,
                goals=recent_hot_g,
                shots=3,
                sot=2,
            )
        )
        records.append(
            _app(
                day_offset=i,
                pid="fw-fading",
                name="Fading",
                pos="FW",
                fp=9,
                goals=early_hot_g,
                shots=3,
                sot=2,
            )
        )
        records.append(
            _app(day_offset=i, pid="fw-mid", name="Mid", pos="FW", fp=9, goals=0, shots=2, sot=1)
        )

    # One cameo player: 1 goal in 15 minutes (massive per-90 rate = 6.0, but tiny exposure!)
    records.append(
        _app(
            day_offset=5,
            pid="fw-cameo",
            name="Cameo",
            pos="FW",
            started=False,
            minutes=15,
            goals=1,
            shots=1,
            sot=1,
        )
    )

    ratings = compute_form_ratings(records, as_of_date="2026-12-01")
    r_rising = ratings["fw-rising"].form_rating
    r_fading = ratings["fw-fading"].form_rating
    r_cameo = ratings["fw-cameo"].form_rating
    assert r_rising is not None and r_fading is not None and r_cameo is not None

    # Recency weighting favors the player heating up right now
    assert r_rising > r_fading
    # Minutes shrinkage keeps a 15-minute cameo close to center (6.50) despite 6.0 goals/90
    assert ratings["fw-cameo"].shrinkage_factor < 0.10
    assert abs(r_cameo - FormRatingConfig().center_rating) < 0.50


def test_temporal_leakage_exclusion_and_started_position_priority() -> None:
    # Player starts as MF, but had an earlier bench appearance wrongly tagged 'DF'
    recs = [
        _app(day_offset=0, pid="p1", name="Midfielder", pos="DF", started=False, minutes=10),
        _app(
            day_offset=1,
            pid="p1",
            name="Midfielder",
            pos="MF",
            started=True,
            fp=8,
            minutes=90,
            goals=0,
        ),
        _app(
            day_offset=2,
            pid="p1",
            name="Midfielder",
            pos="MF",
            started=True,
            fp=8,
            minutes=90,
            goals=0,
        ),
        # Future match ON as_of_date should be excluded
        _app(
            day_offset=3,
            pid="p1",
            name="Midfielder",
            pos="MF",
            started=True,
            fp=8,
            minutes=90,
            goals=5,
        ),
    ]
    assert resolve_player_position(recs[:3]) == "MF"
    cutoff = recs[3].match_date
    ratings = compute_form_ratings(recs, as_of_date=cutoff)
    assert ratings["p1"].appearances_used == 3
    assert ratings["p1"].raw_minutes == 190
