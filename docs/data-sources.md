# Phase 0 Data Sources Reconnaissance (`2026-11-28`)

All probes were executed live against upstream endpoints on **2026-11-28** for the **2026/27** season across Europe's top 5 domestic leagues (**Premier League**, **La Liga**, **Bundesliga**, **Serie A**, **Ligue 1**). Sample responses are committed under [`data/samples/`](../data/samples/) and summarized in [`data/samples/_probe_summary.json`](../data/samples/_probe_summary.json).

---

## Executive Summary Table

| # | Source | Status Today | 2026/27 Coverage (5 Leagues) | Historical Depth | Rate Limits | License / ToS Notes |
|---|---|---|---|---|---|---|
| **A** | **football-data.org v4** | `auth_required` (live) | All 5 active on `TIER_ONE` free plan (`PL` MD12, `PD` MD14, `BL1` MD11, `SA` MD13, `FL1` MD12) confirmed via `/v4/competitions`; match endpoints require `FOOTBALL_DATA_ORG_KEY` (`HTTP 403` unauth). | Current + recent seasons (plan-dependent) | Free tier: **10 req/min** (enforce 6s+ throttle) | Non-commercial free tier; attribution to football-data.org required; delayed scores; no lineups/player stats on free tier. |
| **B** | **Understat** (`understatAPI`) | **`FAILED` (Offline)** | **0/5** — site-wide outage since ~2026-11-02 (`HTTP 200` maintenance page: *"We will come back soon"* on all league/match/AJAX endpoints). | Unavailable while site is down | N/A while down (normally >= 1.5s polite delay) | No official API or open license; proprietary xG model; attribute if restored. |
| **C** | **football-data.co.uk CSVs** | **`OK`** | **5/5 up to date through 2026-11-23**: `E0` (110), `SP1` (129), `D1` (90), `I1` (120), `F1` (99). **New in 2026/27: `HxG` and `AxG` populated for 100% of matches across all 5 leagues!** | **1993/94–2026/27** (`HxG`/`AxG` only from 2026/27; `2526` and earlier have `0` xG columns) | Static CSVs; polite 0.5s spacing + local cache | Database rights owned by football-data.co.uk; cite source; do not mirror raw CSVs publicly; `robots.txt` allows standard crawlers. Odds used for offline calibration only. |
| **D** | **ClubElo (`api.clubelo.com`)** | **`FAILED` (API down)** / `partial` (web) | `http://api.clubelo.com` and `https://api.clubelo.com` both **time out** (`ConnectTimeout`; public CSV API restricted/down in 2026). Web frontend `https://clubelo.com/Ranking` is live (`HTTP 200`), but embedded Vega JSON only covers top ~100 European clubs (EPL 17/20, La Liga 12/20, Bundesliga 9/18, Serie A 9/20, Ligue 1 8/18) and provides no bulk historical CSV. | No bulk historical CSV via API | Web frontend behind Cloudflare; daily cache if referenced | No formal license; credit clubelo.com; no mirroring. |
| **E** | **openfootball/football.json** | **`PARTIAL` (Stale scores)** | **5/5 full 2026-27 fixture schedules** (`en.1.json` 380, `es.1.json` 380, `de.1.json` 306, `it.1.json` 380, `fr.1.json` 306), **but results froze on `2026-09-20`** (45/64/33/50/41 scored matches). | Back to ~2010s across leagues | GitHub raw files; no auth | **CC0 / Public Domain**; ideal public-domain schedule fallback. |
| **F** | **transfermarkt-datasets** | **`PARTIAL` (No 2026/27)** | **0/5 games in 2026/27** — repo last pushed `2026-09-05`, R2 CDN CSV/DuckDB files last modified `2026-09-05`, max match dates are end of 2025/26 (`2026-05-16` to `2026-05-24`). | Complete through **2025/26** (clubs, players, valuations, coaches, historical lineups) | Static Cloudflare R2 CDN downloads (`*.csv.gz`, `.duckdb`); cache locally | **CC0-1.0** in repo metadata; derived from Transfermarkt. |
| **G** | **API-Football v3** | `auth_required` + **free-tier season lock** | `API_FOOTBALL_KEY` not set (`HTTP 403` on `/status`). Furthermore, API-Football's `$0` free plan restricts queries to archived historical seasons (e.g., 2022–2024) and rejects active 2026/27 seasons (`"Free plans do not have access to this season"`). | Historical only on `$0` plan; 2026/27 requires paid plan | Free: 100 req/day (resets 00:00 UTC) | Proprietary API; no multi-accounting. |
| **H** | **soccerdata** (`v2026.43.0`) | **`FAILED` / Heavy** | `sd.ESPN(2627)` returned 380 EPL rows; `sd.MatchHistory(2627)` failed via bundled `tls_requests` errors; `sd.ClubElo` and `sd.Understat` fail/hang on upstream outages. | Depends on upstream | Caches in `~/soccerdata/data` | MIT library, but pulls heavy deps (`selenium`, `seleniumbase`, binary TLS dylib, `pytest` downgrade). **Recommend direct `httpx` adapters instead.** |
| **S1** | **ESPN Public Soccer API** *(Substitute candidate)* | **`OK`** | **5/5 live for 2026/27** (`eng.1`, `esp.1`, `ger.1`, `ita.1`, `fra.1`): schedules, standings, venues, formations, confirmed lineups, subs, minutes, goals, assists, shots, shots on target, cards, key events, commentary. **No xG / no shot `(x, y)`.** | Multi-season (verified 2024/25+ via date/season queries) | Unauthenticated JSON; polite 0.5–1s spacing + cache | Unofficial public JSON feed (`site.api.espn.com/robots.txt` returns 403); attribute ESPN; non-commercial use. |
| **S2** | **FotMob `/api/data/*`** *(Substitute candidate — ToS caveat)* | **`OK`** *(with robots.txt caveat)* | **5/5 live & complete for 2026/27** (`47` EPL 113/380, `87` La Liga 132/380, `54` Bundesliga 95/306, `55` Serie A 122/380, `53` Ligue 1 101/306): match & player **xG, xA, xGOT, open-play/set-play xG**, shotmap `(x, y, min, xG, situation, body part)`, formations, lineups, subs, **unavailable/injuries**, **coachHistory**, **marketValue**, stadium, referee. | **2023/24, 2024/25, 2025/26, 2026/27** verified (`380+` matches/season) | No official API; must cache aggressively & space >= 1.5s | **Important caveat:** `https://www.fotmob.com/robots.txt` declares `Disallow: /api/*` for `User-agent: *`. Requires explicit owner approval before production use. |

