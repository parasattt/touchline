"""Tests for inferred availability & suspension flags (always tagged 'estimated')."""

from __future__ import annotations

from pathlib import Path

from touchline.availability import infer_club_availability
from touchline.db.store import TouchlineStore
from touchline.reconciliation.matcher import EntityReconciler


def _seed_match_and_squad(
    store: TouchlineStore,
    *,
    match_idx: int,
    present_pids: list[str],
    starter_pids: list[str],
    yellow_pids: set[str] | None = None,
    red_pids: set[str] | None = None,
) -> None:
    mid = f"eng-premier-league:2026-27:arsenal:vs:club-{match_idx}"
    opp = f"t2-eng-opp-{match_idx}"
    store.upsert_club(
        club_id=opp,
        canonical_name=f"Opp {match_idx}",
        short_name=f"Opp{match_idx}",
        tla="OPP",
        country_code="ENG",
    )
    store.upsert_match(
        match_id=mid,
        competition_id="eng-premier-league",
        competition_type="league",
        season_id="2026-27",
        matchweek=match_idx,
        kickoff_utc=f"2026-09-{10 + match_idx:02d}T15:00:00Z",
        match_date=f"2026-09-{10 + match_idx:02d}",
        status="FINISHED",
        home_club_id="arsenal",
        away_club_id=opp,
        home_goals=2,
        away_goals=0,
    )
    yellows = yellow_pids or set()
    reds = red_pids or set()
    for pid in present_pids:
        store.upsert_player(
            player_id=pid,
            canonical_name=f"Player {pid}",
            normalized_name=pid,
            current_club_id="arsenal",
        )
        is_start = pid in starter_pids
        store.upsert_appearance(
            match_id=mid,
            player_id=pid,
            club_id="arsenal",
            position="MF",
            formation_place=None,
            started=is_start,
            in_squad=True,
            minute_in=0 if is_start else None,
            minute_out=90 if is_start else None,
            minutes_played=90 if is_start else 0,
            goals=0,
            assists=0,
            shots=0,
            shots_on_target=0,
            yellow_cards=1 if pid in yellows else 0,
            red_cards=1 if pid in reds else 0,
            fouls_committed=0,
            fouls_suffered=0,
            saves=0,
            goals_conceded=0,
            source="espn",
        )


def test_inferred_red_yellow_and_regular_starter_absence(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "avail.sqlite")
    store.init_schema()
    EntityReconciler(store).seed_canonical_clubs()

    base_starters = [f"p{i}" for i in range(1, 12)]  # p1..p11
    bench_player = "p12"

    # Matches 1..5: p1..p11 start every match; p2 gets 4 yellows in matches 1..4 + 5th in match 7
    for idx in range(1, 6):
        _seed_match_and_squad(
            store,
            match_idx=idx,
            present_pids=base_starters + [bench_player],
            starter_pids=base_starters,
            yellow_pids={"p2"} if idx <= 4 else set(),
        )

    # Matches 6 & 7: p1 absent from squad; p12 on bench; p3 red & p2 5th yellow in match 7.
    for idx in (6, 7):
        squad = [p for p in base_starters if p != "p1"] + [bench_player, "p13"]
        starters = [p for p in base_starters if p != "p1"] + ["p13"]
        _seed_match_and_squad(
            store,
            match_idx=idx,
            present_pids=squad,
            starter_pids=starters,
            yellow_pids={"p2"} if idx == 7 else set(),
            red_pids={"p3"} if idx == 7 else set(),
        )

    findings = infer_club_availability(
        store,
        club_id="arsenal",
        competition_id="eng-premier-league",
        season_id="2026-27",
        as_of_date="2026-11-28",
    )
    assert all(f.status_flag == "estimated" for f in findings)
    by_pid_cat = {(f.player_id, f.category) for f in findings}
    assert ("p3", "suspension") in by_pid_cat  # Red card in latest match
    assert ("p2", "suspension") in by_pid_cat  # 5th yellow in latest match
    assert ("p1", "absence_unexplained") in by_pid_cat  # Regular starter absent last 2 squads
    # Unused bench player p12 was in squad -> must NOT be flagged absent
    assert ("p12", "absence_unexplained") not in by_pid_cat
    store.close()
