"""Probe Source F: dcaribou/transfermarkt-datasets."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, make_client, save_json_sample, save_text_sample

GH_REPO = "https://api.github.com/repos/dcaribou/transfermarkt-datasets"
CDN_BASE = "https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data"
TARGET_COMPS = {
    "GB1": "EPL",
    "ES1": "La_Liga",
    "L1": "Bundesliga",
    "IT1": "Serie_A",
    "FR1": "Ligue_1",
}


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    errors: list[str] = []
    sample_files: list[str] = []
    leagues_info: dict[str, Any] = {}
    fields: list[str] = []
    extra: dict[str, Any] = {}

    with make_client(timeout=30.0) as client:
        # 1. Inspect GitHub repo metadata & latest releases
        r_repo = client.get(GH_REPO)
        if r_repo.status_code == 200:
            repo_meta = r_repo.json()
            extra["repo_pushed_at"] = repo_meta.get("pushed_at")
            extra["repo_license"] = (repo_meta.get("license") or {}).get("spdx_id")
        else:
            errors.append(f"GitHub repo HTTP {r_repo.status_code}")

        r_rel = client.get(f"{GH_REPO}/releases", params={"per_page": 3})
        if r_rel.status_code == 200:
            releases = r_rel.json()
            extra["recent_releases"] = [
                {
                    "tag": rel.get("tag_name"),
                    "published_at": rel.get("published_at"),
                    "assets": [a.get("name") for a in rel.get("assets", [])],
                }
                for rel in releases
            ]

        # 2. Check official CDN CSVs (documented in transfermarkt-datasets README / data.world / R2)
        # First check README to confirm current canonical download URLs
        r_readme = client.get(
            "https://raw.githubusercontent.com/dcaribou/transfermarkt-datasets/master/README.md"
        )
        cdn_url = CDN_BASE
        if r_readme.status_code == 200:
            import re

            urls = re.findall(r"https://[^\s)\"']+r2\.dev[^\s)\"']*", r_readme.text)
            if urls:
                extra["readme_r2_urls"] = sorted(set(urls))[:5]
            extra["readme_mentions_duckdb"] = "duckdb" in r_readme.text.lower()
            extra["readme_mentions_kaggle"] = "kaggle" in r_readme.text.lower()

        # Try fetching clubs.csv.gz or clubs.csv from R2 CDN
        for candidate in [f"{cdn_url}/clubs.csv.gz", f"{cdn_url}/clubs.csv"]:
            r_clubs = client.get(candidate)
            if r_clubs.status_code == 200:
                import gzip

                raw = (
                    gzip.decompress(r_clubs.content)
                    if candidate.endswith(".gz")
                    else r_clubs.content
                )
                text = raw.decode("utf-8", errors="replace")
                reader = csv.DictReader(io.StringIO(text))
                fields = list(reader.fieldnames or [])
                rows = list(reader)
                extra["clubs_url"] = candidate
                extra["total_clubs"] = len(rows)

                sample_lines = text.splitlines()[:20]
                sample_files.append(
                    save_text_sample(
                        "transfermarkt_clubs_sample.csv", "\n".join(sample_lines) + "\n"
                    )
                )

                for comp_id, league in TARGET_COMPS.items():
                    comp_clubs = [r for r in rows if r.get("domestic_competition_id") == comp_id]
                    recent_clubs = [
                        r for r in comp_clubs if str(r.get("last_season", "")) in {"2026", "2025"}
                    ]
                    leagues_info[league] = {
                        "comp_id": comp_id,
                        "total_clubs_ever": len(comp_clubs),
                        "last_season_2026_count": sum(
                            1 for r in comp_clubs if str(r.get("last_season")) == "2026"
                        ),
                        "last_season_2025_count": sum(
                            1 for r in comp_clubs if str(r.get("last_season")) == "2025"
                        ),
                        "sample_clubs": [r.get("name") for r in recent_clubs[:5]],
                    }
                break
            else:
                extra[f"probe_{candidate.split('/')[-1]}_status"] = r_clubs.status_code

        # Check games.csv.gz header/latest date via streaming or full fetch if reasonable
        r_games_head = client.head(f"{cdn_url}/games.csv.gz")
        extra["games_csv_gz_head"] = {
            "status": r_games_head.status_code,
            "content_length": r_games_head.headers.get("content-length"),
            "last_modified": r_games_head.headers.get("last-modified"),
        }
        # Also check competitions.csv.gz & player_valuations.csv.gz headers
        for fname in [
            "competitions.csv.gz",
            "players.csv.gz",
            "game_lineups.csv.gz",
            "player_valuations.csv.gz",
        ]:
            rh = client.head(f"{cdn_url}/{fname}")
            extra[f"head_{fname}"] = {
                "status": rh.status_code,
                "content_length": rh.headers.get("content-length"),
                "last_modified": rh.headers.get("last-modified"),
            }

        # Check latest game date in games.csv.gz if available and < 20MB
        clen = int(r_games_head.headers.get("content-length") or 0)
        if r_games_head.status_code == 200 and 0 < clen < 25_000_000:
            import gzip

            rg = client.get(f"{cdn_url}/games.csv.gz")
            if rg.status_code == 200:
                gtext = gzip.decompress(rg.content).decode("utf-8", errors="replace")
                greader = csv.DictReader(io.StringIO(gtext))
                extra["games_fields"] = list(greader.fieldnames or [])
                max_date_by_comp: dict[str, str] = {}
                count_2026_by_comp: dict[str, int] = {}
                for row in greader:
                    cid = row.get("competition_id", "")
                    if cid in TARGET_COMPS:
                        dt = row.get("date", "")
                        if dt > max_date_by_comp.get(cid, ""):
                            max_date_by_comp[cid] = dt
                        if row.get("season") == "2026":
                            count_2026_by_comp[cid] = count_2026_by_comp.get(cid, 0) + 1
                extra["games_max_date_by_comp"] = max_date_by_comp
                extra["games_2026_count_by_comp"] = count_2026_by_comp

        sample_files.append(save_json_sample("transfermarkt_meta.json", extra))

    has_2026 = any(v > 0 for v in extra.get("games_2026_count_by_comp", {}).values())
    status = (
        "ok"
        if has_2026
        else ("partial" if leagues_info or extra.get("recent_releases") else "failed")
    )
    return ProbeResult(
        source="transfermarkt-datasets",
        status=status,
        checked_at_utc=now,
        summary=(
            f"Repo pushed_at={extra.get('repo_pushed_at')}; "
            f"2026 games={extra.get('games_2026_count_by_comp', {})}; "
            f"max dates={extra.get('games_max_date_by_comp', {})}."
        ),
        leagues_2026_27=leagues_info,
        fields_observed=fields,
        sample_files=sample_files,
        rate_limit_notes=(
            "Weekly refreshed bulk dataset (R2 CDN / Kaggle); download weekly, cache locally."
        ),
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