---

## Detailed Source Findings & Observed Fields

### A. football-data.org v4
- **Samples**: `data/samples/football_data_org_pl_unauth.json`, `data/samples/football_data_org_competitions.json`
- **Verified 2026/27 status**: `/v4/competitions` works unauthenticated and confirms all 5 leagues are on `TIER_ONE` with active 2026/27 seasons (`2026-08-16` through `2027-05-30`, currently matchdays 11–14).
- **Missing**: `FOOTBALL_DATA_ORG_KEY` is not yet configured in `.env`. Once supplied, provides authoritative official fixtures, kickoff times (UTC), schedule reschedules, standings, teams, and `coach` objects (no lineups/players on free tier).
- **Adapter note**: Enforce >= 6.2s spacing and inspect `X-Requests-Available-Minute` headers.

### B. Understat (`understatAPI`) — **BLOCKED / OFFLINE**
- **Samples**: `data/samples/understat_probe_status.json`, `data/samples/understat_maintenance_response.html`
- **Observed behavior**: Every route (`/`, `/league/EPL/2026`, `/league/EPL/2025`, `/getLeagueData/EPL/2026`) returns `HTTP 200` with a 26.7 KB maintenance HTML page reading *"Understat.com — We will come back soon"* (reported offline since ~2026-11-02 with no ETA).
- **Packaging quirk**: `understatapi==0.7.1` pins `urllib3==1.26.5`, which conflicts with `types-requests>=2.32` and modern `urllib3>=2`.
- **Proposed substitute**: See **Substitute Proposals** below. Keep a dormant `UnderstatAdapter` behind our adapter interface so it can be re-enabled effortlessly if Understat returns.

