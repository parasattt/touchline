"""Probe Source B: Understat (via understatAPI + direct HTTP verification)."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample, save_text_sample

LEAGUES = ["EPL", "La_Liga", "Bundesliga", "Serie_A", "Ligue_1"]


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    leagues_info: dict[str, Any] = {}
    sample_files: list[str] = []
    errors: list[str] = []
    fields: set[str] = set()
    extra: dict[str, Any] = {}

    # 1. Direct check on understat.com to detect site-wide maintenance/outage fast
    with make_client(timeout=15.0) as client:
        try:
            r = client.get("https://understat.com/league/EPL/2026")
            plain = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text)).strip()
            extra["direct_epl_2026_status"] = r.status_code
            extra["direct_epl_2026_len"] = len(r.text)
            extra["direct_epl_2026_text_preview"] = plain[:240]
            if "We will come back soon" in r.text or "/css/errors.css" in r.text:
                sample_files.append(
                    save_text_sample("understat_maintenance_response.html", r.text[:2500])
                )
                sample_files.append(
                    save_json_sample(
                        "understat_probe_status.json",
                        {
                            "checked_at_utc": now,
                            "url": str(r.url),
                            "http_status": r.status_code,
                            "detected_state": "site_offline_maintenance",
                            "visible_message": plain[:240],
                            "note": (
                                "Understat returns HTTP 200 HTML error page "
                                "(/css/errors.css) on all league & AJAX endpoints."
                            ),
                        },
                    )
                )
                for league in LEAGUES:
                    leagues_info[league] = {"status": "offline_maintenance"}
                return ProbeResult(
                    source="Understat (understatAPI)",
                    status="failed",
                    checked_at_utc=now,
                    summary=(
                        "Understat.com is offline (returns HTTP 200 maintenance "
                        "page: 'We will come back soon')."
                    ),
                    leagues_2026_27=leagues_info,
                    fields_observed=[],
                    sample_files=sample_files,
                    rate_limit_notes=(
                        "N/A while offline; normally >= 1.5s polite delay between requests."
                    ),
                    errors=[
                        "Site-wide outage: 'We will come back soon' on /league/* & /getLeagueData/*"
                    ],
                    extra=extra,
                )
        except Exception as exc:
            errors.append(f"direct check: {type(exc).__name__}: {exc}")

    # 2. If online, run understatAPI across all 5 leagues (lazy import: optional [recon] extra)
    try:
        from understatapi import UnderstatClient

        with UnderstatClient() as understat:
            for idx, league in enumerate(LEAGUES):
                if idx > 0:
                    time.sleep(1.5)
                try:
                    matches = understat.league(league=league).get_match_data(season="2026")
                    finished = [m for m in matches if m.get("isResult")]
                    upcoming = [m for m in matches if not m.get("isResult")]
                    teams = sorted(
                        {m["h"]["title"] for m in matches if isinstance(m.get("h"), dict)}
                    )
                    if matches:
                        fields.update(f"match.{k}" for k in matches[0])
                    leagues_info[league] = {
                        "total_matches": len(matches),
                        "finished": len(finished),
                        "upcoming": len(upcoming),
                        "team_count": len(teams),
                        "teams": teams,
                    }
                    if league == "EPL" and matches:
                        sample_files.append(
                            save_json_sample(
                                "understat_epl_2026_matches_sample.json",
                                {"total_matches": len(matches), "sample": matches[:3]},
                            )
                        )
                except Exception as exc:
                    errors.append(f"{league}: {type(exc).__name__}: {exc}")
    except Exception as exc:
        errors.append(f"UnderstatClient: {type(exc).__name__}: {exc}")

    ok_leagues = sum(
        1 for v in leagues_info.values() if isinstance(v, dict) and v.get("total_matches", 0) > 0
    )
    return ProbeResult(
        source="Understat (understatAPI)",
        status="ok" if ok_leagues == len(LEAGUES) and not errors else "failed",
        checked_at_utc=now,
        summary=(
            f"{ok_leagues}/{len(LEAGUES)} leagues returned 2026/27 matches; {len(errors)} errors."
        ),
        leagues_2026_27=leagues_info,
        fields_observed=sorted(fields),
        sample_files=sample_files,
        rate_limit_notes="Polite scraping: >= 1.5s delay between requests.",
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
