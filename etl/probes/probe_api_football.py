"""Probe Source G: API-Football v3 (api-sports.io)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample

BASE_URL = "https://v3.football.api-sports.io"


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    api_key = os.getenv("API_FOOTBALL_KEY", "").strip()
    headers = {"x-apisports-key": api_key} if api_key else {}

    with make_client(headers=headers) as client:
        resp = client.get(f"{BASE_URL}/status")
        body: Any
        try:
            body = resp.json()
        except Exception:
            body = {"raw_text": resp.text[:500]}

        rate_headers = {
            k: v
            for k, v in resp.headers.items()
            if "ratelimit" in k.lower() or "remaining" in k.lower() or "limit" in k.lower()
        }
        sample_payload = {
            "probe_note": (
                "Authenticated /status check (does not count toward daily quota)."
                if api_key
                else "Unauthenticated /status probe; API_FOOTBALL_KEY not set in env."
            ),
            "url": str(resp.url),
            "status_code": resp.status_code,
            "rate_headers": rate_headers,
            "body": body,
        }
        sample_file = save_json_sample("api_football_status.json", sample_payload)

        if not api_key:
            err_preview = body.get("errors") if isinstance(body, dict) else "n/a"
            return ProbeResult(
                source="API-Football v3",
                status="auth_required",
                checked_at_utc=now,
                summary=(
                    f"API_FOOTBALL_KEY not set. GET /status returned HTTP "
                    f"{resp.status_code} with errors={err_preview}."
                ),
                fields_observed=list(body.keys()) if isinstance(body, dict) else [],
                sample_files=[sample_file],
                rate_limit_notes=(
                    "Free plan: 100 req/day; verify whether free plan allows "
                    "2026/27 season once key is supplied."
                ),
                extra={"rate_headers": rate_headers},
            )

        # If key is present, run ONE minimal Premier League 2026 query to check season access.
        r_fix = client.get(f"{BASE_URL}/fixtures", params={"league": 39, "season": 2026, "next": 2})
        fix_body = r_fix.json() if r_fix.status_code == 200 else {"raw_text": r_fix.text[:300]}
        fix_sample = save_json_sample("api_football_pl_2026_next.json", fix_body)
        errs = fix_body.get("errors", []) if isinstance(fix_body, dict) else []
        results = fix_body.get("results", 0) if isinstance(fix_body, dict) else 0
        return ProbeResult(
            source="API-Football v3",
            status="ok" if results > 0 and not errs else "partial",
            checked_at_utc=now,
            summary=(
                "Authenticated probe: /fixtures?league=39&season=2026&next=2 "
                f"returned results={results}, errors={errs}."
            ),
            fields_observed=list(fix_body.keys()) if isinstance(fix_body, dict) else [],
            sample_files=[sample_file, fix_sample],
            rate_limit_notes=(
                "Free plan: 100 req/day; strictly budgeted for matchday lineups/injuries/coaches."
            ),
            errors=[str(errs)] if errs else [],
            extra={"account_status": body.get("response") if isinstance(body, dict) else None},
        )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