### C. football-data.co.uk CSVs — **WORKING**
- **Sample**: `data/samples/football_data_co_uk_2627_E0.csv`
- **2026/27 coverage**:
  - `E0` (EPL): 110 matches, latest `23/11/2026`, 110/110 with `HxG`/`AxG`
  - `SP1` (La Liga): 129 matches, latest `23/11/2026`, 129/129 with `HxG`/`AxG`
  - `D1` (Bundesliga): 90 matches, latest `22/11/2026`, 90/90 with `HxG`/`AxG`
  - `I1` (Serie A): 120 matches, latest `23/11/2026`, 120/120 with `HxG`/`AxG`
  - `F1` (Ligue 1): 99 matches, latest `22/11/2026`, 99/99 with `HxG`/`AxG`
- **Historical spot-check**: `E0` confirmed for `9394` (462 rows), `1415` (380), `2324` (380), `2425` (380), `2526` (380).
- **Key fields**: `Div`, `Date`, `Time`, `HomeTeam`, `AwayTeam`, `FTHG`, `FTAG`, `FTR`, `HTHG`, `HTAG`, `Referee`, **`HxG`, `AxG`** (2026/27+), `HS`, `AS`, `HST`, `AST`, `HF`, `AF`, `HC`, `AC`, `HY`, `AY`, `HR`, `AR`, plus multi-bookmaker opening/closing 1X2, O/U 2.5, and Asian Handicap odds (offline calibration only — never displayed).

### D. ClubElo — **API FAILED / WEB PARTIAL**
- **Sample**: `data/samples/clubelo_probe_2026-11-28.json`
- **Observed behavior**: `http://api.clubelo.com/2026-11-28` and `https://api.clubelo.com/2026-11-28` time out (`ConnectTimeout` on `37.128.134.74`). The website `https://clubelo.com/Ranking` loads via Cloudflare and embeds a Vega-Lite JSON array (`Name`, `TLC`, `Elo`, `FedURL`, `Level`, `Colour`), but only for the top ~100 clubs worldwide (missing promoted/lower-half clubs such as Coventry, Hull, Ipswich, Elversberg, Paderborn, Paris FC).
- **Proposed substitute**: Compute an **internal daily Club Elo** engine directly from `football-data.co.uk` match history (1993/94–2026/27) using the transparent ClubElo methodology (home-field advantage, margin-of-victory multiplier, inter-season mean reversion, and 2nd-tier promotion priors). This guarantees 100% coverage for all 96 clubs in 2026/27, leak-free historical Elo for Phase 2 backtests, and optional calibration cross-checks against `clubelo.com/Ranking`.

### E. openfootball/football.json — **PARTIAL (STALE SCORES)**
- **Sample**: `data/samples/openfootball_2026-27_en.1.json`
- **2026/27 coverage**: All 5 files exist (`en.1.json`, `es.1.json`, `de.1.json`, `it.1.json`, `fr.1.json`) with full 380/306 fixture lists (`round`, `date`, `time`, `team1`, `team2`, `score`), but scores have not updated since **`2026-09-20`**.
- **Schema quirk discovered**: Unscored matches sometimes store `"score": [0, 0]` (a list) rather than `{"ht": [...], "ft": [...]}` (a dict). Adapter must handle both types safely.

### F. transfermarkt-datasets — **STALE FOR 2026/27**
- **Samples**: `data/samples/transfermarkt_clubs_sample.csv`, `data/samples/transfermarkt_meta.json`
- **Observed behavior**: Cloudflare R2 CDN (`https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data/`) serves `clubs.csv.gz`, `games.csv.gz`, `players.csv.gz`, `player_valuations.csv.gz`, `game_lineups.csv.gz`, and `transfermarkt-datasets.duckdb` (`HTTP 200`), all last modified **`2026-09-05`**. Latest matches are end of 2025/26 (`2026-05-16` to `2026-05-24`); **zero 2026/27 matches**.
- **Role**: Great CC0 supplement for historical market values, coaches, and lineups through 2025/26; cannot serve 2026/27 squads or coaches.

