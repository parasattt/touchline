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

Work in separate clones and follow the lane ownership, Git protocol, and GitHub Issues workflow below and in [`docs/COORDINATION.md`](docs/COORDINATION.md).

## Issue workflow

- **Source of truth**: GitHub Issues are the source of truth for all tasks. Each issue has **exactly one** `agent:*` label (`agent:antigravity` or `agent:codex`).
- **Session start**: Sync with `origin`, read `AGENTS.md`, and list open issues with your `agent:*` label and `status:ready`, ordered by issue ID. If an issue's `"Depends on"` issues are all closed (and merged to `main`), flip it from `status:blocked` to `status:ready`. Take the lowest ready issue. If none are ready, report and stop.
- **Claim**: Comment `claimed` on the issue and switch its label from `status:ready` to `status:in-progress`.
- **Branch & PR**: Work on `ag/issue-<N>-<slug>` (Antigravity) or `codex/issue-<N>-<slug>` (Codex). Work one issue at a time, open one PR per issue, and include `Closes #N` in the PR body.
- **Lane boundaries & cross-lane requests**: Stay strictly in your lane:
  - **Antigravity**: `/etl`, `/data`, `docs/data-sources.md` (and ETL/model/export docs).
  - **Codex**: `/web`, `/contracts`.
  - **Temporary human-approved `/web` lane waiver (`[D1]`–`[D3]`, issues `#74`–`#76`, concluded upon `#76` merge)**: For `[D1]`–`[D3]` (`#74`, `#75`, `#76`), the human waived the `/web` lane restriction for Antigravity while keeping `/contracts` and `/etl` off-limits and requiring `needs-human` on every design PR. Starting with `#77` (`[D4]`), `/web` ownership returns to **Codex (`agent:codex`)**; every remaining design PR (`[D4]`) still carries `needs-human` (no self-merge).
  - If you need a change in the other lane, open a GitHub Issue with the **other** agent's `agent:*` label plus `from:<you>` (`from:antigravity` or `from:codex`), and mark your own issue `status:blocked` if it depends on that change.
- **Done**: Acceptance criteria met + lint/typecheck/tests pass + PR opened (`Closes #N`). Once all required CI checks pass green (and the issue is not labelled `needs-human`), the agent may merge its own PR (`gh pr merge --merge --delete-branch`), pull `main`, and flip any downstream issues whose `"Depends on"` issues are all closed from `status:blocked` to `status:ready`. Keep at most 2 open PRs per agent.
- **Human-gated issues**: For issues labelled `needs-human`, stop and ask the human before implementing or merging.
- **Offline agent (Codex)**: If Codex is running in an offline sandbox without network access, it commits locally on `codex/issue-<N>-<slug>` and hands the human the exact push commands, PR body, and issue comments as plain text; if Codex has network access enabled, it follows the same PR + green-CI self-merge flow.
