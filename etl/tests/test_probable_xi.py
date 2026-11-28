"""Unit tests for Probable XI builder, formation slots, absence exclusion, and contract shape."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from touchline.models.form_rating import AppearanceRecord, compute_form_ratings
from touchline.models.probable_xi import (
    AbsenceRecord,
    ClubMatchHistory,
    build_confirmed_lineup,
    build_probable_xi,
    formation_slots,
    is_valid_formation,
)


def _build_club_dataset() -> tuple[list[ClubMatchHistory], list[AppearanceRecord]]:
    """Build 5 completed 4-2-3-1 matches for a 15-player squad."""
    squad = [
        ("gk-1", "First GK", "GK", 1, True),
        ("gk-2", "Backup GK", "GK", 1, False),
        ("df-lb", "Left Back", "DF", 3, True),
        ("df-lcb", "Left CB", "DF", 6, True),
        ("df-rcb", "Right CB", "DF", 5, True),
        ("df-rb", "Right Back", "DF", 2, True),
        ("df-sub", "Backup DF", "DF", 6, False),
        ("mf-ldm", "Left DM", "MF", 8, True),
        ("mf-rdm", "Right DM", "MF", 4, True),
        ("mf-lw", "Left Wing", "MF", 11, True),
        ("mf-cam", "Playmaker", "MF", 10, True),
        ("mf-rw", "Right Wing", "MF", 7, True),
        ("mf-sub", "Backup MF", "MF", 10, False),
        ("fw-st", "Main Striker", "FW", 9, True),
        ("fw-sub", "Backup Striker", "FW", 9, False),
    ]
    history: list[ClubMatchHistory] = []
    apps: list[AppearanceRecord] = []
    for i in range(5):
        dt = (date(2026, 9, 1) + timedelta(days=7 * i)).isoformat()
        mid = f"m-{i}"
        history.append(ClubMatchHistory(match_id=mid, match_date=dt, formation="4-2-3-1"))
        for pid, name, pos, fp, is_starter in squad:
            apps.append(
                AppearanceRecord(
                    match_id=mid,
                    match_date=dt,
                    player_id=pid,
                    player_name=name,
                    club_id="arsenal",
                    position=pos,
                    primary_position=pos,
                    formation_place=fp if is_starter else None,
                    started=is_starter,
                    minutes_played=90 if is_starter else 20,
                    goals=1 if (pid == "fw-st" and i % 2 == 0) else 0,
                    assists=1 if (pid == "mf-cam" and i % 2 == 0) else 0,
                    shots=3 if pos == "FW" else (1 if pos == "MF" else 0),
                    shots_on_target=2 if pos == "FW" else 0,
                    yellow_cards=0,
                    red_cards=0,
                    fouls_committed=1,
                    fouls_suffered=1,
                    saves=3 if (pos == "GK" and is_starter) else 0,
                    goals_conceded=1 if (pos == "GK" and is_starter) else 0,
                    team_goals_for=2,
                    team_goals_against=1,
                )
            )
    return history, apps


def test_formation_validation_and_slot_uniqueness() -> None:
    assert is_valid_formation("4-2-3-1")
    assert is_valid_formation("3-4-2-1")
    assert is_valid_formation("4-1-2-1-2")
    assert not is_valid_formation("4-4-3")  # sums to 11 outfield!
    assert not is_valid_formation("")
    assert not is_valid_formation(None)

    for form in ("4-2-3-1", "4-3-3", "3-4-2-1", "4-4-2", "3-5-2", "4-1-2-1-2"):
        slots = formation_slots(form)
        assert len(slots) == 11
        coords = {(s.line, s.slot) for s in slots}
        assert len(coords) == 11
        assert slots[0].line == 0 and slots[0].slot == 1 and slots[0].expected_position == "GK"
        assert all(0 <= s.line <= 5 and 1 <= s.slot <= 10 for s in slots)


def test_probable_xi_respects_formation_absences_and_contract_invariants() -> None:
    history, apps = _build_club_dataset()
    ratings = compute_form_ratings(apps, as_of_date="2026-11-01")

    # Suspend Main Striker (estimated) & flag Playmaker with card_risk (must still start)
    absences = [
        AbsenceRecord("arsenal", "fw-st", "suspension", "estimated"),
        AbsenceRecord("arsenal", "mf-cam", "card_risk", "estimated"),
    ]
    lineup = build_probable_xi(
        club_id="arsenal",
        match_history=history,
        club_appearances=apps,
        absences=absences,
        form_ratings=ratings,
        as_of_date="2026-11-01",
    )
    assert lineup is not None
    assert lineup.formation == "4-2-3-1"
    assert lineup.lineup_status == "probable"
    assert len(lineup.players) == 11

    ids = [p.player_id for p in lineup.players]
    assert len(set(ids)) == 11
    coords = {(p.line, p.slot) for p in lineup.players}
    assert len(coords) == 11

    # Suspended main striker MUST be excluded and replaced by backup striker
    assert "fw-st" not in ids
    assert "fw-st" in lineup.excluded_player_ids
    assert "fw-sub" in ids
    # Caution-risk playmaker MUST still start!
    assert "mf-cam" in ids

    # GK placed at (0, 1); all start probabilities bounded in (0, 1)
    gk = lineup.players[0]
    assert gk.player_id == "gk-1" and gk.line == 0 and gk.slot == 1 and gk.position == "GK"
    for p in lineup.players:
        assert 0.0 < p.start_probability <= 1.0
        assert p.form_rating is not None and 0.0 <= p.form_rating <= 10.0

    # Verify contract dict keys match contracts/match.schema.json
    cdict = lineup.to_contract_dict()
    assert cdict["formation"] == "4-2-3-1"
    assert len(cdict["players"]) == 11
    assert set(cdict["players"][0].keys()) == {
        "player",
        "position",
        "line",
        "slot",
        "start_probability",
        "form_rating",
    }


def test_confirmed_lineup_overrides_with_probability_one() -> None:
    _, apps = _build_club_dataset()
    ratings = compute_form_ratings(apps, as_of_date="2026-11-01")
    match0_starters = [a for a in apps if a.match_id == "m-0" and a.started]

    confirmed = build_confirmed_lineup(
        club_id="arsenal",
        formation="4-2-3-1",
        confirmed_starters=match0_starters,
        form_ratings=ratings,
    )
    assert confirmed is not None
    assert confirmed.lineup_status == "confirmed"
    assert len(confirmed.players) == 11
    assert all(p.start_probability == pytest.approx(1.0) for p in confirmed.players)
    assert len({(p.line, p.slot) for p in confirmed.players}) == 11


def test_probable_xi_returns_none_instead_of_inventing_players() -> None:
    history, apps = _build_club_dataset()
    only_five = [a for a in apps if a.player_id in {"gk-1", "df-lb", "df-lcb", "mf-ldm", "fw-st"}]
    lineup = build_probable_xi(
        club_id="arsenal",
        match_history=history,
        club_appearances=only_five,
        absences=[],
        form_ratings={},
        as_of_date="2026-11-01",
    )
    assert lineup is None
