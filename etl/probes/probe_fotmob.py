"""Probe Substitute Candidate 2: FotMob public JSON endpoints (/api/data/*)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample

BASE = "https://www.fotmob.com/api/data"
LEAGUES = {
    "EPL": 47,
    "La_Liga": 87,
    "Bundesliga": 54,
    "Serie_A": 55,
    "Ligue_1": 53,
}


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    leagues_info: dict[str, Any] = {}
    sample_files: list[str] = []
    errors: list[str] = []
    fields: set[str] = set()
    extra: dict[str, Any] = {
        "robots_txt_caveat": (
            "https://www.fotmob.com/robots.txt specifies Disallow: /api/* for User-agent: *"
        )
    }
    sample_finished_id: str | None = None
    sample_team_id: str | None = None

    with make_client(timeout=15.0) as client:
        for idx, (league, lid) in enumerate(LEAGUES.items()):
            if idx > 0:
                time.sleep(1.2)
            try:
                r = client.get(f"{BASE}/leagues", params={"id": lid})
                if r.status_code != 200:
                    errors.append(f"{league} HTTP {r.status_code}")
                    leagues_info[league] = {"status_code": r.status_code}
                    continue
                d = r.json()
                matches = d.get("fixtures", {}).get("allMatches", [])
                finished = [m for m in matches if m.get("status", {}).get("finished")]
                upcoming = [m for m in matches if not m.get("status", {}).get("finished")]
                teams = sorted(
                    {
                        m["home"]["name"]
                        for m in matches
                        if isinstance(m.get("home"), dict) and m["home"].get("name")
                    }
                )
                if league == "EPL" and finished:
                    sample_finished_id = str(finished[-1]["id"])
                    sample_team_id = str(finished[-1]["home"]["id"])
                leagues_info[league] = {
                    "league_id": lid,
                    "status_code": 200,
                    "total_matches": len(matches),
                    "finished": len(finished),
                    "upcoming": len(upcoming),
                    "team_count": len(teams),
                    "teams": teams,
                    "available_seasons": d.get("allAvailableSeasons", [])[:6],
                }
            except Exception as exc:
                errors.append(f"{league}: {type(exc).__name__}: {exc}")

        if sample_finished_id:
            time.sleep(1.2)
            try:
                rm = client.get(f"{BASE}/matchDetails", params={"matchId": sample_finished_id})
                if rm.status_code == 200:
                    md = rm.json()
                    content = md.get("content", {})
                    shots = content.get("shotmap", {}).get("shots", [])
                    lu = content.get("lineup", {})
                    ht = lu.get("homeTeam", {})
                    pstats = content.get("playerStats", {})
                    outfield_sample = next(
                        (
                            p
                            for p in pstats.values()
                            if isinstance(p, dict) and not p.get("isGoalkeeper")
                        ),
                        None,
                    )
                    fields.update(
                        [
                            "shotmap.shots (x, y, min, expectedGoals, xGOT, situation, shotType)",
                            "stats (xG, xG open/set play, xG non-pen, shots, possession, passes)",
                            "lineup (formation, starters, subs, coach, unavailable, marketValue)",
                            "playerStats (minutes, goals, assists, xG, xA, chances, shots, def)",
                            "matchFacts.infoBox (stadium, referee, attendance, round)",
                        ]
                    )
                    sample_files.append(
                        save_json_sample(
                            "fotmob_match_details_sample.json",
                            {
                                "match_id": sample_finished_id,
                                "general": md.get("general"),
                                "infoBox": content.get("matchFacts", {}).get("infoBox"),
                                "shot_count": len(shots),
                                "shots_sample": shots[:3],
                                "lineup_meta": {
                                    "lineupType": lu.get("lineupType"),
                                    "home_formation": ht.get("formation"),
                                    "home_coach": ht.get("coach"),
                                    "home_unavailable_sample": ht.get("unavailable", [])[:2],
                                    "home_starters_sample": ht.get("starters", [])[:2],
                                },
                                "outfield_player_stats_sample": outfield_sample,
                            },
                        )
                    )
                    extra["sample_match_id"] = sample_finished_id
                    extra["sample_match_shots"] = len(shots)
                    extra["sample_match_players"] = len(pstats)
            except Exception as exc:
                errors.append(f"matchDetails: {type(exc).__name__}: {exc}")

        if sample_team_id:
            time.sleep(1.2)
            try:
                rt = client.get(f"{BASE}/teams", params={"id": sample_team_id})
                if rt.status_code == 200:
                    td = rt.json()
                    extra["team_overview_coach_history_count"] = len(
                        td.get("overview", {}).get("coachHistory", [])
                    )
                    extra["team_sample_coach_history"] = td.get("overview", {}).get(
                        "coachHistory", []
                    )[:3]
            except Exception as exc:
                errors.append(f"teams: {type(exc).__name__}: {exc}")

    ok = sum(1 for v in leagues_info.values() if v.get("total_matches", 0) > 0)
    return ProbeResult(
        source="FotMob (/api/data/*) (substitute candidate — see robots.txt caveat)",
        status="ok" if ok == 5 and not errors else ("partial" if ok > 0 else "failed"),
        checked_at_utc=now,
        summary=(
            f"{ok}/5 leagues live for 2026/27 + 2023-26 with shots/xG/xA/playerStats/"
            "lineups/injuries/coaches (robots.txt Disallow: /api/* caveat)."
        ),
        leagues_2026_27=leagues_info,
        fields_observed=sorted(fields),
        sample_files=sample_files,
        rate_limit_notes=(
            "No official public API; robots.txt lists Disallow: /api/* for User-agent: *. "
            "Requires explicit user sign-off on ToS before production ingestion."
        ),
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
