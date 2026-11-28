"""Adapter protocols, canonical ingestion DTOs, and polite cached HTTP client."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import httpx

logger = logging.getLogger(__name__)


class ProviderDisabledError(RuntimeError):
    """Raised when an optional disabled-by-default provider is invoked explicitly."""


@dataclass(frozen=True)
class RawHistoricalMatch:
    source: str
    competition_id: str
    competition_type: str
    season_id: str
    match_date: str  # YYYY-MM-DD
    kickoff_utc: str  # ISO-8601 UTC
    home_team: str
    away_team: str
    home_goals: int | None
    away_goals: int | None
    ht_home_goals: int | None
    ht_away_goals: int | None
    referee: str | None
    home_xg: float | None
    away_xg: float | None
    xg_source: str | None
    home_shots: int | None
    away_shots: int | None
    home_sot: int | None
    away_sot: int | None
    home_corners: int | None
    away_corners: int | None
    home_fouls: int | None
    away_fouls: int | None
    home_yellow: int | None
    away_yellow: int | None
    home_red: int | None
    away_red: int | None
    # Offline calibration odds only (never exported to web)
    avg_home_odds: float | None = None
    avg_draw_odds: float | None = None
    avg_away_odds: float | None = None
    avg_close_home_odds: float | None = None
    avg_close_draw_odds: float | None = None
    avg_close_away_odds: float | None = None
    avg_over25_odds: float | None = None
    avg_under25_odds: float | None = None


@dataclass(frozen=True)
class RawClubMeta:
    source: str
    source_club_id: str
    name: str
    short_name: str | None
    tla: str | None
    competition_id: str
    primary_color: str | None = None
    venue_name: str | None = None
    crest_url: str | None = None
    coach_name: str | None = None
    coach_nationality: str | None = None
    coach_start_date: str | None = None


@dataclass(frozen=True)
class RawFixture:
    source: str
    source_match_id: str
    competition_id: str
    competition_type: str
    season_id: str
    matchweek: int | None
    kickoff_utc: str
    match_date: str
    status: str  # SCHEDULED | TIMED | IN_PLAY | FINISHED | POSTPONED | CANCELLED
    home_team: str
    away_team: str
    home_team_source_id: str | None = None
    away_team_source_id: str | None = None
    home_goals: int | None = None
    away_goals: int | None = None
    ht_home_goals: int | None = None
    ht_away_goals: int | None = None
    venue: str | None = None
    referee: str | None = None


@dataclass(frozen=True)
class RawAppearance:
    source_player_id: str
    player_name: str
    team_name: str
    team_source_id: str | None
    is_home: bool
    position: str | None
    jersey_number: int | None
    formation_place: int | None
    started: bool
    in_squad: bool
    minute_in: int | None
    minute_out: int | None
    minutes_played: int
    goals: int = 0
    assists: int = 0
    shots: int = 0
    shots_on_target: int = 0
    yellow_cards: int = 0
    red_cards: int = 0
    fouls_committed: int = 0
    fouls_suffered: int = 0
    saves: int = 0
    goals_conceded: int = 0


@dataclass(frozen=True)
class RawMatchEvent:
    source_event_id: str
    minute: int
    minute_added: int
    event_type: str  # goal | penalty_goal | own_goal | yellow_card | red_card | substitution
    team_name: str | None
    player_name: str | None
    player_source_id: str | None
    related_player_name: str | None
    related_player_source_id: str | None
    detail: str | None


@dataclass(frozen=True)
class RawTeamBoxscore:
    is_home: bool
    team_name: str
    shots: int | None = None
    shots_on_target: int | None = None
    possession_pct: float | None = None
    passes_total: int | None = None
    passes_accurate: int | None = None
    corners: int | None = None
    fouls: int | None = None
    yellow_cards: int | None = None
    red_cards: int | None = None
    tackles: int | None = None
    interceptions: int | None = None
    clearances: int | None = None
    saves: int | None = None


@dataclass(frozen=True)
class RawMatchDetail:
    source: str
    source_match_id: str
    venue: str | None
    referee: str | None
    home_formation: str | None
    away_formation: str | None
    lineup_status: str  # confirmed | probable | unavailable
    boxscores: list[RawTeamBoxscore] = field(default_factory=list)
    appearances: list[RawAppearance] = field(default_factory=list)
    events: list[RawMatchEvent] = field(default_factory=list)


@dataclass(frozen=True)
class RawShot:
    source_shot_id: str
    minute: int
    minute_added: int
    team_name: str
    player_name: str | None
    player_source_id: str | None
    xg: float | None
    xg_source: str
    situation: str | None
    body_part: str | None
    result: str | None
    x: float | None
    y: float | None
    score_state: str | None = None


@dataclass(frozen=True)
class RawInjury:
    source_injury_id: str
    team_name: str
    player_name: str
    player_source_id: str | None
    category: str
    reason: str
    status_flag: str  # confirmed | estimated
    expected_return: str | None


class HistoricalResultsSource(Protocol):
    source_name: str

    def fetch_season_matches(
        self, competition_id: str, season_id: str
    ) -> list[RawHistoricalMatch]: ...


class FixtureSource(Protocol):
    source_name: str

    def fetch_clubs(self, competition_id: str, season_id: str) -> list[RawClubMeta]: ...

    def fetch_fixtures(self, competition_id: str, season_id: str) -> list[RawFixture]: ...


class MatchDetailSource(Protocol):
    source_name: str

    def fetch_match_detail(
        self, competition_id: str, source_match_id: str, *, is_completed: bool
    ) -> RawMatchDetail | None: ...


class ShotDataProvider(Protocol):
    source_name: str
    enabled: bool

    def fetch_match_shots(self, competition_id: str, source_match_id: str) -> list[RawShot]: ...


class LineupInjurySource(Protocol):
    source_name: str

    def fetch_injuries(self, competition_id: str, season_id: str) -> list[RawInjury]: ...


class CachedHttpClient:
    """Polite disk-caching HTTP client with rate limiting and exponential backoff."""

    def __init__(
        self,
        *,
        cache_dir: Path,
        source_name: str,
        user_agent: str,
        min_interval_seconds: float = 0.25,
        timeout: float = 25.0,
        max_retries: int = 3,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.cache_dir = cache_dir / source_name
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.source_name = source_name
        self.min_interval_seconds = min_interval_seconds
        self.max_retries = max_retries
        self._lock = threading.Lock()
        self._last_request_ts = 0.0

        req_headers = {"User-Agent": user_agent, "Accept": "application/json, text/plain, */*"}
        if headers:
            req_headers.update(headers)
        self._client = httpx.Client(
            timeout=timeout,
            headers=req_headers,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=6),
        )

    def close(self) -> None:
        self._client.close()

    def _cache_path(self, cache_key: str, ext: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in cache_key)
        if len(safe) > 120:
            digest = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:16]
            safe = f"{safe[:80]}_{digest}"
        return self.cache_dir / f"{safe}.{ext}"

    def _throttle(self) -> None:
        if self.min_interval_seconds <= 0:
            return
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_request_ts
            if elapsed < self.min_interval_seconds:
                time.sleep(self.min_interval_seconds - elapsed)
            self._last_request_ts = time.monotonic()

    def get_bytes(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        cache_key: str,
        ext: str = "bin",
        ttl_seconds: float | None = None,
    ) -> bytes | None:
        """Fetch URL bytes using disk cache and exponential backoff. Returns None on 404."""
        path = self._cache_path(cache_key, ext)
        if path.exists():
            if ttl_seconds is None:
                return path.read_bytes()
            age = time.time() - path.stat().st_mtime
            if age <= ttl_seconds:
                return path.read_bytes()

        backoff = 1.0
        for attempt in range(1, self.max_retries + 1):
            self._throttle()
            try:
                resp = self._client.get(url, params=params)
                if resp.status_code == 200:
                    path.write_bytes(resp.content)
                    return resp.content
                if resp.status_code == 404:
                    return None
                if resp.status_code in {429, 500, 502, 503, 504}:
                    retry_after = resp.headers.get("Retry-After")
                    sleep_s = (
                        float(retry_after) if retry_after and retry_after.isdigit() else backoff
                    )
                    logger.warning(
                        "[%s] HTTP %d on %s (attempt %d/%d); retrying in %.1fs",
                        self.source_name,
                        resp.status_code,
                        url,
                        attempt,
                        self.max_retries,
                        sleep_s,
                    )
                    time.sleep(min(sleep_s, 30.0))
                    backoff *= 2.0
                    continue
                logger.warning(
                    "[%s] Non-retryable HTTP %d on %s", self.source_name, resp.status_code, url
                )
                return None
            except httpx.HTTPError as exc:
                logger.warning(
                    "[%s] Network error (%s) on %s (attempt %d/%d)",
                    self.source_name,
                    type(exc).__name__,
                    url,
                    attempt,
                    self.max_retries,
                )
                if attempt < self.max_retries:
                    time.sleep(min(backoff, 20.0))
                    backoff *= 2.0
        return None

    def get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        cache_key: str,
        ttl_seconds: float | None = None,
    ) -> Any:
        raw = self.get_bytes(
            url, params=params, cache_key=cache_key, ext="json", ttl_seconds=ttl_seconds
        )
        if raw is None:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            logger.warning(
                "[%s] Invalid JSON for cache_key=%s: %s", self.source_name, cache_key, exc
            )
            return None
