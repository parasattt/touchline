"""Adapter A: football-data.org v4 (official fixtures, standings, clubs, coaches; 6.2s throttle)."""

from __future__ import annotations

import logging
from typing import Any

from touchline.adapters.base import CachedHttpClient, RawClubMeta, RawFixture
from touchline.config import COMPETITIONS_BY_ID, CURRENT_SEASON, Settings, season_to_start_year

logger = logging.getLogger(__name__)
BASE_URL = "https://api.football-data.org/v4"

STATUS_MAP = {
    "SCHEDULED": "SCHEDULED",
    "TIMED": "TIMED",
    "IN_PLAY": "IN_PLAY",
    "PAUSED": "IN_PLAY",
    "FINISHED": "FINISHED",
    "POSTPONED": "POSTPONED",
    "SUSPENDED": "POSTPONED",
    "CANCELLED": "CANCELLED",
    "AWARDED": "FINISHED",
}


class FootballDataOrgAdapter:
    """Polite v4 adapter with strict 6.2s throttle and secret-safe auth handling."""

    source_name = "football_data_org"

    def __init__(self, settings: Settings) -> None:
        self._has_key = bool(settings.football_data_org_key)
        headers = (
            {"X-Auth-Token": settings.football_data_org_key}
            if settings.football_data_org_key
            else {}
        )
        self._http = CachedHttpClient(
            cache_dir=settings.raw_cache_dir,
            source_name=self.source_name,
            user_agent=settings.user_agent,
            min_interval_seconds=6.2,
            headers=headers,
        )

    @property
    def is_configured(self) -> bool:
        return self._has_key

    def close(self) -> None:
        self._http.close()

    def fetch_clubs(self, competition_id: str, season_id: str) -> list[RawClubMeta]:
        if not self._has_key:
            logger.info("[football_data_org] FOOTBALL_DATA_ORG_KEY not set; skipping fetch_clubs.")
            return []
        comp = COMPETITIONS_BY_ID[competition_id]
        if not comp.football_data_org_code:
            return []
        yr = season_to_start_year(season_id)
        ttl = 3600.0 * 12 if season_id == CURRENT_SEASON else None
        data = self._http.get_json(
            f"{BASE_URL}/competitions/{comp.football_data_org_code}/teams",
            params={"season": yr},
            cache_key=f"teams_{comp.football_data_org_code}_{yr}",
            ttl_seconds=ttl,
        )
        if not isinstance(data, dict):
            return []
        clubs: list[RawClubMeta] = []
        for t in data.get("teams", []):
            coach: dict[str, Any] = t.get("coach") or {}
            contract: dict[str, Any] = coach.get("contract") or {}
            start_raw = contract.get("start")
            start_date = (
                f"{start_raw}-01"
                if isinstance(start_raw, str) and len(start_raw) == 7
                else start_raw
            )
            clubs.append(
                RawClubMeta(
                    source=self.source_name,
                    source_club_id=str(t["id"]),
                    name=str(t.get("name", "")),
                    short_name=t.get("shortName"),
                    tla=t.get("tla"),
                    competition_id=competition_id,
                    venue_name=t.get("venue"),
                    crest_url=t.get("crest"),
                    coach_name=coach.get("name"),
                    coach_nationality=coach.get("nationality"),
                    coach_start_date=start_date if isinstance(start_date, str) else None,
                )
            )
        return clubs

    def fetch_fixtures(self, competition_id: str, season_id: str) -> list[RawFixture]:
        if not self._has_key:
            logger.info(
                "[football_data_org] FOOTBALL_DATA_ORG_KEY not set; skipping fetch_fixtures."
            )
            return []
        comp = COMPETITIONS_BY_ID[competition_id]
        if not comp.football_data_org_code:
            return []
        yr = season_to_start_year(season_id)
        ttl = 900.0 if season_id == CURRENT_SEASON else None
        data = self._http.get_json(
            f"{BASE_URL}/competitions/{comp.football_data_org_code}/matches",
            params={"season": yr},
            cache_key=f"matches_{comp.football_data_org_code}_{yr}",
            ttl_seconds=ttl,
        )
        if not isinstance(data, dict):
            return []
        fixtures: list[RawFixture] = []
        for m in data.get("matches", []):
            utc_date = str(m.get("utcDate") or "")
            if len(utc_date) < 10:
                continue
            score = m.get("score") or {}
            ft = score.get("fullTime") or {}
            ht = score.get("halfTime") or {}
            refs = m.get("referees") or []
            main_ref = next((r.get("name") for r in refs if r.get("type") == "REFEREE"), None)
            if main_ref is None and refs:
                main_ref = refs[0].get("name")
            home = m.get("homeTeam") or {}
            away = m.get("awayTeam") or {}
            fixtures.append(
                RawFixture(
                    source=self.source_name,
                    source_match_id=str(m["id"]),
                    competition_id=competition_id,
                    competition_type=comp.competition_type,
                    season_id=season_id,
                    matchweek=m.get("matchday"),
                    kickoff_utc=utc_date,
                    match_date=utc_date[:10],
                    status=STATUS_MAP.get(str(m.get("status", "")), "SCHEDULED"),
                    home_team=str(home.get("name") or ""),
                    away_team=str(away.get("name") or ""),
                    home_team_source_id=str(home["id"]) if home.get("id") is not None else None,
                    away_team_source_id=str(away["id"]) if away.get("id") is not None else None,
                    home_goals=ft.get("home"),
                    away_goals=ft.get("away"),
                    ht_home_goals=ht.get("home"),
                    ht_away_goals=ht.get("away"),
                    venue=m.get("venue"),
                    referee=main_ref,
                )
            )
        return fixtures