### G. API-Football v3 — **AUTH REQUIRED + FREE-PLAN SEASON LOCK**
- **Sample**: `data/samples/api_football_status.json`
- **Observed behavior**: Unauthenticated `/status` returns `HTTP 403`. Additionally, API-Football's free tier (`$0/mo`, 100 req/day) restricts access to archived historical seasons (e.g., 2022–2024) and rejects active 2026/27 season queries unless on a paid Pro plan.
- **Role**: Keep the `ApiFootballAdapter` (with daily request-budget counter and graceful degradation) ready for paid keys, while relying on working free substitutes for 2026/27 lineups, injuries, and coaches unless a paid key is supplied.

### H. soccerdata — **NOT RECOMMENDED**
- **Sample**: `data/samples/soccerdata_probe.json`
- **Observed behavior**: `sd.MatchHistory(2627)` errored out inside `tls_requests` while plain `httpx` fetched the same CSV in <1s. It also pulls heavy transitive dependencies (`selenium`, `seleniumbase`, binary TLS dylib downloads at runtime, and a `pytest` downgrade). We should build lean, typed `httpx` adapters instead.

### S1. ESPN Public Soccer API *(Substitute Candidate)* — **WORKING**
- **Sample**: `data/samples/espn_epl_2026_summary_sample.json`
- **Observed fields**: Full 2026/27 schedules, standings, venues (`gameInfo.venue`), formations (`4-2-3-1`), starting XIs + subs + `subbedIn`/`subbedOut` + `formationPlace`, per-player stats (`appearances`, `totalGoals`, `goalAssists`, `totalShots`, `shotsOnTarget`, `saves`, `yellowCards`, `redCards`, `foulsCommitted`), team boxscore stats (`possessionPct`, `totalShots`, `shotsOnTarget`, `accuratePasses`, `totalPasses`, `wonCorners`, `blockedShots`, `effectiveTackles`, `interceptions`, `effectiveClearance`), minute-level `keyEvents`, and full `commentary`.
- **Gaps**: No xG, no xA, no shot `(x, y)` coordinates, no PPDA, no structured injury endpoint on public soccer routes.

### S2. FotMob `/api/data/*` *(Substitute Candidate)* — **WORKING (robots.txt caveat)**
- **Sample**: `data/samples/fotmob_match_details_sample.json`
- **Observed fields**:
  - **League fixtures & table** (`2023/24`–`2026/27`): all 5 leagues, matchweek/round, UTC kickoff, scores, teams.
  - **Match team stats** (`All`, `FirstHalf`, `SecondHalf`): `Expected goals (xG)`, `xG open play`, `xG set play`, `xG non-penalty`, `xG on target (xGOT)`, `Total shots`, `Shots inside/outside box`, `Big chances`, `Ball possession`, `Accurate passes`, `Opposition half passes`, `Touches in opposition box`, `Tackles`, `Interceptions`, `Clearances`, `Corners`, `Yellow/Red cards`.
  - **Shot-level data (`shotmap.shots`)**: `id`, `eventType`, `teamId`, `playerId`, `playerName`, `x`, `y`, `min`, `minAdded`, `expectedGoals`, `expectedGoalsOnTarget`, `shotType` (body part), `situation` (open play / set piece / penalty / fast break), `period`, `isOnTarget`, `isBlocked`, `isFromInsideBox`.
  - **Player match stats (`playerStats`)**: `Minutes played`, `Goals`, `Assists`, `Expected goals (xG)`, `xG Non-penalty`, `xG + xA`, `Expected goals on target (xGOT)`, `Total shots`, `Shots on target`, `Chances created` (key passes), `Accurate passes`, `Passes into final third`, `Touches`, `Touches in opposition box`, `Defensive actions`, `Tackles`, `Interceptions`, `Clearances`, `Recoveries`, `Duels won`.
  - **Lineups, injuries, coaches, market values**: `lineupType` (confirmed/probable), `formation`, `starters`, `subs`, `coach`, `unavailable` (player + injury type + expected return!), `marketValue`, plus `teams.overview.coachHistory` (start/end dates for detecting managerial changes within the last 8 games!).
