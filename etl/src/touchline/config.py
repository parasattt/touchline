"""Configuration, competition registry, and safe environment loading for Touchline ETL."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = REPO_ROOT / "data"
RAW_CACHE_DIR = DATA_DIR / "raw"
DB_DIR = DATA_DIR / "db"
DEFAULT_DB_PATH = DB_DIR / "touchline.sqlite"
DOCS_DIR = REPO_ROOT / "docs"

# Load local .env if present (never log or echo secret values).
load_dotenv(REPO_ROOT / ".env", override=False)


@dataclass(frozen=True)
class CompetitionConfig:
    """Metadata and external source identifiers for a single competition."""

    competition_id: str  # Canonical internal ID, e.g. "eng-premier-league"
    code: str  # Short code, e.g. "PL"
    name: str
    country: str
    country_code: str  # ISO/FIFA 3-letter federation code
    competition_type: str  # "league" in v1; extensible to "european_cup", "domestic_cup", etc.
    tier: int  # 1 = top flight, 2 = second division (for Elo warm-up & promotion ratings)
    football_data_co_uk_code: str  # E0, SP1, D1, I1, F1, E1, SP2, D2, I2, F2
    football_data_org_code: str | None  # PL, PD, BL1, SA, FL1
    espn_slug: str | None  # eng.1, esp.1, ger.1, ita.1, fra.1
    openfootball_file: str | None  # en.1.json, es.1.json, ...
    fotmob_id: int | None  # 47, 87, 54, 55, 53 (disabled unless ENABLE_FOTMOB=true)
    transfermarkt_id: str | None  # GB1, ES1, L1, IT1, FR1
    understat_slug: str | None  # EPL, La_Liga, Bundesliga, Serie_A, Ligue_1
    yellow_suspension_threshold: int = 5  # League yellow-card accumulation threshold


# Primary v1 competitions (Top 5 European Domestic Leagues — LEAGUE matches only)
TOP5_COMPETITIONS: tuple[CompetitionConfig, ...] = (
    CompetitionConfig(
        competition_id="eng-premier-league",
        code="PL",
        name="Premier League",
        country="England",
        country_code="ENG",
        competition_type="league",
        tier=1,
        football_data_co_uk_code="E0",
        football_data_org_code="PL",
        espn_slug="eng.1",
        openfootball_file="en.1.json",
        fotmob_id=47,
        transfermarkt_id="GB1",
        understat_slug="EPL",
        yellow_suspension_threshold=5,
    ),
    CompetitionConfig(
        competition_id="esp-la-liga",
        code="PD",
        name="La Liga",
        country="Spain",
        country_code="ESP",
        competition_type="league",
        tier=1,
        football_data_co_uk_code="SP1",
        football_data_org_code="PD",
        espn_slug="esp.1",
        openfootball_file="es.1.json",
        fotmob_id=87,
        transfermarkt_id="ES1",
        understat_slug="La_Liga",
        yellow_suspension_threshold=5,
    ),
    CompetitionConfig(
        competition_id="ger-bundesliga",
        code="BL1",
        name="Bundesliga",
        country="Germany",
        country_code="GER",
        competition_type="league",
        tier=1,
        football_data_co_uk_code="D1",
        football_data_org_code="BL1",
        espn_slug="ger.1",
        openfootball_file="de.1.json",
        fotmob_id=54,
        transfermarkt_id="L1",
        understat_slug="Bundesliga",
        yellow_suspension_threshold=5,
    ),
    CompetitionConfig(
        competition_id="ita-serie-a",
        code="SA",
        name="Serie A",
        country="Italy",
        country_code="ITA",
        competition_type="league",
        tier=1,
        football_data_co_uk_code="I1",
        football_data_org_code="SA",
        espn_slug="ita.1",
        openfootball_file="it.1.json",
        fotmob_id=55,
        transfermarkt_id="IT1",
        understat_slug="Serie_A",
        yellow_suspension_threshold=5,
    ),
    CompetitionConfig(
        competition_id="fra-ligue-1",
        code="FL1",
        name="Ligue 1",
        country="France",
        country_code="FRA",
        competition_type="league",
        tier=1,
        football_data_co_uk_code="F1",
        football_data_org_code="FL1",
        espn_slug="fra.1",
        openfootball_file="fr.1.json",
        fotmob_id=53,
        transfermarkt_id="FR1",
        understat_slug="Ligue_1",
        yellow_suspension_threshold=3,
    ),
)

# UEFA European Club Competitions (League Phase + Knockouts via ESPN Public API)
UEFA_COMPETITIONS: tuple[CompetitionConfig, ...] = (
    CompetitionConfig(
        competition_id="uefa-champions-league",
        code="CL",
        name="UEFA Champions League",
        country="Europe",
        country_code="EUR",
        competition_type="european_cup",
        tier=1,
        football_data_co_uk_code="",
        football_data_org_code="CL",
        espn_slug="uefa.champions",
        openfootball_file=None,
        fotmob_id=42,
        transfermarkt_id="CL",
        understat_slug=None,
        yellow_suspension_threshold=3,
    ),
    CompetitionConfig(
        competition_id="uefa-europa-league",
        code="EL",
        name="UEFA Europa League",
        country="Europe",
        country_code="EUR",
        competition_type="european_cup",
        tier=1,
        football_data_co_uk_code="",
        football_data_org_code=None,
        espn_slug="uefa.europa",
        openfootball_file=None,
        fotmob_id=73,
        transfermarkt_id="EL",
        understat_slug=None,
        yellow_suspension_threshold=3,
    ),
    CompetitionConfig(
        competition_id="uefa-conference-league",
        code="ECL",
        name="UEFA Conference League",
        country="Europe",
        country_code="EUR",
        competition_type="european_cup",
        tier=1,
        football_data_co_uk_code="",
        football_data_org_code=None,
        espn_slug="uefa.europa.conf",
        openfootball_file=None,
        fotmob_id=10216,
        transfermarkt_id="UCOL",
        understat_slug=None,
        yellow_suspension_threshold=3,
    ),
)

PRIMARY_COMPETITIONS: tuple[CompetitionConfig, ...] = TOP5_COMPETITIONS + UEFA_COMPETITIONS

# Second divisions included strictly for chronological Club Elo calculation (promoted clubs!)
TIER2_ELO_COMPETITIONS: tuple[CompetitionConfig, ...] = (
    CompetitionConfig(
        competition_id="eng-championship",
        code="E1",
        name="EFL Championship",
        country="England",
        country_code="ENG",
        competition_type="league",
        tier=2,
        football_data_co_uk_code="E1",
        football_data_org_code=None,
        espn_slug=None,
        openfootball_file=None,
        fotmob_id=None,
        transfermarkt_id=None,
        understat_slug=None,
    ),
    CompetitionConfig(
        competition_id="esp-segunda",
        code="SP2",
        name="La Liga 2",
        country="Spain",
        country_code="ESP",
        competition_type="league",
        tier=2,
        football_data_co_uk_code="SP2",
        football_data_org_code=None,
        espn_slug=None,
        openfootball_file=None,
        fotmob_id=None,
        transfermarkt_id=None,
        understat_slug=None,
    ),
    CompetitionConfig(
        competition_id="ger-2-bundesliga",
        code="D2",
        name="2. Bundesliga",
        country="Germany",
        country_code="GER",
        competition_type="league",
        tier=2,
        football_data_co_uk_code="D2",
        football_data_org_code=None,
        espn_slug=None,
        openfootball_file=None,
        fotmob_id=None,
        transfermarkt_id=None,
        understat_slug=None,
    ),
    CompetitionConfig(
        competition_id="ita-serie-b",
        code="I2",
        name="Serie B",
        country="Italy",
        country_code="ITA",
        competition_type="league",
        tier=2,
        football_data_co_uk_code="I2",
        football_data_org_code=None,
        espn_slug=None,
        openfootball_file=None,
        fotmob_id=None,
        transfermarkt_id=None,
        understat_slug=None,
    ),
    CompetitionConfig(
        competition_id="fra-ligue-2",
        code="F2",
        name="Ligue 2",
        country="France",
        country_code="FRA",
        competition_type="league",
        tier=2,
        football_data_co_uk_code="F2",
        football_data_org_code=None,
        espn_slug=None,
        openfootball_file=None,
        fotmob_id=None,
        transfermarkt_id=None,
        understat_slug=None,
    ),
)

ALL_COMPETITIONS: tuple[CompetitionConfig, ...] = PRIMARY_COMPETITIONS + TIER2_ELO_COMPETITIONS
COMPETITIONS_BY_ID: dict[str, CompetitionConfig] = {c.competition_id: c for c in ALL_COMPETITIONS}
COMPETITIONS_BY_FDCU: dict[str, CompetitionConfig] = {
    c.football_data_co_uk_code: c for c in ALL_COMPETITIONS if c.football_data_co_uk_code
}
COMPETITIONS_BY_FDORG: dict[str, CompetitionConfig] = {
    c.football_data_org_code: c for c in TOP5_COMPETITIONS if c.football_data_org_code
}

# Seasons in scope
CURRENT_SEASON = "2026-27"
HISTORY_SEASONS: tuple[str, ...] = (
    "2014-15",
    "2015-16",
    "2016-17",
    "2017-18",
    "2018-19",
    "2019-20",
    "2020-21",
    "2021-22",
    "2022-23",
    "2023-24",
    "2024-25",
    "2025-26",
    "2026-27",
)
ELO_WARMUP_SEASONS: tuple[str, ...] = (
    "2010-11",
    "2011-12",
    "2012-13",
    "2013-14",
) + HISTORY_SEASONS
DEEP_PLAYER_SEASONS: tuple[str, ...] = (
    "2023-24",
    "2024-25",
    "2025-26",
    "2026-27",
)


def season_to_fdcu_code(season: str) -> str:
    """Convert canonical season '2026-27' -> football-data.co.uk code '2627'."""
    start_yr, end_yr = season.split("-")
    return f"{start_yr[2:]}{end_yr}"


def season_to_start_year(season: str) -> int:
    """Convert canonical season '2026-27' -> integer start year 2026."""
    return int(season.split("-")[0])


def previous_season_id(season: str) -> str:
    """Return the immediately preceding canonical season ID ('2026-27' -> '2025-26')."""
    start_yr = season_to_start_year(season) - 1
    end_suffix = str(start_yr + 1)[-2:]
    return f"{start_yr}-{end_suffix}"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_optional_nonneg_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    val = int(cleaned)
    if val < 0:
        raise ValueError(f"{name} must be >= 0 (got {val})")
    return val


@dataclass(frozen=True)
class Settings:
    """Runtime settings derived from environment variables. Secrets are redacted in repr."""

    db_path: Path
    raw_cache_dir: Path
    user_agent: str
    football_data_org_key: str | None
    api_football_key: str | None
    enable_fotmob: bool
    enable_understat: bool
    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.5-flash-lite"
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_max_calls_per_run: int | None = None
    llm_single_call_trilingual: bool = True

    def __repr__(self) -> str:
        return (
            f"Settings(db_path={self.db_path!r}, raw_cache_dir={self.raw_cache_dir!r}, "
            f"football_data_org_key={'<SET>' if self.football_data_org_key else '<UNSET>'}, "
            f"api_football_key={'<SET>' if self.api_football_key else '<UNSET>'}, "
            f"llm_provider={self.llm_provider!r}, llm_model={self.llm_model!r}, "
            f"llm_api_key={'<SET>' if self.llm_api_key else '<UNSET>'}, "
            f"llm_max_calls_per_run={self.llm_max_calls_per_run!r}, "
            f"llm_single_call_trilingual={self.llm_single_call_trilingual}, "
            f"enable_fotmob={self.enable_fotmob}, enable_understat={self.enable_understat})"
        )

    @classmethod
    def from_env(cls, db_path: Path | None = None, raw_cache_dir: Path | None = None) -> Settings:
        fd_key = os.getenv("FOOTBALL_DATA_ORG_KEY", "").strip() or None
        af_key = os.getenv("API_FOOTBALL_KEY", "").strip() or None
        llm_provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower() or "gemini"
        default_model = {
            "gemini": "gemini-3.5-flash-lite",
            "openai": "gpt-4o-mini",
            "anthropic": "claude-haiku-4-5",
            "openai_compatible": "gpt-4o-mini",
        }.get(llm_provider, "gemini-3.5-flash-lite")
        llm_model = os.getenv("LLM_MODEL", default_model).strip() or default_model
        llm_key = os.getenv("LLM_API_KEY", "").strip() or None
        llm_base_url = os.getenv("LLM_BASE_URL", "").strip() or None
        llm_max_calls = _env_optional_nonneg_int("LLM_MAX_CALLS_PER_RUN")
        return cls(
            db_path=db_path or DEFAULT_DB_PATH,
            raw_cache_dir=raw_cache_dir or RAW_CACHE_DIR,
            user_agent=os.getenv(
                "ETL_USER_AGENT",
                "TouchlineFootballAnalytics/0.2 (+https://github.com/parasattt/touchline)",
            ),
            football_data_org_key=fd_key,
            api_football_key=af_key,
            enable_fotmob=_env_bool("ENABLE_FOTMOB", default=False),
            enable_understat=_env_bool("ENABLE_UNDERSTAT", default=False),
            llm_provider=llm_provider,
            llm_model=llm_model,
            llm_api_key=llm_key,
            llm_base_url=llm_base_url,
            llm_max_calls_per_run=llm_max_calls,
            llm_single_call_trilingual=_env_bool("LLM_SINGLE_CALL_TRILINGUAL", default=True),
        )
