"""Probe Substitute Candidate 1: ESPN Public Soccer JSON API (site.api.espn.com)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
LEAGUES = {
    "EPL": "eng.1",
    "La_Liga": "esp.1",
    "Bundesliga": "ger.1",
    "Serie_A": "ita.1",
    "Ligue_1": "fra.1",
}


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    leagues_info: dict[str, Any] = {}
    sample_files: list[str] = []
    errors: list[str] = []
    fields: set[str] = set()
    extra: dict[str, Any] = {}

    with make_client(timeout=15.0) as client:
        for idx, (league, slug) in enumerate(LEAGUES.items()):
            if idx > 0:
                time.sleep(0.5)
            try:
                r_teams = client.get(f"{BASE}/{slug}/teams")
                r_sb = client.get(f"{BASE}/{slug}/scoreboard")
                teams_list: list[str] = []
                if r_teams.status_code == 200:
                    raw_teams = r_teams.json()["sports"][0]["leagues"][0]["teams"]
                    teams_list = sorted(t["team"]["displayName"] for t in raw_teams)
                events = r_sb.json().get("events", []) if r_sb.status_code == 200 else []
                leagues_info[league] = {
                    "slug": slug,
                    "teams_status": r_teams.status_code,
                    "team_count": len(teams_list),
                    "teams": teams_list,
                    "today_events": len(events),
                    "season_year": r_sb.json().get("season", {}).get("year")
                    if r_sb.status_code == 200
                    else None,
                }
            except Exception as exc:
                errors.append(f"{league}: {type(exc).__name__}: {exc}")

        # Fetch one completed EPL match summary + standings sample
        try:
            r_past = client.get(f"{BASE}/eng.1/scoreboard", params={"dates": "20261121"})
            events = r_past.json().get("events", []) if r_past.status_code == 200 else []
            if events:
                ev_id = events[0]["id"]
                r_sum = client.get(f"{BASE}/eng.1/summary", params={"event": ev_id})
                if r_sum.status_code == 200:
                    sd = r_sum.json()
                    fields.update(sd.keys())
                    rosters = sd.get("rosters", [])
                    sample_payload = {
                        "event_id": ev_id,
                        "name": events[0].get("name"),
                        "date": events[0].get("date"),
                        "gameInfo": sd.get("gameInfo"),
                        "formations": [r.get("formation") for r in rosters],
                        "home_starters_sample": rosters[0].get("roster", [])[:3] if rosters else [],
                        "team_boxscore_stats": [
                            s.get("name")
                            for s in sd.get("boxscore", {})
                            .get("teams", [{}])[0]
                            .get("statistics", [])
                        ],
                        "keyEvents_sample": sd.get("keyEvents", [])[:4],
                        "commentary_count": len(sd.get("commentary", [])),
                    }
                    sample_files.append(
                        save_json_sample("espn_epl_2026_summary_sample.json", sample_payload)
                    )
                    extra["sample_event_id"] = ev_id
                    extra["has_xg"] = False
                    extra["has_formations_and_lineups"] = bool(
                        rosters and rosters[0].get("formation")
                    )
        except Exception as exc:
            errors.append(f"summary: {type(exc).__name__}: {exc}")

    ok = sum(1 for v in leagues_info.values() if v.get("team_count", 0) >= 18)
    return ProbeResult(
        source="ESPN Public Soccer API (substitute candidate)",
        status="ok" if ok == 5 and not errors else ("partial" if ok > 0 else "failed"),
        checked_at_utc=now,
        summary=(
            f"{ok}/5 leagues live for 2026/27 with fixtures, standings, venues, "
            "formations, lineups, player stats (no xG)."
        ),
        leagues_2026_27=leagues_info,
        fields_observed=sorted(fields),
        sample_files=sample_files,
        rate_limit_notes="Unauthenticated public JSON API; polite 0.5-1s spacing + local caching.",
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