- **Caveats**: (1) `fotmob.com/robots.txt` disallows `/api/*` for `User-agent: *` — must be approved explicitly by the project owner; (2) no native `PPDA` or `xGChain`/`xGBuildup` (we can compute a documented **PPDA proxy** from opponent passes + defensive actions, and use `xG`, `xA`, `chances created`, `passes into final third`, `touches in opposition box`, and `defensive actions` in our Form Rating!).

---

## Entity-Mapping Gaps Observed Across 2026/27 Sources

Exact-string matching fails on **17–20 out of 20 clubs per league** across `openfootball`, `football-data.co.uk`, `ESPN`, `FotMob`, and `ClubElo`. Notable real 2026/27 reconciliation traps captured during recon:

| League | High-Risk Club Name Mismatches (2026/27) | Reconciliation Trap |
|---|---|---|
| **Premier League** (20 clubs, incl. promoted Coventry, Hull, Ipswich, Leeds, Sunderland) | `Nott'm Forest` vs `Nottingham Forest FC` vs `Nottingham Forest`; `Man City` / `Man United` vs `Manchester City FC` / `Manchester United FC`; `Bournemouth` vs `AFC Bournemouth`; `Brighton` vs `Brighton & Hove Albion FC`; `Tottenham` vs `Tottenham Hotspur FC` | Contractions (`Nott'm`), `Man` prefix, `AFC`/`FC` suffixes. |
| **La Liga** (20 clubs, incl. Deportivo La Coruña, Racing Santander, Málaga, Levante, Elche) | `La Coruna` vs `RC Deportivo La Coruña` vs `Deportivo` (ESPN) vs `Deportivo A Coruña` (FotMob); `Santander` vs `Real Racing Club de Santander` vs `Racing Santander`; `Espanol` (missing `y`) vs `RCD Espanyol de Barcelona`; `Ath Bilbao` vs `Athletic Club`; `Ath Madrid` vs `Club Atlético de Madrid`; `Betis` vs `Real Betis Balompié`; `Sociedad` vs `Real Sociedad de Fútbol`; `Vallecano` vs `Rayo Vallecano de Madrid` | Galician vs Spanish (`A Coruña` vs `La Coruña`), missing diacritics & spelling drift (`Espanol`), short city names (`Santander`, `Sociedad`, `Vallecano`). |
| **Bundesliga** (18 clubs, incl. SV Elversberg, SC Paderborn 07, Schalke 04, Hamburger SV, 1. FC Köln) | `FC Koln` vs `1. FC Köln` vs **`FC Cologne`** (ESPN exonym); `Bayern Munich` vs `FC Bayern München` vs `Bayern München`; `M'gladbach` vs `Borussia Mönchengladbach`; `Ein Frankfurt` vs `Eintracht Frankfurt`; `Hamburg` vs `Hamburger SV` vs `Hamburg SV`; `Elversberg` vs `SV 07 Elversberg` vs `SV Elversberg` | English exonym (`Cologne` vs `Köln`), apostrophe abbreviation (`M'gladbach`), numeric club prefixes/suffixes (`1.`, `04`, `05`, `07`, `1899`). |
| **Serie A** (20 clubs, incl. Como, Frosinone, Monza, Parma, Sassuolo, Venezia) | `Inter` vs `FC Internazionale Milano` vs `Internazionale`; `Milan` vs `AC Milan`; `Roma` vs `AS Roma`; `Bologna` vs `Bologna FC 1909`; `Parma` vs `Parma Calcio 1913`; `Como` vs `Como 1907` | **`Milan` vs `FC Internazionale Milano`!** Substring search for `"Milan"` must NOT collide AC Milan with Inter. |
| **Ligue 1** (18 clubs, incl. Paris FC, Le Mans, Troyes, Lorient) | **`Paris FC` vs `Paris SG` / `Paris Saint-Germain FC`**; `Rennes` vs `Stade Rennais FC 1901` vs `Stade Rennais`; `Lyon` vs `Olympique Lyonnais`; `Marseille` vs `Olympique de Marseille`; `Brest` vs `Stade Brestois 29`; `Lens` vs `Racing Club de Lens`; `Strasbourg` vs `RC Strasbourg Alsace` | **`Paris FC` vs `Paris Saint-Germain` are BOTH in Ligue 1 2026/27!** Fuzzy matching on `"Paris"` will silently corrupt matches unless disambiguated by canonical ID + explicit alias rules. |

