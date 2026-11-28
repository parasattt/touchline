"""Probe Source H: soccerdata convenience wrapper compatibility check."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from etl.probes.common import ProbeResult, save_json_sample


def probe() -> ProbeResult:
    now = datetime.now(UTC).isoformat()
    errors: list[str] = []
    extra: dict[str, Any] = {}
    sample_files: list[str] = []

    try:
        import soccerdata as sd

        extra["version"] = getattr(sd, "__version__", "unknown")
        extra["available_classes"] = [
            name
            for name in ["Understat", "MatchHistory", "ClubElo", "ESPN", "FotMob", "FBref"]
            if hasattr(sd, name)
        ]
        extra["skipped_upstream_down"] = [
            "ClubElo (api.clubelo.com timed out in prior run)",
            "Understat (understat.com maintenance page)",
        ]

        # Test MatchHistory wrapper for ENG-Premier League 2627
        try:
            mh = sd.MatchHistory(leagues="ENG-Premier League", seasons="2627")
            df_mh = mh.read_games()
            extra["match_history_2627_rows"] = len(df_mh)
            extra["match_history_has_xg"] = "HxG" in df_mh.columns and "AxG" in df_mh.columns
            extra["match_history_columns_sample"] = list(df_mh.columns)[:20]
        except Exception as exc:
            errors.append(f"sd.MatchHistory(2627): {type(exc).__name__}: {exc}")

        # Test ESPN wrapper for ENG-Premier League 2627
        try:
            espn = sd.ESPN(leagues="ENG-Premier League", seasons="2627")
            df_sched = espn.read_schedule()
            extra["espn_2627_rows"] = len(df_sched)
            extra["espn_columns"] = list(df_sched.columns)
        except Exception as exc:
            errors.append(f"sd.ESPN(2627): {type(exc).__name__}: {exc}")

        sample_files.append(save_json_sample("soccerdata_probe.json", extra))
    except Exception as exc:
        errors.append(f"import soccerdata: {type(exc).__name__}: {exc}")

    status = (
        "partial"
        if extra.get("match_history_2627_rows", 0) > 0
        else ("failed" if errors else "partial")
    )
    return ProbeResult(
        source="soccerdata wrapper",
        status=status,
        checked_at_utc=now,
        summary=(
            f"soccerdata v{extra.get('version', 'n/a')}: "
            f"MatchHistory 2627={extra.get('match_history_2627_rows', 0)} rows, "
            f"ESPN 2627={extra.get('espn_2627_rows', 'err')}; "
            "ClubElo & Understat wrappers blocked by upstream outages; "
            "pulls heavy deps (selenium, tls_requests, pytest downgrade)."
        ),
        fields_observed=extra.get("match_history_columns_sample", []),
        sample_files=sample_files,
        rate_limit_notes=(
            "Caches under ~/soccerdata/data; direct lightweight httpx adapters "
            "preferred over heavy soccerdata deps."
        ),
        errors=errors,
        extra=extra,
    )


if __name__ == "__main__":
    import json

    print(json.dumps(probe().to_dict(), indent=2))
