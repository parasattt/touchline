"""Adapter G: API-Football v3 (budget-tracked, graceful degradation when key absent/exhausted)."""

from __future__ import annotations

import logging

from touchline.adapters.base import CachedHttpClient, RawInjury
from touchline.config import COMPETITIONS_BY_ID, Settings, season_to_start_year
from touchline.db.store import TouchlineStore

logger = logging.getLogger(__name__)
BASE_URL = "https://v3.football.api-sports.io"
DAILY_BUDGET_LIMIT = 100
API_FOOTBALL_LEAGUE_IDS = {
    "eng-premier-league": 39,
    "esp-la-liga": 140,
    "ger-bundesliga": 78,
    "ita-serie-a": 135,
    "fra-ligue-1": 61,
}


class ApiFootballAdapter:
    """Lineup/injury adapter enforcing 100 req/day quota with graceful degradation."""

    source_name = "api_football"

    def __init__(self, settings: Settings, store: TouchlineStore) -> None:
        self._has_key = bool(settings.api_football_key)
        self._store = store
        headers = (
            {"x-apisports-key": settings.api_football_key} if settings.api_football_key else {}
        )
        self._http = CachedHttpClient(
            cache_dir=settings.raw_cache_dir,
            source_name=self.source_name,
            user_agent=settings.user_agent,
            min_interval_seconds=1.0,
            headers=headers,
        )

    @property
    def is_configured(self) -> bool:
        return self._has_key

    def close(self) -> None:
        self._http.close()

    def fetch_injuries(self, competition_id: str, season_id: str) -> list[RawInjury]:
        if not self._has_key:
            logger.info("[api_football] API_FOOTBALL_KEY not set; degrading gracefully.")
            return []
        league_num = API_FOOTBALL_LEAGUE_IDS.get(competition_id)
        if league_num is None or competition_id not in COMPETITIONS_BY_ID:
            return []
        if not self._store.check_and_increment_api_budget(self.source_name, DAILY_BUDGET_LIMIT):
            logger.warning(
                "[api_football] Daily request budget (%d) exhausted; degrading gracefully.",
                DAILY_BUDGET_LIMIT,
            )
            return []
        yr = season_to_start_year(season_id)
        payload = self._http.get_json(
            f"{BASE_URL}/injuries",
            params={"league": league_num, "season": yr},
            cache_key=f"injuries_{league_num}_{yr}",
            ttl_seconds=3600.0 * 6,
        )
        if not isinstance(payload, dict):
            return []
        if payload.get("errors"):
            logger.warning(
                "[api_football] Upstream returned errors=%s; degrading gracefully.",
                payload["errors"],
            )
            return []
        out: list[RawInjury] = []
        for idx, item in enumerate(payload.get("response") or []):
            player = item.get("player") or {}
            team = item.get("team") or {}
            p_name = str(player.get("name") or "").strip()
            t_name = str(team.get("name") or "").strip()
            if not p_name or not t_name:
                continue
            reason = str(player.get("reason") or player.get("type") or "Unavailable")
            cat = "suspension" if "suspend" in reason.lower() else "injury"
            out.append(
                RawInjury(
                    source_injury_id=f"af-{league_num}-{yr}-{player.get('id', idx)}",
                    team_name=t_name,
                    player_name=p_name,
                    player_source_id=str(player["id"]) if player.get("id") is not None else None,
                    category=cat,
                    reason=reason,
                    status_flag="confirmed",
                    expected_return=None,
                )
            )
        return out
