"""Adapter C: football-data.co.uk CSVs (Tier 1 + Tier 2 history, 2026/27 HxG/AxG, offline odds)."""

from __future__ import annotations

import csv
import io
import logging
from datetime import datetime

from touchline.adapters.base import CachedHttpClient, RawHistoricalMatch
from touchline.config import (
    COMPETITIONS_BY_ID,
    CURRENT_SEASON,
    Settings,
    season_to_fdcu_code,
)

logger = logging.getLogger(__name__)
BASE_URL = "https://www.football-data.co.uk/mmz4281"


def _parse_int(val: str | None) -> int | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _parse_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_date_and_kickoff(date_str: str, time_str: str | None) -> tuple[str, str] | None:
    raw = date_str.strip()
    if not raw:
        return None
    dt: datetime | None = None
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            dt = datetime.strptime(raw, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        return None
    date_iso = dt.strftime("%Y-%m-%d")
    t = (time_str or "").strip()
    if t and len(t) == 5 and ":" in t:
        return date_iso, f"{date_iso}T{t}:00Z"
    return date_iso, f"{date_iso}T00:00:00Z"


def parse_fdcu_csv(
    csv_text: str,
    *,
    competition_id: str,
    competition_type: str,
    season_id: str,
) -> list[RawHistoricalMatch]:
    """Parse raw football-data.co.uk CSV text into typed RawHistoricalMatch rows."""
    reader = csv.DictReader(io.StringIO(csv_text))
    matches: list[RawHistoricalMatch] = []
    skipped = 0
    for row in reader:
        home = (row.get("HomeTeam") or "").strip()
        away = (row.get("AwayTeam") or "").strip()
        date_raw = (row.get("Date") or "").strip()
        if not home or not away or not date_raw:
            continue
        parsed_dt = _parse_date_and_kickoff(date_raw, row.get("Time"))
        if parsed_dt is None:
            skipped += 1
            logger.warning(
                "[football_data_co_uk] Unparseable date %r in %s %s (%s vs %s)",
                date_raw,
                competition_id,
                season_id,
                home,
                away,
            )
            continue
        match_date, kickoff_utc = parsed_dt
        h_xg = _parse_float(row.get("HxG"))
        a_xg = _parse_float(row.get("AxG"))
        xg_source = "football_data_co_uk" if (h_xg is not None or a_xg is not None) else None

        # Offline odds: prefer market averages (AvgH/AvgD/AvgA), fallback to BbAv / B365
        avg_h = _parse_float(row.get("AvgH") or row.get("BbAvH") or row.get("B365H"))
        avg_d = _parse_float(row.get("AvgD") or row.get("BbAvD") or row.get("B365D"))
        avg_a = _parse_float(row.get("AvgA") or row.get("BbAvA") or row.get("B365A"))
        avg_ch = _parse_float(row.get("AvgCH") or row.get("B365CH"))
        avg_cd = _parse_float(row.get("AvgCD") or row.get("B365CD"))
        avg_ca = _parse_float(row.get("AvgCA") or row.get("B365CA"))
        avg_o25 = _parse_float(row.get("Avg>2.5") or row.get("BbAv>2.5") or row.get("B365>2.5"))
        avg_u25 = _parse_float(row.get("Avg<2.5") or row.get("BbAv<2.5") or row.get("B365<2.5"))

        matches.append(
            RawHistoricalMatch(
                source="football_data_co_uk",
                competition_id=competition_id,
                competition_type=competition_type,
                season_id=season_id,
                match_date=match_date,
                kickoff_utc=kickoff_utc,
                home_team=home,
                away_team=away,
                home_goals=_parse_int(row.get("FTHG")),
                away_goals=_parse_int(row.get("FTAG")),
                ht_home_goals=_parse_int(row.get("HTHG")),
                ht_away_goals=_parse_int(row.get("HTAG")),
                referee=(row.get("Referee") or "").strip() or None,
                home_xg=h_xg,
                away_xg=a_xg,
                xg_source=xg_source,
                home_shots=_parse_int(row.get("HS")),
                away_shots=_parse_int(row.get("AS")),
                home_sot=_parse_int(row.get("HST")),
                away_sot=_parse_int(row.get("AST")),
                home_corners=_parse_int(row.get("HC")),
                away_corners=_parse_int(row.get("AC")),
                home_fouls=_parse_int(row.get("HF")),
                away_fouls=_parse_int(row.get("AF")),
                home_yellow=_parse_int(row.get("HY")),
                away_yellow=_parse_int(row.get("AY")),
                home_red=_parse_int(row.get("HR")),
                away_red=_parse_int(row.get("AR")),
                avg_home_odds=avg_h,
                avg_draw_odds=avg_d,
                avg_away_odds=avg_a,
                avg_close_home_odds=avg_ch,
                avg_close_draw_odds=avg_cd,
                avg_close_away_odds=avg_ca,
                avg_over25_odds=avg_o25,
                avg_under25_odds=avg_u25,
            )
        )
    if skipped:
        logger.warning(
            "[football_data_co_uk] Skipped %d rows with invalid dates in %s %s",
            skipped,
            competition_id,
            season_id,
        )
    return matches


class FootballDataCoUkAdapter:
    """Adapter for historical & current season CSVs from football-data.co.uk."""

    source_name = "football_data_co_uk"

    def __init__(self, settings: Settings) -> None:
        self._http = CachedHttpClient(
            cache_dir=settings.raw_cache_dir,
            source_name=self.source_name,
            user_agent=settings.user_agent,
            min_interval_seconds=0.35,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_season_matches(self, competition_id: str, season_id: str) -> list[RawHistoricalMatch]:
        comp = COMPETITIONS_BY_ID[competition_id]
        s_code = season_to_fdcu_code(season_id)
        div = comp.football_data_co_uk_code
        url = f"{BASE_URL}/{s_code}/{div}.csv"
        ttl = 3600.0 * 6 if season_id == CURRENT_SEASON else None
        raw = self._http.get_bytes(url, cache_key=f"{s_code}_{div}", ext="csv", ttl_seconds=ttl)
        if raw is None:
            logger.warning(
                "[football_data_co_uk] Missing CSV for %s %s (%s)", competition_id, season_id, url
            )
            return []
        text = raw.decode("utf-8-sig", errors="replace")
        return parse_fdcu_csv(
            text,
            competition_id=comp.competition_id,
            competition_type=comp.competition_type,
            season_id=season_id,
        )
