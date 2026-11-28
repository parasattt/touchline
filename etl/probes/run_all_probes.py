"""Run all Phase 0 data-source probes and analyze cross-source entity mismatches."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from etl.probes import (
    probe_api_football,
    probe_clubelo,
    probe_espn,
    probe_football_data_co_uk,
    probe_football_data_org,
    probe_fotmob,
    probe_openfootball,
    probe_soccerdata,
    probe_transfermarkt,
    probe_understat,
)
from etl.probes.common import save_json_sample

LEAGUES = ["EPL", "La_Liga", "Bundesliga", "Serie_A", "Ligue_1"]


def compare_club_names(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compare exact club strings across all working 2026/27 sources."""
    comparisons: dict[str, Any] = {}
    for league in LEAGUES:
        by_source: dict[str, list[str]] = {}
        for src_key in ["football_data_co_uk", "openfootball", "clubelo", "espn", "fotmob"]:
            info = results.get(src_key, {}).get("leagues_2026_27", {}).get(league, {})
            if isinstance(info, dict):
                names = info.get("teams") or info.get("clubs") or []
                if names:
                    by_source[src_key] = sorted(names)

        exact_mismatches: dict[str, dict[str, list[str]]] = {}
        anchor = "openfootball" if "openfootball" in by_source else next(iter(by_source), None)
        if anchor:
            anchor_set = set(by_source[anchor])
            for src, names in by_source.items():
                if src == anchor:
                    continue
                src_set = set(names)
                only_anchor = sorted(anchor_set - src_set)
                only_src = sorted(src_set - anchor_set)
                if only_anchor or only_src:
                    exact_mismatches[f"{anchor}_vs_{src}"] = {
                        f"only_in_{anchor}": only_anchor,
                        f"only_in_{src}": only_src,
                    }

        comparisons[league] = {
            "sources_with_lists": {k: len(v) for k, v in by_source.items()},
            "exact_mismatches": exact_mismatches,
        }
    return comparisons


def main() -> None:
    probes = [
        ("football_data_org", probe_football_data_org.probe),
        ("understat", probe_understat.probe),
        ("football_data_co_uk", probe_football_data_co_uk.probe),
        ("clubelo", probe_clubelo.probe),
        ("openfootball", probe_openfootball.probe),
        ("transfermarkt", probe_transfermarkt.probe),
        ("api_football", probe_api_football.probe),
        ("soccerdata", probe_soccerdata.probe),
        ("espn", probe_espn.probe),
        ("fotmob", probe_fotmob.probe),
    ]

    results: dict[str, dict[str, Any]] = {}
    for key, fn in probes:
        print(f"=== Running probe: {key} ===", flush=True)
        try:
            res = fn().to_dict()
        except Exception as exc:
            res = {
                "source": key,
                "status": "failed",
                "checked_at_utc": datetime.now(UTC).isoformat(),
                "summary": f"Unhandled exception: {type(exc).__name__}: {exc}",
                "errors": [str(exc)],
            }
        results[key] = res
        print(f"  -> status={res['status']} | {res['summary']}", flush=True)

    entity_gaps = compare_club_names(results)
    report = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "results": results,
        "entity_name_comparison": entity_gaps,
    }
    path = save_json_sample("_probe_summary.json", report)
    print(f"\nSaved probe summary to {path}")
    for league, comp in entity_gaps.items():
        print(f"\n[{league}] counts={comp['sources_with_lists']}")
        for pair, diff in comp["exact_mismatches"].items():
            print(f"  {pair}: {len(next(iter(diff.values())))} mismatches")


if __name__ == "__main__":
    main()
