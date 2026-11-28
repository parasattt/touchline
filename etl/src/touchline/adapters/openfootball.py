"""Adapter E: openfootball/football.json (CC0 public-domain schedule fallback)."""

from __future__ import annotations

import logging
import re
from typing import Any

from touchline.adapters.base import CachedHttpClient, RawClubMeta, RawFixture
from touchline.config import COMPETITIONS_BY_ID, CURRENT_SEASON, Settings

logger = logging.getLogger(__name__)
RAW_BASE = "https://raw.githubusercontent.com/openfootball/football.json/master"


def parse_matchweek_from_round(round_str: str | None) -> int | None:
    if not round_str:
        return None
    m = re.search(r"(\d+)", round_str)
    return int(m.group(1)) if m else None


def parse_openfootball_payload(
    payload: dict[str, Any], *, competition_id: str, competition_type: str, season_id: str
) -> list[RawFixture]:
    """Parse openfootball JSON safely handling both dict and list score shapes."""
    fixtures: list[RawFixture] = []
    for idx, m in enumerate(payload.get("matches") or []):
        if not isinstance(m, dict):
            continue
        date_str = str(m.get("date") or "").strip()
        home = str(m.get("team1") or "").strip()
        away = str(m.get("team2") or "").strip()
        if not date_str or not home or not away:
            continue
        time_str = str(m.get("time") or "").strip()
        kickoff = (
            f"{date_str}T{time_str}:00Z"
            if len(time_str) == 5 and ":" in time_str
            else f"{date_str}T00:00:00Z"
        )

        # Handle schema quirk caught in Phase 0: unscored entries may carry "score": [0, 0] (list)
        score = m.get("score")
        h_goals: int | None = None
        a_goals: int | None = None
        ht_h: int | None = None
        ht_a: int | None = None
        status = "SCHEDULED"
        if isinstance(score, dict):
            ft = score.get("ft")
            ht = score.get("ht")
            if isinstance(ft, list) and len(ft) == 2 and all(isinstance(x, int) for x in ft):
                h_goals, a_goals = ft[0], ft[1]
                status = "FINISHED"
            if isinstance(ht, list) and len(ht) == 2 and all(isinstance(x, int) for x in ht):
                ht_h, ht_a = ht[0], ht[1]

        fixtures.append(
            RawFixture(
                source="openfootball",
                source_match_id=f"{competition_id}:{season_id}:{idx}",
                competition_id=competition_id,
                competition_type=competition_type,
                season_id=season_id,
                matchweek=parse_matchweek_from_round(m.get("round")),
                kickoff_utc=kickoff,
                match_date=date_str,
                status=status,
                home_team=home,
                away_team=away,
                home_goals=h_goals,
                away_goals=a_goals,
                ht_home_goals=ht_h,
                ht_away_goals=ht_a,
            )
        )
    return fixtures


class OpenFootballAdapter:
    """CC0 schedule fallback adapter (note: 2026/27 scores stale after 2026-09-20)."""

    source_name = "openfootball"

    def __init__(self, settings: Settings) -> None:
        self._http = CachedHttpClient(
            cache_dir=settings.raw_cache_dir,
            source_name=self.source_name,
            user_agent=settings.user_agent,
            min_interval_seconds=0.2,
        )

    def close(self) -> None:
        self._http.close()

    def fetch_clubs(self, competition_id: str, season_id: str) -> list[RawClubMeta]:
        fixtures = self.fetch_fixtures(competition_id, season_id)
        names = sorted({f.home_team for f in fixtures} | {f.away_team for f in fixtures})
        return [
            RawClubMeta(
                source=self.source_name,
                source_club_id=name,
                name=name,
                short_name=None,
                tla=None,
                competition_id=competition_id,
            )
            for name in names
        ]

    def fetch_fixtures(self, competition_id: str, season_id: str) -> list[RawFixture]:
        comp = COMPETITIONS_BY_ID[competition_id]
        if not comp.openfootball_file:
            return []
        url = f"{RAW_BASE}/{season_id}/{comp.openfootball_file}"
        ttl = 3600.0 * 24 if season_id == CURRENT_SEASON else None
        data = self._http.get_json(
            url,
            cache_key=f"{season_id}_{comp.openfootball_file}",
            ttl_seconds=ttl,
        )
        if not isinstance(data, dict):
            return []
        return parse_openfootball_payload(
            data,
            competition_id=comp.competition_id,
            competition_type=comp.competition_type,
            season_id=season_id,
        )
