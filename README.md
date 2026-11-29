# Touchline

An editorial, fast, public read-only football match-prediction platform for Europe's top 5 domestic leagues (**Premier League**, **La Liga**, **Bundesliga**, **Serie A**, **Ligue 1**), combining a calibrated statistical baseline (time-decayed Dixon-Coles + Tier 1/2 chronological Elo + single-provider xG) with strictly validated server-side LLM match narratives in **English**, **Kazakh**, and **Russian**.

> **Status:** ETL, SQLite warehouse, canonical entity reconciliation, Phase 2 Dixon-Coles hybrid baseline & 2-season walk-forward backtest, Form Rating (0–10), Probable XI builder, coherent scorer/minute allocator, provider-agnostic structured-output LLM layer (`gemini-3.5-flash-lite` verified default), post-match evaluation ledger (`accuracy.json`), and GitHub Actions cron workflows are complete on `main`. See [`docs/data-sources.md`](docs/data-sources.md), [`docs/backtest-report.md`](docs/backtest-report.md), [`docs/form-rating.md`](docs/form-rating.md), [`docs/llm-model-eval.md`](docs/llm-model-eval.md), [`docs/reconciliation-report.md`](docs/reconciliation-report.md), and [`docs/COORDINATION.md`](docs/COORDINATION.md).

## Repository Structure

```text
touchline/
├── AGENTS.md                         # Engineering rules, typing, testing, issue workflow
├── .env.example                      # Required & optional env vars (never commit .env)
├── .github/workflows/
│   ├── etl-ci.yml                    # ETL CI: ruff format/lint, mypy --strict, pytest
│   ├── web-ci.yml                    # Web CI: lint, typecheck, Vitest, Playwright, build
│   ├── daily-refresh.yml             # 04:00 UTC daily ETL, predictions, eval & export
│   ├── matchday-refresh.yml          # Matchday 20–30 min lineup/result & inputs_hash sync
│   └── understat-reprobe.yml         # Weekly Monday 06:00 UTC Understat health probe
├── contracts/                        # Versioned JSON Schema Draft 2020-12 export contracts
├── data/
│   └── samples/                      # Phase 0 live sample responses
├── docs/
│   ├── data-sources.md               # Source matrix, 2026/27 coverage, HxG/AxG sanity check
│   ├── backtest-report.md            # Walk-forward 2024/25 + 2025/26 backtest & calibration
│   ├── form-rating.md                # Position-peer Form Rating (0–10) & Probable XI spec
│   ├── llm-model-eval.md             # Live 30-match x en/kk/ru LLM model benchmark & samples
│   ├── reconciliation-report.md      # Entity reconciliation audit (0 unmatched, 17/17 traps)
│   └── COORDINATION.md               # Multi-agent lane ownership and handoff log
├── etl/                              # Python 3.12 adapters, SQLite, models, LLM, exporter
│   ├── src/touchline/
│   └── tests/
└── web/                              # Next.js App Router + TypeScript + Tailwind + next-intl
```

## Quick Start (ETL, Modeling, Predictions & Contract Validation)

```bash
cp .env.example .env
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e "./etl[dev]"

# 1. Run Phase 1 ETL (idempotent & resumable; ingests data, Elo, inferred availability, exports)
PYTHONPATH=etl/src .venv/bin/python -m touchline.pipeline --espn-seasons 2026-27

# 2. Run Phase 2 strict 2-season walk-forward backtest (writes docs/backtest-report.md & plot)
PYTHONPATH=etl/src .venv/bin/python -m touchline.models.backtest --write-docs

# 3. Run Phase 3 prediction generation (en/kk/ru, cached by inputs_hash), evaluation & export
#    Uses Gemini (gemini-3.5-flash-lite verified default) with native JSON-schema structured output
#    when LLM_API_KEY is set in .env; emits a fail-loud warning if fallback rate exceeds 10%.
PYTHONPATH=etl/src .venv/bin/python -m touchline.predict_pipeline --as-of 2026-11-29 --horizon-days 18

# 3b. (Optional) Discover live models and benchmark candidates across 30 matches x en/kk/ru
PYTHONPATH=etl/src .venv/bin/python -m touchline.llm.eval_harness --list-models-only
PYTHONPATH=etl/src .venv/bin/python -m touchline.llm.eval_harness --as-of 2026-11-29 --sample-size 30 --delay-s 2.2 --output docs/llm-model-eval.md

# 4. Lint, strict typecheck, and test (including JSON Schema Draft 2020-12 contract validation)
.venv/bin/ruff format --config etl/pyproject.toml --check etl
.venv/bin/ruff check --config etl/pyproject.toml etl
.venv/bin/mypy --config-file etl/pyproject.toml etl
PYTHONPATH=etl/src:. .venv/bin/pytest -v etl/tests
```

## Data Sources (v1 Option 2 Default)

