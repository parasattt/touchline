# Touchline

An editorial, fast, public read-only football match-prediction platform for Europe's top 5 domestic leagues (**Premier League**, **La Liga**, **Bundesliga**, **Serie A**, **Ligue 1**), combining a calibrated statistical baseline (Dixon-Coles / bivariate Poisson + Elo) with strictly validated server-side LLM match narratives in **English**, **Kazakh**, and **Russian**.

> **Status:** Phase 1 (ETL, SQLite warehouse, canonical entity reconciliation, Tier 1+2 Elo, inferred availability, and v1 static exports) complete on `ag/phase-1-etl`; export contracts v1 merged in [`contracts/`](contracts/). See [`docs/data-sources.md`](docs/data-sources.md), [`docs/reconciliation-report.md`](docs/reconciliation-report.md), and [`docs/COORDINATION.md`](docs/COORDINATION.md).

## Repository Structure

```text
touchline/
├── AGENTS.md              # Engineering rules, typing, testing, and data integrity standards
├── .env.example           # Required & optional environment variables (never commit .env)
├── data/
│   └── samples/           # Phase 0 live sample responses from every probed data source
├── docs/
│   └── data-sources.md    # Phase 0 recon report, 2026/27 coverage, ToS notes, entity gaps
├── etl/                   # Python 3.12 data adapters, reconciliation, DB, models, LLM layer
│   ├── probes/            # Phase 0 reconnaissance probes
│   └── tests/             # pytest verification suite
└── web/                   # Next.js (App Router) + TypeScript + Tailwind + next-intl (Phase 4)
```

## Quick Start (ETL Pipeline & Contract Validation)

```bash
cp .env.example .env
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e "./etl[dev]"

# Run the Phase 1 ETL pipeline (idempotent & resumable; writes SQLite + data/exports/)
PYTHONPATH=etl/src .venv/bin/python -m touchline.pipeline --espn-seasons 2026-27

# Optional: full 4-season deep ESPN match-summary backfill (2023-24 through 2026-27)
PYTHONPATH=etl/src .venv/bin/python -m touchline.pipeline --espn-seasons 2023-24,2024-25,2025-26,2026-27

# Lint, typecheck, and test (including JSON Schema Draft 2020-12 contract validation)
.venv/bin/ruff check --config etl/pyproject.toml etl
.venv/bin/mypy --config-file etl/pyproject.toml etl
PYTHONPATH=etl/src:. .venv/bin/pytest -v etl/tests
```

## Data Sources

See [`docs/data-sources.md`](docs/data-sources.md) for the complete, live-verified 2026/27 source matrix, rate limits, license/ToS notes, entity-mapping gaps, and substitute recommendations.

## Adding a New League / Competition

The schema is designed with `competition_id` and `competition_type` (`league` in v1; extensible to `european_cup`, `domestic_cup`, `super_cup` later). Detailed instructions for registering a new competition config and adapter mapping will be added as Phase 1 lands.

## Disclaimer

AI-generated predictions for entertainment and analysis. Not betting advice. No odds are displayed and no betting links are included.
