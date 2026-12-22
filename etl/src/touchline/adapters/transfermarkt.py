"""Adapter F: dcaribou/transfermarkt-datasets (historical <=2025/26 coaches & club metadata)."""

from __future__ import annotations

import csv
import gzip
import io
import logging
from dataclasses import dataclass

from touchline.adapters.base import CachedHttpClient
from touchline.config import COMPETITIONS_BY_ID, Settings

logger = logging.getLogger(__name__)
CDN_BASE = "https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data"


@dataclass(frozen=True)
class HistoricalCoachRecord:
    competition_id: str
    club_name: str
    coach_name: str
    last_seen_date: str
    first_seen_date: str


class TransfermarktHistoricalAdapter:
    """Reads cached Transfermarkt R2 CDN CSVs for historical <=2025/26 coaches (not 2026/27)."""

    source_name = "transfermarkt"

    def __init__(self, settings: Settings) -> None:
        self._http = CachedHttpClient(
            cache_dir=settings.raw_cache_dir,
            source_name=self.source_name,
            user_agent=settings.user_agent,
            min_interval_seconds=0.5,
            timeout=45.0,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_latest_historical_coaches(self) -> list[HistoricalCoachRecord]:
        """Extract each club's latest known manager from games.csv.gz (up to May 2026)."""
        raw = self._http.get_bytes(
            f"{CDN_BASE}/games.csv.gz",
            cache_key="games_csv_gz",
            ext="csv.gz",
            ttl_seconds=3600.0 * 24 * 7,
        )
        if raw is None:
            logger.warning("[transfermarkt] Could not download games.csv.gz")
            return []
        tm_to_comp = {
            c.transfermarkt_id: c.competition_id
            for c in COMPETITIONS_BY_ID.values()
            if c.transfermarkt_id and c.competition_type == "league"
        }
        text = gzip.decompress(raw).decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        # Track (comp_id, club_name) -> latest (date, coach) and start date of continuous spell
        history: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for row in reader:
            cid = tm_to_comp.get(row.get("competition_id") or "")
            if not cid:
                continue
            dt = (row.get("date") or "").strip()
            if not dt or dt < "2023-07-01":
                continue
            for club_col, mgr_col in (
                ("home_club_name", "home_club_manager_name"),
                ("away_club_name", "away_club_manager_name"),
            ):
                cname = (row.get(club_col) or "").strip()
                mname = (row.get(mgr_col) or "").strip()
                if cname and mname:
                    history.setdefault((cid, cname), []).append((dt, mname))

        raw_records: list[HistoricalCoachRecord] = []
        for (cid, cname), pairs in history.items():
            pairs.sort(key=lambda x: x[0])
            last_date, latest_mgr = pairs[-1]
            # Only consider clubs actively coached in the 2025/26 top-flight window;
            # prevents relegated 2023/24 or 2024/25 clubs (e.g. Frosinone, Venezia)
            # from masquerading as active 2026/27 managers.
            if last_date < "2026-01-01":
                continue
            # Walk backward to find continuous tenure start within window
            first_date = last_date
            for dt, mgr in reversed(pairs):
                if mgr == latest_mgr:
                    first_date = dt
                else:
                    break
            raw_records.append(
                HistoricalCoachRecord(
                    competition_id=cid,
                    club_name=cname,
                    coach_name=latest_mgr,
                    last_seen_date=last_date,
                    first_seen_date=first_date,
                )
            )

        # Deduplicate managers who moved across clubs: keep ONLY their most recent club
        by_manager: dict[str, HistoricalCoachRecord] = {}
        for rec in raw_records:
            key = " ".join(rec.coach_name.lower().split())
            prev = by_manager.get(key)
            if prev is None or (rec.last_seen_date, rec.first_seen_date) > (
                prev.last_seen_date,
                prev.first_seen_date,
            ):
                by_manager[key] = rec
        return sorted(by_manager.values(), key=lambda r: (r.competition_id, r.club_name))
