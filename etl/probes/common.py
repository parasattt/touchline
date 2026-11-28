"""Shared utilities for Phase 0 data-source reconnaissance probes."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
SAMPLES_DIR = REPO_ROOT / "data" / "samples"
load_dotenv(REPO_ROOT / ".env")

USER_AGENT = os.getenv(
    "ETL_USER_AGENT",
    "TouchlineFootballAnalytics/0.1 (+https://github.com/parasattt/touchline)",
)


@dataclass
class ProbeResult:
    source: str
    status: str  # "ok" | "partial" | "auth_required" | "failed"
    checked_at_utc: str
    summary: str
    leagues_2026_27: dict[str, Any] = field(default_factory=dict)
    fields_observed: list[str] = field(default_factory=list)
    sample_files: list[str] = field(default_factory=list)
    rate_limit_notes: str = ""
    errors: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def make_client(timeout: float = 25.0, headers: dict[str, str] | None = None) -> httpx.Client:
    merged = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"}
    if headers:
        merged.update(headers)
    return httpx.Client(timeout=timeout, headers=merged, follow_redirects=True)


def save_json_sample(filename: str, payload: Any) -> str:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    path = SAMPLES_DIR / filename
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(path.relative_to(REPO_ROOT))


def save_text_sample(filename: str, text: str) -> str:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    path = SAMPLES_DIR / filename
    path.write_text(text, encoding="utf-8")
    return str(path.relative_to(REPO_ROOT))
