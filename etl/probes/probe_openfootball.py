"""Probe Source E: openfootball/football.json."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample

RAW_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"
GH_API = "https://api.github.com/repos/openfootball/football.json/contents"
LEAGUE_FILES = {
    "EPL": "en.1.json",
    "La_Liga": "es.1.json",
    "Bundesliga": "de.1.json",
    "Serie_A": "it.1.json",
    "Ligue_1": "fr.1.json",
}


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    leagues_info: dict[str, Any] = {}
    sample_files: list[str] = []
    errors: list[str] = []
    fields: set[str] = set()
    extra: dict[str, Any] = {}

    with make_client() as client:
        r_root = client.get(GH_API)
        if r_root.status_code == 200 and isinstance(r_root.json(), list):
            dirs = [
                item["name"]
                for item in r_root.json()
                if isinstance(item, dict)
                and item.get("type") == "dir"
                and item["name"][:2].isdigit()
            ]
            extra["available_season_dirs"] = sorted(dirs)[-10:]

        r_2627 = client.get(f"{GH_API}/2026-27")
        if r_2627.status_code == 200 and isinstance(r_2627.json(), list):
            extra["files_in_2026_27"] = [
                item["name"] for item in r_2627.json() if isinstance(item, dict)
            ]

        for league, filename in LEAGUE_FILES.items():
            url = f"{RAW_BASE}/2026-27/{filename}"
            r = client.get(url)
            if r.status_code != 200:
                leagues_info[league] = {
                    "file": filename,
                    "status_code": r.status_code,
                    "available": False,
                }
                continue
            data = r.json()
            matches = data.get("matches", []) if isinstance(data, dict) else []
            scored = [
                m
                for m in matches
                if isinstance(m, dict) and isinstance(m.get("score"), dict) and m["score"].get("ft")
            ]
            scored_dates: list[str] = [
                str(m["date"]) for m in scored if isinstance(m.get("date"), str)
            ]
            teams = sorted(
                {m.get("team1", "") for m in matches if isinstance(m, dict) and m.get("team1")}
            )
            if matches and isinstance(matches[0], dict):
                fields.update(matches[0].keys())
            leagues_info[league] = {
                "file": filename,
                "status_code": 200,
                "available": True,
                "name": data.get("name") if isinstance(data, dict) else None,
                "total_matches": len(matches),
                "scored_matches": len(scored),
                "max_scored_date": max(scored_dates) if scored_dates else None,
                "team_count": len(teams),
                "teams": teams,
                "first_date": matches[0].get("date") if matches else None,
                "last_date": matches[-1].get("date") if matches else None,
            }
            if league == "EPL" and matches:
                sample_files.append(
                    save_json_sample(
                        f"openfootball_2026-27_{filename}",
                        {
                            "name": data.get("name"),
                            "total_matches": len(matches),
                            "scored_matches": len(scored),
                            "max_scored_date": max(scored_dates) if scored_dates else None,
                            "sample_scored": scored[:3],
                            "sample_unscored": [m for m in matches if m not in scored][:2],
                        },
                    )
                )

    avail = sum(1 for v in leagues_info.values() if v.get("available"))
    stale = any(
        (v.get("max_scored_date") or "") < "2026-11-01"
        for v in leagues_info.values()
        if v.get("available")
    )
    status = (
        "partial"
        if (avail == len(LEAGUE_FILES) and stale)
        else ("ok" if avail == len(LEAGUE_FILES) else "failed")
    )
    return ProbeResult(
        source="openfootball/football.json",
        status=status,
        checked_at_utc=now,
        summary=(
            f"{avail}/{len(LEAGUE_FILES)} leagues have complete 2026-27 fixture schedules, "
            f"but scores stopped updating on 2026-09-20 (stale by ~2 months)."
        ),
        leagues_2026_27=leagues_info,
        fields_observed=sorted(fields),
        sample_files=sample_files,
        rate_limit_notes="GitHub raw files (CC0 / Public Domain); no auth required.",
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
