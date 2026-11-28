-- Touchline normalized SQLite schema (extensible for cups & international competitions)
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS competitions (
    competition_id TEXT PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    country_code TEXT NOT NULL,
    competition_type TEXT NOT NULL CHECK (competition_type IN ('league', 'european_cup', 'domestic_cup', 'super_cup')),
    tier INTEGER NOT NULL DEFAULT 1,
    is_public_v1 INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS seasons (
    season_id TEXT PRIMARY KEY,           -- e.g. '2026-27'
    start_year INTEGER NOT NULL,
    end_year INTEGER NOT NULL,
    is_current INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS clubs (
    club_id TEXT PRIMARY KEY,             -- Canonical slug ID, e.g. 'real-madrid'
    canonical_name TEXT NOT NULL,
    short_name TEXT NOT NULL,
    tla TEXT NOT NULL,                    -- 3-letter code, e.g. 'RMA'
    country_code TEXT NOT NULL,
    primary_competition_id TEXT REFERENCES competitions(competition_id),
    primary_color TEXT,                   -- Hex color for club accent & monogram
    venue_name TEXT,
    crest_url TEXT,                       -- Optional API crest URL (behind feature flag)
    is_active_v1 INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS club_aliases (
    alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
    club_id TEXT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    alias TEXT NOT NULL,
    normalized_alias TEXT NOT NULL,
    alias_type TEXT NOT NULL DEFAULT 'search',  -- 'search' | 'source' | 'code' | 'historical'
    UNIQUE(club_id, normalized_alias)
);
CREATE INDEX IF NOT EXISTS idx_club_aliases_norm ON club_aliases(normalized_alias);

CREATE TABLE IF NOT EXISTS club_source_map (
    source TEXT NOT NULL,                 -- 'football_data_co_uk' | 'football_data_org' | 'espn' | 'openfootball' | 'fotmob' | 'transfermarkt'
    source_club_key TEXT NOT NULL,        -- Source ID or exact source club string
    club_id TEXT NOT NULL REFERENCES clubs(club_id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    PRIMARY KEY (source, source_club_key)
);
CREATE INDEX IF NOT EXISTS idx_club_source_club_id ON club_source_map(club_id);

CREATE TABLE IF NOT EXISTS players (
    player_id TEXT PRIMARY KEY,           -- Canonical player ID, e.g. 'espn-12345' or slug
    canonical_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    current_club_id TEXT REFERENCES clubs(club_id),
    primary_position TEXT,                -- 'GK' | 'DF' | 'MF' | 'FW'
    jersey_number INTEGER,
    nationality TEXT,
    birth_date TEXT
);
CREATE INDEX IF NOT EXISTS idx_players_norm_club ON players(current_club_id, normalized_name);

CREATE TABLE IF NOT EXISTS player_source_map (
    source TEXT NOT NULL,
    source_player_id TEXT NOT NULL,
    player_id TEXT NOT NULL REFERENCES players(player_id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    PRIMARY KEY (source, source_player_id)
);

CREATE TABLE IF NOT EXISTS matches (
    match_id TEXT PRIMARY KEY,            -- Deterministic canonical ID: '{comp_id}:{season}:{home_id}:{away_id}'
    competition_id TEXT NOT NULL REFERENCES competitions(competition_id),
    competition_type TEXT NOT NULL DEFAULT 'league',
    season_id TEXT NOT NULL REFERENCES seasons(season_id),
    matchweek INTEGER,
    kickoff_utc TEXT NOT NULL,            -- ISO-8601 UTC timestamp or YYYY-MM-DDT00:00:00Z if time unknown
    match_date TEXT NOT NULL,             -- YYYY-MM-DD (UTC date)
    status TEXT NOT NULL CHECK (status IN ('SCHEDULED', 'TIMED', 'IN_PLAY', 'FINISHED', 'POSTPONED', 'CANCELLED')),
    home_club_id TEXT NOT NULL REFERENCES clubs(club_id),
    away_club_id TEXT NOT NULL REFERENCES clubs(club_id),
    home_goals INTEGER,
    away_goals INTEGER,
    ht_home_goals INTEGER,
    ht_away_goals INTEGER,
    venue TEXT,
    referee TEXT,
    home_formation TEXT,
    away_formation TEXT,
    lineup_status TEXT NOT NULL DEFAULT 'unavailable' CHECK (lineup_status IN ('confirmed', 'probable', 'unavailable')),
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_matches_comp_season_date ON matches(competition_id, season_id, match_date);
CREATE INDEX IF NOT EXISTS idx_matches_home_away ON matches(home_club_id, away_club_id, season_id);
CREATE INDEX IF NOT EXISTS idx_matches_status_kickoff ON matches(status, kickoff_utc);

CREATE TABLE IF NOT EXISTS match_source_map (
    source TEXT NOT NULL,
    source_match_id TEXT NOT NULL,
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    PRIMARY KEY (source, source_match_id)
);
CREATE INDEX IF NOT EXISTS idx_match_source_match_id ON match_source_map(match_id);

-- Team-level match stats. xg_source enforces the non-mixing invariant across providers.
CREATE TABLE IF NOT EXISTS match_team_stats (
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    club_id TEXT NOT NULL REFERENCES clubs(club_id),
    is_home INTEGER NOT NULL CHECK (is_home IN (0, 1)),
    xg REAL,
    xg_source TEXT,                       -- e.g. 'football_data_co_uk' | 'fotmob' | NULL (NEVER mixed in a feature set)
    shots INTEGER,
    shots_on_target INTEGER,
    possession_pct REAL,
    passes_total INTEGER,
    passes_accurate INTEGER,
    ppda REAL,                            -- NULL when unavailable (never invented)
    corners INTEGER,
    fouls INTEGER,
    yellow_cards INTEGER,
    red_cards INTEGER,
    tackles INTEGER,
    interceptions INTEGER,
    clearances INTEGER,
    saves INTEGER,
    stats_source TEXT NOT NULL,
    PRIMARY KEY (match_id, club_id)
);

-- Real match timeline events (goals, penalties, own goals, cards, substitutions)
CREATE TABLE IF NOT EXISTS match_events (
    event_id TEXT PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    club_id TEXT REFERENCES clubs(club_id),
    minute INTEGER NOT NULL,
    minute_added INTEGER NOT NULL DEFAULT 0,
    event_type TEXT NOT NULL CHECK (
        event_type IN ('goal', 'penalty_goal', 'own_goal', 'yellow_card', 'red_card', 'substitution')
    ),
    player_id TEXT REFERENCES players(player_id),
    player_name TEXT,
    related_player_id TEXT REFERENCES players(player_id),  -- Assister for goals, player_out for subs
    related_player_name TEXT,
    detail TEXT,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_match_events_match ON match_events(match_id, minute, minute_added);

-- Per-match player appearances (deep data for 2023/24–2026/27)
CREATE TABLE IF NOT EXISTS appearances (
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    player_id TEXT NOT NULL REFERENCES players(player_id),
    club_id TEXT NOT NULL REFERENCES clubs(club_id),
    position TEXT,
    formation_place INTEGER,
    started INTEGER NOT NULL CHECK (started IN (0, 1)),
    in_squad INTEGER NOT NULL DEFAULT 1 CHECK (in_squad IN (0, 1)),
    minute_in INTEGER,
    minute_out INTEGER,
    minutes_played INTEGER NOT NULL DEFAULT 0,
    goals INTEGER NOT NULL DEFAULT 0,
    assists INTEGER NOT NULL DEFAULT 0,
    shots INTEGER NOT NULL DEFAULT 0,
    shots_on_target INTEGER NOT NULL DEFAULT 0,
    xg REAL,                              -- NULL in Option 2 default (no per-player xG)
    xa REAL,                              -- NULL in Option 2 default
    key_passes INTEGER,                   -- NULL when unavailable
    xg_chain REAL,                        -- NULL when unavailable
    xg_buildup REAL,                      -- NULL when unavailable
    yellow_cards INTEGER NOT NULL DEFAULT 0,
    red_cards INTEGER NOT NULL DEFAULT 0,
    fouls_committed INTEGER NOT NULL DEFAULT 0,
    fouls_suffered INTEGER NOT NULL DEFAULT 0,
    saves INTEGER NOT NULL DEFAULT 0,
    goals_conceded INTEGER NOT NULL DEFAULT 0,
    form_rating REAL,                     -- Computed in Phase 3
    source TEXT NOT NULL,
    PRIMARY KEY (match_id, player_id)
);
CREATE INDEX IF NOT EXISTS idx_appearances_player ON appearances(player_id, match_id);
CREATE INDEX IF NOT EXISTS idx_appearances_club ON appearances(club_id, match_id);

-- Shot-level table (populated ONLY when optional ShotDataProvider is enabled; empty in Option 2 default)
CREATE TABLE IF NOT EXISTS shots (
    shot_id TEXT PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    club_id TEXT NOT NULL REFERENCES clubs(club_id),
    player_id TEXT REFERENCES players(player_id),
    minute INTEGER NOT NULL,
    minute_added INTEGER NOT NULL DEFAULT 0,
    xg REAL,
    xg_source TEXT NOT NULL,
    situation TEXT,
    body_part TEXT,
    result TEXT,
    x REAL,
    y REAL,
    score_state TEXT,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shots_match ON shots(match_id);

-- Daily Club Elo (computed chronologically over Tier 1 + Tier 2 results; leak-free before kickoff)
CREATE TABLE IF NOT EXISTS club_elo_daily (
    club_id TEXT NOT NULL REFERENCES clubs(club_id),
    rating_date TEXT NOT NULL,            -- YYYY-MM-DD (rating entering this date, before day's matches)
    elo REAL NOT NULL,
    competition_id TEXT REFERENCES competitions(competition_id),
    matches_played INTEGER NOT NULL DEFAULT 0,
    elo_version TEXT NOT NULL DEFAULT 'internal_v1',
    PRIMARY KEY (club_id, rating_date, elo_version)
);
CREATE INDEX IF NOT EXISTS idx_club_elo_date ON club_elo_daily(rating_date);

-- Coaches per club
CREATE TABLE IF NOT EXISTS coaches (
    coach_id TEXT PRIMARY KEY,
    club_id TEXT NOT NULL REFERENCES clubs(club_id),
    name TEXT NOT NULL,
    nationality TEXT,
    start_date TEXT,                      -- YYYY-MM-DD when known
    end_date TEXT,                        -- NULL if current
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_coaches_club ON coaches(club_id, end_date);

-- Injuries & suspensions (explicitly flags inferred/estimated availability vs official feeds)
CREATE TABLE IF NOT EXISTS injuries (
    injury_id TEXT PRIMARY KEY,
    club_id TEXT NOT NULL REFERENCES clubs(club_id),
    player_id TEXT REFERENCES players(player_id),
    player_name TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('injury', 'suspension', 'card_risk', 'absence_unexplained')),
    reason TEXT NOT NULL,
    status_flag TEXT NOT NULL CHECK (status_flag IN ('confirmed', 'estimated')),
    expected_return TEXT,
    as_of_date TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_injuries_club_date ON injuries(club_id, as_of_date);

-- Offline calibration odds ONLY (strictly segregated; NEVER exported to frontend JSON)
CREATE TABLE IF NOT EXISTS match_odds_offline (
    match_id TEXT PRIMARY KEY REFERENCES matches(match_id) ON DELETE CASCADE,
    avg_home_odds REAL,
    avg_draw_odds REAL,
    avg_away_odds REAL,
    avg_close_home_odds REAL,
    avg_close_draw_odds REAL,
    avg_close_away_odds REAL,
    avg_over25_odds REAL,
    avg_under25_odds REAL,
    source TEXT NOT NULL
);

-- Precomputed predictions (populated in Phases 2 & 3)
CREATE TABLE IF NOT EXISTS predictions (
    prediction_id TEXT PRIMARY KEY,
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    inputs_hash TEXT NOT NULL,
    lang TEXT NOT NULL CHECK (lang IN ('en', 'kk', 'ru')),
    payload_json TEXT NOT NULL,
    UNIQUE(match_id, inputs_hash, lang, version)
);
CREATE INDEX IF NOT EXISTS idx_predictions_match_lang ON predictions(match_id, lang);

-- Post-match prediction evaluations (populated in Phase 3 & automation)
CREATE TABLE IF NOT EXISTS evaluations (
    evaluation_id TEXT PRIMARY KEY,
    prediction_id TEXT NOT NULL REFERENCES predictions(prediction_id) ON DELETE CASCADE,
    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
    outcome_hit INTEGER NOT NULL CHECK (outcome_hit IN (0, 1)),
    exact_score_hit INTEGER NOT NULL CHECK (exact_score_hit IN (0, 1)),
    brier_score REAL NOT NULL,
    rps REAL NOT NULL,
    log_loss REAL NOT NULL,
    evaluated_at TEXT NOT NULL,
    UNIQUE(prediction_id)
);

-- Operational metadata: API request-budget counters & source health checks (e.g. Understat weekly re-probe)
CREATE TABLE IF NOT EXISTS api_budget_usage (
    source TEXT NOT NULL,
    usage_date TEXT NOT NULL,             -- YYYY-MM-DD UTC
    request_count INTEGER NOT NULL DEFAULT 0,
    daily_limit INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source, usage_date)
);

CREATE TABLE IF NOT EXISTS source_health_checks (
    source TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT NOT NULL,
    PRIMARY KEY (source, checked_at)
);
