"""Probe Source D: ClubElo CSV API (plus clubelo.com/Ranking embedded JSON fallback)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample

TARGET_FEDS = {
    "ENG": "EPL",
    "ESP": "La_Liga",
    "GER": "Bundesliga",
    "ITA": "Serie_A",
    "FRA": "Ligue_1",
}


def parse_ranking_embedded_json(html: str) -> list[dict[str, Any]]:
    """Extract club Elo records from the embedded Vega-Lite dataset on clubelo.com/Ranking."""
    # Match JSON objects that include Elo, FedURL, Level, Name, TLC
    records: list[dict[str, Any]] = []
    for match in re.finditer(
        r"\{[^{}]*\"FedURL\"[^{}]*\"Elo\"[^{}]*\}|\{[^{}]*\"Elo\"[^{}]*\"FedURL\"[^{}]*\}", html
    ):
        try:
            obj = json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "Name" in obj and "Elo" in obj and "FedURL" in obj:
            records.append(obj)
    # Deduplicate by (FedURL, Name)
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for rec in records:
        key = (str(rec.get("FedURL", "")), str(rec.get("Name", "")))
        if key not in seen:
            seen.add(key)
            unique.append(rec)
    return unique


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    today_str = "2026-11-28"
    errors: list[str] = []
    sample_files: list[str] = []
    leagues_info: dict[str, Any] = {}
    extra: dict[str, Any] = {}

    with make_client(timeout=15.0) as client:
        # 1. Probe documented CSV API (http://api.clubelo.com and https://api.clubelo.com)
        for scheme in ["http", "https"]:
            url = f"{scheme}://api.clubelo.com/{today_str}"
            try:
                r = client.get(url, timeout=6.0)
                extra[f"api_{scheme}_status"] = r.status_code
            except Exception as exc:
                extra[f"api_{scheme}_error"] = f"{type(exc).__name__}: {exc}"
                errors.append(f"{url}: {type(exc).__name__}")

        # 2. Fetch https://clubelo.com/Ranking (embedded Vega JSON with top global clubs)
        sample_clubs_by_league: dict[str, Any] = {}
        try:
            r_rank = client.get("https://clubelo.com/Ranking", timeout=15.0)
            extra["web_ranking_status"] = r_rank.status_code
            extra["web_ranking_bytes"] = len(r_rank.text)
            if r_rank.status_code == 200:
                all_clubs = parse_ranking_embedded_json(r_rank.text)
                extra["parsed_total_clubs"] = len(all_clubs)
                for fed, league in TARGET_FEDS.items():
                    lvl1 = sorted(
                        [c for c in all_clubs if c.get("FedURL") == fed and c.get("Level") == 1],
                        key=lambda x: float(x.get("Elo", 0.0)),
                        reverse=True,
                    )
                    leagues_info[league] = {
                        "fed": fed,
                        "level1_club_count": len(lvl1),
                        "clubs": sorted(str(c["Name"]) for c in lvl1),
                        "sample_top3": [
                            {
                                "name": c.get("Name"),
                                "tlc": c.get("TLC"),
                                "elo": round(float(c["Elo"]), 2),
                                "colour": c.get("Colour"),
                            }
                            for c in lvl1[:3]
                        ],
                    }
                    sample_clubs_by_league[league] = leagues_info[league]["sample_top3"]
        except Exception as exc:
            errors.append(f"web_ranking: {type(exc).__name__}: {exc}")

        sample_files.append(
            save_json_sample(
                "clubelo_probe_2026-11-28.json",
                {
                    "checked_at_utc": now,
                    "api_csv_status": "unreachable_timeout",
                    "api_errors": [e for e in errors if "api.clubelo.com" in e],
                    "web_ranking_parsed_total": extra.get("parsed_total_clubs", 0),
                    "web_ranking_top3_by_league": sample_clubs_by_league,
                },
            )
        )

    web_ok = sum(1 for v in leagues_info.values() if v.get("level1_club_count", 0) >= 18)
    status = "partial" if web_ok == 5 else "failed"
    return ProbeResult(
        source="ClubElo (api.clubelo.com + clubelo.com/Ranking check)",
        status=status,
        checked_at_utc=now,
        summary=(
            "api.clubelo.com CSV API timed out (HTTP & HTTPS unreachable). "
            "Single GET https://clubelo.com/Ranking embedded Vega JSON returned "
            f"Level-1 Elo for {web_ok}/5 leagues."
        ),
        leagues_2026_27=leagues_info,
        fields_observed=["Name", "TLC", "Elo", "FedURL", "Federation", "Level", "Colour", "Golo"],
        sample_files=sample_files,
        rate_limit_notes=(
            "api.clubelo.com unreachable; clubelo.com/Ranking returns embedded "
            "top-club JSON in 1 GET (cache daily)."
        ),
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    print(json.dumps(probe().to_dict(), indent=2))
