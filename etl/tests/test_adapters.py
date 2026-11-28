"""Unit tests for all Phase 1 adapters and disabled-provider gates."""

from __future__ import annotations

from pathlib import Path

import pytest
from touchline.adapters.api_football import ApiFootballAdapter
from touchline.adapters.base import ProviderDisabledError
from touchline.adapters.espn import parse_espn_clock, parse_espn_summary
from touchline.adapters.football_data_co_uk import parse_fdcu_csv
from touchline.adapters.fotmob import FotMobShotDataProvider
from touchline.adapters.openfootball import parse_openfootball_payload
from touchline.adapters.understat import UnderstatShotDataProvider
from touchline.config import Settings
from touchline.db.store import TouchlineStore


def test_parse_fdcu_csv_handles_xg_and_legacy_rows() -> None:
    csv_2627 = (
        "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,HTHG,HTAG,Referee,HxG,AxG,HS,AS,HST,AST,"
        "HF,AF,HC,AC,HY,AY,HR,AR,AvgH,AvgD,AvgA\n"
        "E0,21/08/2026,20:00,Arsenal,Coventry,3,0,2,0,T Bramall,1.88,0.20,20,4,6,1,"
        "10,13,8,2,1,1,0,0,1.19,6.77,14.19\n"
    )
    rows = parse_fdcu_csv(
        csv_2627,
        competition_id="eng-premier-league",
        competition_type="league",
        season_id="2026-27",
    )
    assert len(rows) == 1
    m = rows[0]
    assert m.match_date == "2026-08-21"
    assert m.kickoff_utc == "2026-08-21T20:00:00Z"
    assert m.home_xg == pytest.approx(1.88)
    assert m.away_xg == pytest.approx(0.20)
    assert m.xg_source == "football_data_co_uk"
    assert m.avg_home_odds == pytest.approx(1.19)

    csv_legacy = (
        "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,HTHG,HTAG,HS,AS,HST,AST,B365H,B365D,B365A\n"
        "E0,16/08/14,Arsenal,Crystal Palace,2,1,1,1,14,4,6,2,1.25,6.0,15.0\n"
    )
    old = parse_fdcu_csv(
        csv_legacy,
        competition_id="eng-premier-league",
        competition_type="league",
        season_id="2014-15",
    )
    assert len(old) == 1
    assert old[0].match_date == "2014-08-16"
    assert old[0].home_xg is None
    assert old[0].xg_source is None
    assert old[0].avg_home_odds == pytest.approx(1.25)


def test_openfootball_parser_handles_list_and_dict_score_shapes() -> None:
    payload = {
        "name": "English Premier League 2026/27",
        "matches": [
            {
                "round": "Matchday 1",
                "date": "2026-08-21",
                "time": "20:00",
                "team1": "Arsenal FC",
                "team2": "Coventry City FC",
                "score": {"ht": [2, 0], "ft": [3, 0]},
            },
            {
                "round": "Matchday 3",
                "date": "2026-09-05",
                "time": "15:00",
                "team1": "Nottingham Forest FC",
                "team2": "Tottenham Hotspur FC",
                "score": [0, 0],
            },
        ],
    }
    fixtures = parse_openfootball_payload(
        payload,
        competition_id="eng-premier-league",
        competition_type="league",
        season_id="2026-27",
    )
    assert len(fixtures) == 2
    assert fixtures[0].status == "FINISHED"
    assert fixtures[0].home_goals == 3 and fixtures[0].matchweek == 1
    assert fixtures[1].status == "SCHEDULED"
    assert fixtures[1].home_goals is None and fixtures[1].matchweek == 3


