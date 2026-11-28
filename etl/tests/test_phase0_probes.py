"""Phase 0 verification tests: probe utilities, sample artifacts, and entity comparator."""

from __future__ import annotations

import json
from pathlib import Path

from etl.probes.common import SAMPLES_DIR
from etl.probes.probe_clubelo import parse_ranking_embedded_json
from etl.probes.run_all_probes import compare_club_names

EXPECTED_SAMPLES = [
    "football_data_org_pl_unauth.json",
    "football_data_org_competitions.json",
    "understat_probe_status.json",
    "understat_maintenance_response.html",
    "football_data_co_uk_2627_E0.csv",
    "clubelo_probe_2026-11-28.json",
    "openfootball_2026-27_en.1.json",
    "transfermarkt_clubs_sample.csv",
    "transfermarkt_meta.json",
    "api_football_status.json",
    "soccerdata_probe.json",
    "espn_epl_2026_summary_sample.json",
    "fotmob_match_details_sample.json",
    "_probe_summary.json",
]


def test_all_expected_samples_exist_and_nonempty() -> None:
    for fname in EXPECTED_SAMPLES:
        path = Path(SAMPLES_DIR) / fname
        assert path.exists(), f"Missing sample file: {fname}"
        assert path.stat().st_size > 0, f"Empty sample file: {fname}"


def test_probe_summary_covers_all_sources_and_leagues() -> None:
    summary_path = Path(SAMPLES_DIR) / "_probe_summary.json"
    data = json.loads(summary_path.read_text(encoding="utf-8"))
    results = data["results"]
    for key in [
        "football_data_org",
        "understat",
        "football_data_co_uk",
        "clubelo",
        "openfootball",
        "transfermarkt",
        "api_football",
        "soccerdata",
        "espn",
        "fotmob",
    ]:
        assert key in results, f"Missing source probe result: {key}"
        assert results[key]["status"] in {"ok", "partial", "auth_required", "failed"}

    comp = data["entity_name_comparison"]
    assert set(comp.keys()) == {"EPL", "La_Liga", "Bundesliga", "Serie_A", "Ligue_1"}


def test_clubelo_embedded_json_parser() -> None:
    snippet = (
        '"values": ['
        '{"Colour": "#EF0107", "Elo": 2041.13, "FedURL": "ENG", '
        '"Federation": "England", "Level": 1, "Name": "Arsenal", "TLC": "ARS"},'
        '{"Colour": "#FFFFFF", "Elo": 2005.76, "FedURL": "ESP", '
        '"Federation": "Spain", "Level": 1, "Name": "Real Madrid", "TLC": "RMA"}'
        "]"
    )
    parsed = parse_ranking_embedded_json(snippet)
    assert len(parsed) == 2
    assert parsed[0]["Name"] == "Arsenal"
    assert parsed[1]["TLC"] == "RMA"


def test_compare_club_names_detects_mismatches() -> None:
    mock_results = {
        "openfootball": {
            "leagues_2026_27": {"EPL": {"teams": ["Arsenal FC", "Manchester City FC"]}}
        },
        "football_data_co_uk": {"leagues_2026_27": {"EPL": {"teams": ["Arsenal", "Man City"]}}},
    }
    out = compare_club_names(mock_results)
    epl = out["EPL"]
    assert epl["sources_with_lists"] == {"football_data_co_uk": 2, "openfootball": 2}
    assert "openfootball_vs_football_data_co_uk" in epl["exact_mismatches"]
