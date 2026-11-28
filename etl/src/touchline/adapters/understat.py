"""Dormant ShotDataProvider: Understat (disabled by default + weekly re-probe health check).

Understat.com entered a site-wide outage ('We will come back soon') around 2026-11-02.
This adapter remains disabled by default (ENABLE_UNDERSTAT=false) and provides a polite
weekly `reprobe()` check to detect if/when the upstream service recovers.
"""

from __future__ import annotations

import logging

import httpx

from touchline.adapters.base import ProviderDisabledError, RawShot
from touchline.config import Settings

logger = logging.getLogger(__name__)


class UnderstatShotDataProvider:
    """Disabled-by-default ShotDataProvider with weekly upstream health re-probe."""

    source_name = "understat"

    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.enable_understat
        self._user_agent = settings.user_agent

    def reprobe(self, timeout: float = 12.0) -> tuple[str, str]:
        """Single polite GET to detect whether understat.com has recovered from maintenance."""
        url = "https://understat.com/league/EPL/2026"
        try:
            resp = httpx.get(
                url,
                headers={"User-Agent": self._user_agent},
                timeout=timeout,
                follow_redirects=True,
            )
            if "We will come back soon" in resp.text or "/css/errors.css" in resp.text:
                return "offline_maintenance", "Understat still returning maintenance page."
            if resp.status_code == 200 and "datesData" in resp.text:
                return "online", "Understat league page returned embedded datesData."
            return "degraded", f"Unexpected HTTP {resp.status_code} (len={len(resp.text)})."
        except httpx.HTTPError as exc:
            return "unreachable", f"{type(exc).__name__}: {exc}"

    def fetch_match_shots(self, competition_id: str, source_match_id: str) -> list[RawShot]:
        if not self.enabled:
            raise ProviderDisabledError(
                "UnderstatShotDataProvider is disabled (upstream offline; use reprobe() weekly)."
            )
        logger.warning(
            "[understat] Enabled flag set, but parser remains paused until "
            "upstream recovery is verified."
        )
        return []