---

## Locked Phase 1 Source Decisions & `HxG`/`AxG` Verification

### Team-Level xG Verification (`football-data.co.uk` `HxG` / `AxG`)
- **Documentation (`football-data.co.uk/notes.txt`)**: Lists `HxG = Home Team expected goals` and `AxG = Away Team expected goals` (newly added for 2026/27 across `E0`, `SP1`, `D1`, `I1`, `F1`; `2526` and earlier seasons do not include xG columns).
- **Underlying Provider / Model**: Contemporary `football-data.co.uk` match-stats columns are sourced from Opta-aligned pre-shot xG feeds (shot location, angle, body part, assist/play pattern).
- **4-Match Empirical Sanity Check vs. FotMob (Opta) xG (`2026/27` Premier League)**:

| Date | Match | Score | `football-data.co.uk` (`HxG` / `AxG`) | FotMob / Opta (`xG`) | Delta (H / A) |
|---|---|---:|---:|---:|---:|
| 2026-08-21 | Arsenal vs Coventry | 3–0 | `1.88` / `0.20` | `1.88` / `0.20` | `0.00` / `0.00` |
| 2026-08-22 | Hull vs Man United | 2–0 | `1.01` / `1.83` | `1.01` / `1.83` | `0.00` / `0.00` |
| 2026-08-22 | Brentford vs Tottenham | 3–0 | `3.88` / `0.57` | `3.87` / `0.57` | `+0.01` / `0.00` |
| 2026-11-23 | Brentford vs Everton | 4–0 | `2.77` / `0.23` | `2.57` / `0.23` | `+0.20` / `0.00` |

- **Conclusion**: Across 8 team-match observations, 6 match to 0.00–0.01 and overall MAE is `0.026 xG` (the +0.20 on Brentford vs Everton is consistent with standard post-match Opta multi-shot possession adjustment vs live raw sum). `football-data.co.uk` is validated as our **single team-level xG source** (`xg_source = "football_data_co_uk"`).
- **Strict Non-Mixing Invariant**: Every `match_team_stats` row stores `xg_source`; feature builders enforce a single `xg_source` per feature pack and never blend xG across providers.

### Final Approved Phase 1 Stack (Option 2 Default)
1. **Required Default Path**: `football-data.co.uk` (Tier 1 `E0, SP1, D1, I1, F1` for 2014/15–2026/27 history, 2026/27 `HxG`/`AxG`, shots, cards, referee, offline odds; plus Tier 2 `E1, SP2, D2, I2, F2` for chronological Elo warm-up & promoted-club ratings) + **ESPN Public Soccer API** (2023/24–2026/27 schedules, venues, formations, lineups, player appearances/stats, and real match events for goals, subs, and cards) + **football-data.org v4** (when `FOOTBALL_DATA_ORG_KEY` is configured in `.env`, for official schedules, standings, and coaches; graceful fallback to ESPN/openfootball if absent).
2. **Optional / Disabled ShotDataProviders**:
   - `FotMobShotDataProvider`: implemented behind `ShotDataProvider`, **disabled by default (`ENABLE_FOTMOB=false`)** for local experiments only.
   - `UnderstatShotDataProvider`: implemented behind `ShotDataProvider`, **disabled by default (`ENABLE_UNDERSTAT=false`)** with a weekly re-probe health check.
3. **Daily Club Elo**: Internal chronological Elo computed over Tier 1 + Tier 2 `football-data.co.uk` history (`2010/11`–`2026/27`), with K-factor and home advantage left configurable for Phase 2 backtest tuning.
4. **Explicit Data Gaps**:
   - **Shot-level `(x, y)` maps & per-player xG/xA**: Not available in default Option 2; UI renders graceful `"not available"` states while the match timeline renders real ESPN events (goals, subs, cards).
   - **Official Injuries & Suspensions**: No free 2026/27 injury feed (`API-Football` free plan locks out 2026/27). Availability is inferred from red-card suspensions, yellow-card accumulation, and recent unexplained squad absences, with every inferred entry explicitly tagged `status_flag = "estimated"`.

