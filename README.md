# Touchline

An editorial, fast, public read-only football match-prediction platform for Europe's top 5 domestic leagues (**Premier League**, **La Liga**, **Bundesliga**, **Serie A**, **Ligue 1**), combining a calibrated statistical baseline (Dixon-Coles / bivariate Poisson + Elo) with strictly validated server-side LLM match narratives in **English**, **Kazakh**, and **Russian**.

> **Status:** Phase 0 (Reconnaissance) complete. See [`docs/data-sources.md`](docs/data-sources.md) for live 2026/27 probe findings and [`AGENTS.md`](AGENTS.md) for engineering rules.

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

## Quick Start (Phase 0 Recon)

```bash
cp .env.example .env
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e "./etl[dev]"

# Run all data-source probes
PYTHONPATH=. .venv/bin/python -m etl.probes.run_all_probes

# Lint, typecheck, and test
.venv/bin/ruff check etl
.venv/bin/mypy etl
.venv/bin/pytest etl
```

## Data Sources

See [`docs/data-sources.md`](docs/data-sources.md) for the complete, live-verified 2026/27 source matrix, rate limits, license/ToS notes, entity-mapping gaps, and substitute recommendations.

## Adding a New League / Competition

The schema is designed with `competition_id` and `competition_type` (`league` in v1; extensible to `european_cup`, `domestic_cup`, `super_cup` later). Detailed instructions for registering a new competition config and adapter mapping will be added as Phase 1 lands.

## Disclaimer

AI-generated predictions for entertainment and analysis. Not betting advice. No odds are displayed and no betting links are included.