| Source | Role in v1 | Status / Rate Limit | Notes |
|---|---|---|---|
| **football-data.co.uk** | Historical Tier 1 + Tier 2 results (`2010/11`–`2026/27`), single-provider `2026/27` `HxG`/`AxG`, offline calibration odds | Public CSV, disk-cached | Sole team xG source (never mixed); odds strictly offline & never exported |
| **ESPN Public Soccer API** | Option 2 primary: `2026/27` schedules, venues, formations, lineups, sub minutes, player stats, real match events | Public JSON, disk-cached | No player xG/xA (UI displays localized `"not available"`) |
| **football-data.org v4** | Official fixtures, standings, teams, coaches | Free key (`FOOTBALL_DATA_ORG_KEY`), `6.2s` throttle | Degrades gracefully when key unset |
| **openfootball/football.json** | CC0 full-season schedule & matchweek fallback | Public domain | Handles list/dict score quirk |
| **transfermarkt-datasets** | Historical `<=2025/26` coach fallback | CC0/open archive | Never overwrites live `2026/27` coaches |
| **Internal Chronological Elo** | Daily Tier 1 + Tier 2 club strength (`2010/11`–`2026/27`) | Local compute | Replaces unreachable `api.clubelo.com`; tuned pre-test (`k=14, ha=45, rev=0.05`) |
| **Understat / FotMob** | Disabled optional `ShotDataProvider` adapters | `ENABLE_UNDERSTAT=false`, `ENABLE_FOTMOB=false` | Understat offline since `2026-11-02` (weekly re-probe); FotMob local experiments only |

See [`docs/data-sources.md`](docs/data-sources.md) for full details and empirical `HxG`/`AxG` verification.

## Automated Cron Pipelines (GitHub Actions)

Configure optional repository secrets under **Settings → Secrets and variables → Actions**:
- **Secrets:** `FOOTBALL_DATA_ORG_KEY`, `LLM_API_KEY` (and optionally `API_FOOTBALL_KEY` if upgraded).
- **Variables (optional):** `LLM_PROVIDER` (default `gemini`), `LLM_MODEL` (default `gemini-3.5-flash-lite`, overrideable to any listed model), `LLM_BASE_URL`.
- **Switching LLM providers:** OpenAI (`LLM_PROVIDER=openai`, e.g. `LLM_MODEL=gpt-4o-mini`), Anthropic (`LLM_PROVIDER=anthropic`, e.g. `LLM_MODEL=claude-haiku-4-5`), and OpenAI-compatible endpoints (`LLM_PROVIDER=openai_compatible` + `LLM_BASE_URL`) are supported out of the box with native structured-output JSON schema mode; see [`docs/llm-model-eval.md`](docs/llm-model-eval.md).
- **Fail-loud observability & cost guard:** Every run writes model used, API calls made, cache hits, and fallback counts to `$GITHUB_STEP_SUMMARY` and emits a `::warning::` annotation if the fallback rate exceeds `10%`. `inputs_hash` excludes volatile fields and buckets kickoff timing into `pre_24h` / `t24h` / `t1h` windows so 20–30 min matchday crons never regenerate unchanged fixtures.

Workflows:
- **`.github/workflows/daily-refresh.yml`** (`04:00 UTC` daily): Full strict ETL + Elo + availability + 18-day prediction refresh + post-match evaluation + contract validation.
- **`.github/workflows/matchday-refresh.yml`** (every 20 min Fri–Mon `11–22 UTC`, every 30 min Tue–Thu `17–22 UTC`): Incremental lineup/result polling + T-24h/T-1h `inputs_hash`-cached prediction refresh + immediate evaluation of finished matches.
- **`.github/workflows/understat-reprobe.yml`** (`06:00 UTC` Mondays): Non-destructive Understat upstream health re-probe.

## Adding a New League or Competition

Touchline's schema (`competitions`, `matches`) carries `competition_id` and `competition_type` (`league`, `european_cup`, `domestic_cup`, `super_cup`) so new domestic leagues or cup competitions can be added without breaking existing tables:

1. **Register competition metadata** in [`etl/src/touchline/config.py`](etl/src/touchline/config.py): add a `CompetitionConfig` entry (setting `competition_id`, `code`, `country_code`, `competition_type`, `tier`, and source mappings such as `football_data_co_uk_code`, `espn_slug`, `football_data_org_code`, `openfootball_file`).
2. **Add canonical clubs & aliases** in [`etl/src/touchline/reconciliation/canonical_clubs.py`](etl/src/touchline/reconciliation/canonical_clubs.py): register each club's canonical slug, short name, TLA, primary color, search aliases, and any cross-source name variants; add collision traps to `etl/tests/test_reconciliation.py`.
3. **Update export contract enum** (Codex lane): open a cross-lane GitHub Issue labelled `agent:codex` + `from:antigravity` to add the new competition code to `contracts/definitions.json#/$defs/league` (and `competition_type` if adding cups).
4. **Verify end-to-end**: run `python -m touchline.pipeline --as-of YYYY-MM-DD` in strict mode (confirming 0 unmatched clubs/matches in `docs/reconciliation-report.md`), then run `python -m touchline.predict_pipeline` and `pytest -v etl/tests`.

## Disclaimer

AI-generated predictions for entertainment and analysis. Not betting advice. No bookmaker odds are displayed and no betting links are included.
