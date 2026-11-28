# ENGINEERING RULES

These engineering rules govern all code, data pipelines, models, tests, and documentation in this repository.

## Typing & Code Quality
- **TypeScript**: Strict mode (`"strict": true`) everywhere in `/web`. No `any` escapes without documented justification.
- **Python**: Fully typed in `/etl`, enforced with `ruff` (lint + format) and `mypy` (strict typing checks).

## Testing
- **Python (`/etl`)**: `pytest` covering ETL adapters, entity reconciliation, statistical models, feature packs, and LLM JSON schema validation.
- **Web (`/web`)**: `Vitest` for unit/component tests and `Playwright` for end-to-end flows (club search, club page, match page).
- Run the relevant test suite at the end of every phase and verify all checks pass before moving on.

## Secrets & Environment
- Secrets are supplied **only** via environment variables.
- Maintain `.env.example` with every required and optional variable documented.
- **Never** commit API keys, tokens, or `.env` files to git.

## Data Integrity & Observability
- Log explicit data-quality warnings for missing fields, anomalous values, or unmatched entities.
- **Never** silently drop rows.
- Fail loudly in CI on schema errors, broken invariants, or reconciliation regressions.
- **Never invent data** or silently fall back to mock data. If data is unavailable, the UI must explicitly display `"not available"` (localized).

## Source Hygiene & Politeness
- Every external data source lives behind its own adapter interface so any source can be swapped cleanly.
- Cache raw responses on disk; ETL must be idempotent and resumable.
- Enforce source rate limits strictly (e.g., 6 s throttle for `football-data.org`, 1–2 s between Understat requests, aggressive caching + daily request budget counter for API-Football), use exponential backoff, and send an identifying `User-Agent`.
- LLM calls run **only** server-side inside the pipeline, never in the browser. Odds are offline calibration features only and are never displayed.

## Git & Documentation
- Use small commits with Conventional Commit messages (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`).
- Keep `README.md` up to date with setup instructions, the data-source table, how to run the pipeline, and how to add a new league/competition.

## Multi-agent protocol

Work in separate clones and follow the lane ownership, task board, and Git protocol in [`docs/COORDINATION.md`](docs/COORDINATION.md). Use its Requests section for changes needed in another agent's lane and its Handoff log for completed work.
