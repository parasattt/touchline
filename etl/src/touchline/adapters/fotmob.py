"""Optional ShotDataProvider: FotMob (DISABLED by default; ENABLE_FOTMOB=false).

For local experiments ONLY. https://www.fotmob.com/robots.txt declares Disallow: /api/* for
User-agent: *, so this provider is strictly opt-in via ENABLE_FOTMOB=true and NEVER required
for the production pipeline or website.
"""

from __future__ import annotations

import logging
from typing import Any

from touchline.adapters.base import CachedHttpClient, ProviderDisabledError, RawShot
from touchline.config import Settings

logger = logging.getLogger(__name__)
BASE_URL = "https://www.fotmob.com/api/data"


def parse_fotmob_shots(payload: dict[str, Any]) -> list[RawShot]:
    content = payload.get("content") or {}
    shotmap = content.get("shotmap") or {}
    general = payload.get("general") or {}
    home_id = str((general.get("homeTeam") or {}).get("id") or "")
    home_name = str((general.get("homeTeam") or {}).get("name") or "")
    away_name = str((general.get("awayTeam") or {}).get("name") or "")

    shots: list[RawShot] = []
    for s in shotmap.get("shots") or []:
        if not isinstance(s, dict):
            continue
        team_name = home_name if str(s.get("teamId") or "") == home_id else away_name
        shots.append(
            RawShot(
                source_shot_id=f"fotmob-{s.get('id')}",
                minute=int(s.get("min") or 0),
                minute_added=int(s.get("minAdded") or 0),
                team_name=team_name,
                player_name=s.get("fullName") or s.get("playerName"),
                player_source_id=str(s["playerId"]) if s.get("playerId") is not None else None,
                xg=float(s["expectedGoals"]) if s.get("expectedGoals") is not None else None,
                xg_source="fotmob",
                situation=s.get("situation"),
                body_part=s.get("shotType"),
                result=s.get("eventType"),
                x=float(s["x"]) if s.get("x") is not None else None,
                y=float(s["y"]) if s.get("y") is not None else None,
            )
        )
    return shots


class FotMobShotDataProvider:
    """Opt-in local-experiments ShotDataProvider implementing ShotDataProvider protocol."""

    source_name = "fotmob"

    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.enable_fotmob
        self._http: CachedHttpClient | None = None
        if self.enabled:
            self._http = CachedHttpClient(
                cache_dir=settings.raw_cache_dir,
                source_name=self.source_name,
                user_agent=settings.user_agent,
                min_interval_seconds=1.5,
            )

    def close(self) -> None:
        if self._http is not None:
            self._http.close()

    def fetch_match_shots(self, competition_id: str, source_match_id: str) -> list[RawShot]:
        if not self.enabled or self._http is None:
            raise ProviderDisabledError(
                "FotMobShotDataProvider is disabled by default "
                "(set ENABLE_FOTMOB=true for local experiments only)."
            )
        payload = self._http.get_json(
            f"{BASE_URL}/matchDetails",
            params={"matchId": source_match_id},
            cache_key=f"match_{competition_id}_{source_match_id}",
            ttl_seconds=None,
        )
        if not isinstance(payload, dict):
            return []
        return parse_fotmob_shots(payload)
