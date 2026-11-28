"""Probe Source A: football-data.org v4 API."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample

BASE_URL = "https://api.football-data.org/v4"
LEAGUES = ["PL", "PD", "BL1", "SA", "FL1"]


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    api_key = os.getenv("FOOTBALL_DATA_ORG_KEY", "").strip()
    headers = {"X-Auth-Token": api_key} if api_key else {}

    with make_client(headers=headers) as client:
        if not api_key:
            resp = client.get(f"{BASE_URL}/competitions/PL")
            body: Any
            try:
                body = resp.json()
            except Exception:
                body = {"raw_text": resp.text[:500]}

            sample_payload = {
                "probe_note": "Unauthenticated probe; FOOTBALL_DATA_ORG_KEY not set in env.",
                "url": str(resp.url),
                "status_code": resp.status_code,
                "rate_limit_headers": {
                    k: v
                    for k, v in resp.headers.items()
                    if "request" in k.lower() or "rate" in k.lower() or "api" in k.lower()
                },
                "body": body,
            }
            sample_file = save_json_sample("football_data_org_pl_unauth.json", sample_payload)
            # Also check /v4/competitions to see if listing works without token
            time.sleep(6.2)
            resp_list = client.get(f"{BASE_URL}/competitions")
            list_info: dict[str, Any] = {"status_code": resp_list.status_code}
            if resp_list.status_code == 200:
                comps = resp_list.json().get("competitions", [])
                target_comps = {
                    c["code"]: {
                        "name": c.get("name"),
                        "plan": c.get("plan"),
                        "currentSeason": c.get("currentSeason"),
                    }
                    for c in comps
                    if c.get("code") in LEAGUES
                }
                list_info["target_competitions"] = target_comps
                save_json_sample("football_data_org_competitions.json", target_comps)

            return ProbeResult(
                source="football-data.org v4",
                status="auth_required",
                checked_at_utc=now,
                summary=(
                    f"FOOTBALL_DATA_ORG_KEY not set. GET /competitions/PL returned HTTP "
                    f"{resp.status_code}; GET /competitions returned HTTP {resp_list.status_code}."
                ),
                leagues_2026_27=list_info.get("target_competitions", {}),
                fields_observed=list(body.keys()) if isinstance(body, dict) else [],
                sample_files=[sample_file]
                + (
                    ["data/samples/football_data_org_competitions.json"]
                    if resp_list.status_code == 200
                    else []
                ),
                rate_limit_notes="Free tier: 10 req/min (6s throttle enforced). Key required.",
                extra={"competitions_endpoint": list_info},
            )

        leagues_info: dict[str, Any] = {}
        sample_files: list[str] = []
        errors: list[str] = []
        fields: set[str] = set()

        for idx, code in enumerate(LEAGUES):
            if idx > 0:
                time.sleep(6.2)
            r = client.get(f"{BASE_URL}/competitions/{code}/matches", params={"season": 2026})
            if r.status_code != 200:
                errors.append(f"{code} matches HTTP {r.status_code}: {r.text[:200]}")
                leagues_info[code] = {"status_code": r.status_code, "count": 0}
                continue
            data = r.json()
            matches = data.get("matches", [])
            statuses: dict[str, int] = {}
            for m in matches:
                st = str(m.get("status", "UNKNOWN"))
                statuses[st] = statuses.get(st, 0) + 1
            if matches:
                fields.update(matches[0].keys())
            leagues_info[code] = {
                "status_code": 200,
                "match_count": len(matches),
                "statuses": statuses,
                "first_date": matches[0].get("utcDate") if matches else None,
                "last_date": matches[-1].get("utcDate") if matches else None,
            }
            if code == "PL":
                sample_payload = {
                    "competition": data.get("competition"),
                    "resultSet": data.get("resultSet"),
                    "sample_matches": matches[:3],
                }
                sample_files.append(
                    save_json_sample("football_data_org_pl_2026.json", sample_payload)
                )

        status = "ok" if not errors else ("partial" if len(errors) < len(LEAGUES) else "failed")
        return ProbeResult(
            source="football-data.org v4",
            status=status,
            checked_at_utc=now,
            summary=f"Authenticated probe across {len(LEAGUES)} leagues; {len(errors)} errors.",
            leagues_2026_27=leagues_info,
            fields_observed=sorted(fields),
            sample_files=sample_files,
            rate_limit_notes="Free tier: 10 req/min; probed with 6.2s sleep between calls.",
            errors=errors,
        )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
