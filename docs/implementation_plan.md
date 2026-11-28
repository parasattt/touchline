# Touchline — Implementation Plan (Post-Phase 0 Recon & Approved Phase 1 Decisions)

> **Date:** 2026-11-28 · **Season in scope:** 2026/27 · **Repository:** [`parasattt/touchline`](https://github.com/parasattt/touchline)

---

## 1. Phase 0 Recon Summary & Approved Architecture Decisions

Live probes executed on **2026-11-28** across all 8 requested sources plus 2 substitute candidates (samples under [`data/samples/`](../data/samples/), full report in [`docs/data-sources.md`](data-sources.md)) revealed upstream breakages/gaps resolved by the approved Phase 1 decisions:

| Source | Status Today | Approved Phase 1 Decision |
|---|---|---|
| **B. Understat** (`understatAPI`) | **OFFLINE** (since ~2026-11-02) | **Option 2 is the default and only required path:** **ESPN Public Soccer API** + **`football-data.co.uk`** (`HxG`/`AxG` as the sole team-level xG source). Keep Understat disabled (`ENABLE_UNDERSTAT=false`) with a weekly re-probe. Implement **FotMob** behind `ShotDataProvider`, disabled by default (`ENABLE_FOTMOB=false`), for local experiments only. Never mix xG from different providers inside one feature set. |
| **D. ClubElo CSV API** (`api.clubelo.com`) | **DOWN** (`ConnectTimeout`) | **Internal chronological Club Elo engine** computed over `football-data.co.uk` Tier 1 (`E0, SP1, D1, I1, F1`) **+ Tier 2 (`E1, SP2, D2, I2, F2`)** so promoted clubs enter the top flight with earned ratings. Tune K-factor and home advantage in Phase 2 backtest. |
| **A. football-data.org v4** | **Live (`TIER_ONE`)** | Authenticated v4 adapter (`6.2s` throttle) active whenever `FOOTBALL_DATA_ORG_KEY` is set in `.env`; graceful fallback to ESPN/openfootball otherwise. |
| **G. API-Football v3** | **Free plan blocks 2026/27** | No API-Football key in v1. Keep budget-tracked adapter behind interface. Mark injuries/suspensions as an explicit data gap; infer availability from squad absences and card accumulation, always flagged `"estimated"`. |
| **E. openfootball** & **F. transfermarkt-datasets** | **Stale results / <=2025-26** | Use `openfootball` as CC0 schedule/matchweek fallback and `transfermarkt-datasets` for historical `<=2025/26` coaches/valuations. |
| **H. soccerdata** | **Skipped** | Lean, typed `httpx` adapters replace heavy `soccerdata` dependencies. |

---

## 2. Target Architecture

```mermaid
flowchart LR
    subgraph Sources["External Adapters (Swappable Interfaces)"]
        FDOrg["football-data.org v4\n(6.2s throttle)"]
        FDCU["football-data.co.uk\n(Tier 1+2 CSV + 2026/27 HxG/AxG)"]
        ESPN["ESPN Public API (Option 2)\n(Schedules, Lineups, Events, Stats)"]
        TM["transfermarkt-datasets\n(<=2025/26 historical)"]
        OF["openfootball\n(CC0 schedule fallback)"]
        OptShot["Optional ShotDataProvider\n(FotMob/Understat disabled by default)"]
    end

    subgraph ETL["/etl (Python 3.12, Typed, Idempotent — Antigravity Lane)"]
        Cache["Raw Disk Cache\n/data/raw"]
        Reconcile["Canonical Entity Layer\n& Reconciliation Report"]
        DB["SQLite Warehouse\n/data/db/touchline.sqlite"]
        Elo["Daily Club Elo Engine\n(Tier 1 + Tier 2)"]
        Model["Dixon-Coles / Bivariate Poisson\n(penaltyblog) + Backtest"]
        FP["Feature Pack + Scorer/Minute\nScenario Allocator"]
        LLM["Provider-Agnostic LLM Adapter\n+ Pydantic Validator + Cache"]
        Export["Static JSON Exporter\n/data/exports (validated vs /contracts)"]
    end

    subgraph Web["/web (Next.js App Router + TS + Tailwind + next-intl — Codex Lane)"]
        Home["Home: Search + 5 Leagues\n+ Featured Fixtures"]
        League["League > Season > Matchweek\nHistory & Standings"]
        Club["Club Page: Form, Table,\nNext 2–3 Fixtures + Previews"]
        Match["Match Page: Score, Prob Bar,\nSVG Pitch, Real Timeline, xG, Why"]
        Acc["/accuracy: Honest Running\nEvaluation Record"]
    end

    Sources --> Cache --> Reconcile --> DB
    DB --> Elo --> DB
    DB --> Model --> FP --> LLM --> DB
    DB --> Export --> Web
```

---

## 3. Phased Delivery Plan

### Phase 1: ETL, Normalized DB & Canonical Entity Reconciliation *(In Progress — `ag/phase-1-etl`)*
- **Schema (`etl/src/touchline/db/schema.sql`)**: SQLite (WAL mode, foreign keys ON) with extensible `competition_id`/`competition_type`, `xg_source` non-mixing invariant, `match_events` (real goals, penalties, own goals, yellow/red cards, substitutions), `appearances`, `shots` (empty in Option 2 default), `club_elo_daily`, `coaches`, `injuries` (`status_flag`: `confirmed` | `estimated`), segregated `match_odds_offline`, `predictions`, `evaluations`, `api_budget_usage`, `source_health_checks`.
- **Adapters (`etl/src/touchline/adapters/`)**: `football_data_co_uk`, `football_data_org`, `espn`, `openfootball`, `transfermarkt`, plus disabled-by-default `fotmob` (`ENABLE_FOTMOB=false`), `understat` (`ENABLE_UNDERSTAT=false` + weekly `reprobe()`), and budget-tracked `api_football`.
- **Canonical Entity Reconciliation**: Country-scoped exact + anti-collision alias resolver with explicit guards and audit tests for `Paris FC` vs `Paris SG`, `AC Milan` vs `FC Internazionale Milano`, `FC Cologne` vs `1. FC Köln`, and `Deportivo A Coruña` vs `La Coruna` vs `Deportivo Alavés`.
- **Chronological Elo & Inferred Availability**: Tier 1 + Tier 2 Elo (`2010/11`–`2026/27`, leak-free pre-match snapshots); inferred red-card suspensions, yellow accumulation risk, and unexplained regular-starter squad absences flagged `"estimated"`.
- **Verification**: `ruff`, `mypy --strict`, `pytest`, and zero-gap reconciliation report (`docs/reconciliation-report.md` & `.json`).

### Phase 2: Statistical Baseline Model & Backtest
- Time-decayed Dixon-Coles / bivariate Poisson (`penaltyblog`, MIT) informed by goals + `football-data.co.uk` xG (single-provider invariant) + Elo prior; tune Elo K-factor & home advantage.
- Walk-forward out-of-sample backtest across **2024/25** and **2025/26** reporting Log Loss, RPS, and Brier Score vs plain Elo baseline, with calibration plots in `/docs`.
- Offline calibration check using `match_odds_offline` (never exported to `/data/exports`).

### Phase 3: Feature Pack, Form Rating, Scorer Allocator, LLM Layer & Static Exports
- Position-peer z-score Form Rating (0–10), minutes- and recency-weighted over last 10 appearances (documented in `/docs/form-rating.md`).
- Feature pack builder, coherent scorer/minute allocator, provider-agnostic LLM narrative layer (`en`, `kk`, `ru`) with strict Pydantic validation, 1 retry, and deterministic localized fallback.
- Static JSON exporter writing to `/data/exports/` and validated via `pytest` against JSON Schemas published by Codex in `/contracts`.

### Phase 4: Editorial Frontend (`/web` — Codex Lane)
- Next.js App Router + TypeScript strict + Tailwind + shadcn/ui + Framer Motion + Recharts + `next-intl` (`en`/`kk`/`ru`), dark-first + light toggle, generated club monogram badges, WCAG AA per-club accents, graceful `"not available"` states for disabled shot/player-xG widgets, real match event timeline, Vitest + Playwright + Lighthouse >= 90.

### Phase 5: Automation, CI/CD, Polish & Deployment
- GitHub Actions (`ci.yml`, `daily-refresh.yml`, `matchday-refresh.yml`), weekly Understat re-probe, end-to-end contract verification, final `README.md`, and deployment.
