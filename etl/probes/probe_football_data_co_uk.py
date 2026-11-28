"""Probe Source C: football-data.co.uk historical & current CSVs."""

from __future__ import annotations

import csv
import io
import time
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_text_sample

BASE_URL = "https://www.football-data.co.uk/mmz4281"
LEAGUES = {
    "EPL": "E0",
    "La_Liga": "SP1",
    "Bundesliga": "D1",
    "Serie_A": "I1",
    "Ligue_1": "F1",
}


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    leagues_info: dict[str, Any] = {}
    sample_files: list[str] = []
    errors: list[str] = []
    fields: list[str] = []
    extra: dict[str, Any] = {}

    with make_client() as client:
        for idx, (league_name, code) in enumerate(LEAGUES.items()):
            if idx > 0:
                time.sleep(0.5)
            url = f"{BASE_URL}/2627/{code}.csv"
            try:
                r = client.get(url)
                if r.status_code != 200:
                    errors.append(f"{league_name} ({url}): HTTP {r.status_code}")
                    leagues_info[league_name] = {"status_code": r.status_code}
                    continue
                text = r.content.decode("utf-8-sig", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                rows = [row for row in reader if row.get("HomeTeam")]
                if league_name == "EPL":
                    fields = list(reader.fieldnames or [])
                    sample_lines = text.splitlines()[:16]
                    sample_files.append(
                        save_text_sample(
                            "football_data_co_uk_2627_E0.csv", "\n".join(sample_lines) + "\n"
                        )
                    )
                teams = sorted({row["HomeTeam"] for row in rows if row.get("HomeTeam")})
                leagues_info[league_name] = {
                    "code": code,
                    "status_code": 200,
                    "row_count": len(rows),
                    "team_count": len(teams),
                    "teams": teams,
                    "first_date": rows[0].get("Date") if rows else None,
                    "last_date": rows[-1].get("Date") if rows else None,
                    "column_count": len(reader.fieldnames or []),
                }
            except Exception as exc:
                errors.append(f"{league_name}: {type(exc).__name__}: {exc}")

        # Spot-check historical availability (2014/15 and 1993/94)
        for season_code in ["1415", "2425", "2526", "9394"]:
            time.sleep(0.3)
            r = client.get(f"{BASE_URL}/{season_code}/E0.csv")
            if r.status_code == 200:
                text = r.content.decode("utf-8-sig", errors="replace")
                row_count = sum(
                    1 for row in csv.DictReader(io.StringIO(text)) if row.get("HomeTeam")
                )
                extra[f"E0_{season_code}_rows"] = row_count
            else:
                extra[f"E0_{season_code}_status"] = r.status_code

    ok_leagues = sum(1 for v in leagues_info.values() if v.get("row_count", 0) > 0)
    status = (
        "ok"
        if ok_leagues == len(LEAGUES) and not errors
        else ("partial" if ok_leagues > 0 else "failed")
    )
    return ProbeResult(
        source="football-data.co.uk CSV",
        status=status,
        checked_at_utc=now,
        summary=f"{ok_leagues}/{len(LEAGUES)} leagues have 2026/27 CSV rows; {len(errors)} errors.",
        leagues_2026_27=leagues_info,
        fields_observed=fields[:40],
        sample_files=sample_files,
        rate_limit_notes="Static CSV downloads; polite 0.5s spacing + local caching.",
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