def test_espn_clock_and_summary_parser() -> None:
    assert parse_espn_clock("45'+2'") == (45, 2)
    assert parse_espn_clock("78'") == (78, 0)
    assert parse_espn_clock("") == (0, 0)

    payload = {
        "gameInfo": {"venue": {"fullName": "Etihad Stadium"}},
        "keyEvents": [
            {
                "id": "e1",
                "type": {"type": "goal", "text": "Goal"},
                "clock": {"displayValue": "16'"},
                "scoringPlay": True,
                "team": {"displayName": "Manchester City"},
                "participants": [
                    {"athlete": {"id": "p1", "displayName": "Erling Haaland"}},
                    {"athlete": {"id": "p2", "displayName": "Phil Foden"}},
                ],
                "text": "Goal! Erling Haaland",
            },
            {
                "id": "e2",
                "type": {"type": "substitution", "text": "Substitution"},
                "clock": {"displayValue": "70'"},
                "scoringPlay": False,
                "team": {"displayName": "Manchester City"},
                "participants": [
                    {"athlete": {"id": "p3", "displayName": "Rayan Cherki"}},
                    {"athlete": {"id": "p2", "displayName": "Phil Foden"}},
                ],
                "text": "Rayan Cherki replaces Phil Foden",
            },
        ],
        "rosters": [
            {
                "homeAway": "home",
                "formation": "4-2-3-1",
                "team": {"id": "382", "displayName": "Manchester City"},
                "roster": [
                    {
                        "starter": True,
                        "subbedIn": False,
                        "subbedOut": False,
                        "jersey": "9",
                        "formationPlace": "9",
                        "position": {"abbreviation": "F"},
                        "athlete": {"id": "p1", "displayName": "Erling Haaland"},
                        "stats": [
                            {"name": "totalGoals", "value": 1.0},
                            {"name": "totalShots", "value": 4.0},
                        ],
                        "plays": [],
                    },
                    {
                        "starter": True,
                        "subbedIn": False,
                        "subbedOut": True,
                        "jersey": "47",
                        "formationPlace": "10",
                        "position": {"abbreviation": "AM"},
                        "athlete": {"id": "p2", "displayName": "Phil Foden"},
                        "stats": [{"name": "goalAssists", "value": 1.0}],
                        "plays": [{"clock": {"displayValue": "70'"}, "substitution": True}],
                    },
                    {
                        "starter": False,
                        "subbedIn": True,
                        "subbedOut": False,
                        "jersey": "10",
                        "position": {"abbreviation": "AM"},
                        "athlete": {"id": "p3", "displayName": "Rayan Cherki"},
                        "stats": [],
                        "plays": [{"clock": {"displayValue": "70'"}, "substitution": True}],
                    },
                    {
                        "starter": False,
                        "subbedIn": False,
                        "subbedOut": False,
                        "jersey": "18",
                        "position": {"abbreviation": "G"},
                        "athlete": {"id": "p4", "displayName": "Unused Keeper"},
                        "stats": [],
                        "plays": [],
                    },
                ],
            }
        ],
        "boxscore": {
            "teams": [
                {
                    "homeAway": "home",
                    "team": {"displayName": "Manchester City"},
                    "statistics": [
                        {"name": "possessionPct", "displayValue": "62.5"},
                        {"name": "totalShots", "displayValue": "18"},
                    ],
                }
            ]
        },
    }
    detail = parse_espn_summary("401879227", payload)
    assert detail.home_formation == "4-2-3-1"
    assert detail.lineup_status == "confirmed"
    assert len(detail.events) == 2
    assert detail.events[0].event_type == "goal"
    assert detail.events[1].event_type == "substitution"
    by_pid = {a.source_player_id: a for a in detail.appearances}
    assert by_pid["p1"].minutes_played == 90 and by_pid["p1"].goals == 1
    assert by_pid["p2"].minutes_played == 70 and by_pid["p2"].minute_out == 70
    assert by_pid["p3"].minutes_played == 20 and by_pid["p3"].minute_in == 70
    assert by_pid["p4"].minutes_played == 0 and by_pid["p4"].in_squad is True


def test_disabled_shot_providers_refuse_requests_by_default(tmp_path: Path) -> None:
    settings = Settings(
        db_path=tmp_path / "t.sqlite",
        raw_cache_dir=tmp_path / "raw",
        user_agent="TestUA/1.0",
        football_data_org_key=None,
        api_football_key=None,
        enable_fotmob=False,
        enable_understat=False,
    )
    fm = FotMobShotDataProvider(settings)
    us = UnderstatShotDataProvider(settings)
    assert fm.enabled is False
    assert us.enabled is False
    with pytest.raises(ProviderDisabledError):
        fm.fetch_match_shots("eng-premier-league", "5795532")
    with pytest.raises(ProviderDisabledError):
        us.fetch_match_shots("eng-premier-league", "12345")


def test_api_football_budget_and_graceful_degradation(tmp_path: Path) -> None:
    store = TouchlineStore(tmp_path / "af.sqlite")
    store.init_schema()
    settings = Settings(
        db_path=tmp_path / "af.sqlite",
        raw_cache_dir=tmp_path / "raw",
        user_agent="TestUA/1.0",
        football_data_org_key=None,
        api_football_key=None,
        enable_fotmob=False,
        enable_understat=False,
    )
    af = ApiFootballAdapter(settings, store)
    assert af.is_configured is False
    assert af.fetch_injuries("eng-premier-league", "2026-27") == []

    # Verify strict daily quota counter stops at limit
    assert store.check_and_increment_api_budget("api_football", 2) is True
    assert store.check_and_increment_api_budget("api_football", 2) is True
    assert store.check_and_increment_api_budget("api_football", 2) is False
    store.close()
