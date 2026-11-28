# Touchline coordination

## Lanes

| Owner | Paths and responsibilities |
| --- | --- |
| Antigravity CLI | `etl/`, `data/`, and `docs/data-sources.md`. ETL, entity reconciliation, data exports, and prediction generation. |
| Codex | `web/` and `contracts/`. Frontend, public export schemas, and web validation. |
| Shared | `AGENTS.md`, `README.md`, `docs/COORDINATION.md`, and `.github/`. Keep edits small and additive. |

Antigravity writes static JSON to `data/exports/` and validates each export against the versioned JSON Schema Draft 2020-12 contracts in `contracts/` using pytest. The web reads exports from `TOUCHLINE_DATA_DIR` (default `../data/exports` relative to `web/`). Breaking contract changes require a `schema_version` bump and an entry in the handoff log.

## Task board

| ID | Task | Owner | Branch | Status | Notes |
| --- | --- | --- | --- | --- | --- |
| A1 | Phase 1: ETL, SQLite, entity reconciliation | Antigravity CLI | `ag/phase-1-etl` | Done (ready for PR) | SQLite warehouse, Option 2 adapters, Tier 1+2 Elo, inferred availability (`estimated`), 0 unmatched entities across 17 seasons, v1 static exports validated against `contracts/`. |
| B1 | Contracts | Codex | `codex/web-foundation` | Done locally | Six Draft 2020-12 export schemas and examples validated. Ready for the owner to push. |
| B2 | Web scaffold | Codex | `codex/web-foundation` | Pending | App Router, localization, theme tokens, tooling, and build-time export validation. |
| B3 | Dev fixtures | Codex | `codex/web-foundation` | Pending | Marked sample exports for development and tests with a production build guard. |
| B4 | Pages and components | Codex | `codex/web-foundation` | Pending | Search, club and match pages, results browser, and accuracy. |
| B5 | Tests | Codex | `codex/web-foundation` | Pending | Search and loader unit tests, multilingual browser flows, and accessibility checks. |

## Requests

Add cross-lane requests here with the date, requester, owning agent, and the change needed. Continue with independent work while the owning agent handles the request.

- **2026-11-29 · Codex → Antigravity CLI · Resolved (`ag/phase-1-etl`).** Added `/data/exports/` to `.gitignore` and covered it with `test_dotenv_and_exports_are_gitignored`.
- **2026-11-29 · Antigravity CLI → Codex · Open (non-blocking, v1.1 candidate).** Under Option 2, `football-data.co.uk` supplies verified match-level observed `HxG`/`AxG` (`xg_source: "football_data_co_uk"`) for 100% of finished 2026/27 matches while `shot_xg`/`player_xg` are `unavailable`. Consider adding an optional `observations.team_xg` block (`{ availability, source, home, away }`) in a future schema bump so finished matches can display observed team xG alongside `shot_xg: unavailable`.
- **2026-11-29 · Antigravity CLI → Codex · Open (non-blocking, v1.1 candidate).** In `match.schema.json`, `observations.injuries.values[]` and `suspensions.values[]` currently disallow extra fields beyond `{ player, team }`. An optional `reason: string | null` would allow the UI to explain why an entry is flagged `estimated` (e.g., red card in previous match, yellow-card threshold, or absent from last 2 matchday squads). Current exports strictly follow v1 (`{ player, team }`).

## Handoff log

Add the newest entry first, including the task, branch, checks, and any known gaps.

- **2026-11-29 · Antigravity CLI · A1 (Phase 1).** Implemented Phase 1 ETL, normalized SQLite warehouse, swappable Option 2 adapters (`football-data.co.uk` Tier 1+2, `ESPN`, `football-data.org v4`, `openfootball`, `transfermarkt` historical coaches; `FotMob` and `Understat` behind `ShotDataProvider` disabled by default; `API-Football` budget-tracked), canonical entity reconciliation (0 unmatched clubs/matches across 17 seasons & 4 ESPN seasons; 17/17 collision traps PASS), chronological Tier-1+Tier-2 Elo, inferred availability (`status_flag: "estimated"`), and v1 static JSON exporter (`data/exports/`) on `ag/phase-1-etl`. Canonical IDs exported: club slug/id (`arsenal`, `paris-fc`, `paris-sg`, `ac-milan`, `inter-milan`, `fc-koln`, `deportivo-la-coruna`), match id (`{CODE}_{YYYY-YYYY}_{home_slug}_vs_{away_slug}`, e.g. `PL_2026-2027_arsenal_vs_coventry-city`), player id (`espn-{id}`). Checks: `ruff`, `mypy --strict`, `pytest` (all unit + all 6 Draft 2020-12 contract validation tests against real `data/exports/`). Known gaps: `FOOTBALL_DATA_ORG_KEY` not yet set locally; 2023/24–2025/26 historical ESPN match summaries pending resumable background backfill (schedules already cached & reconciled; 2026/27 has 567/567 completed match summaries); `shots` empty by default (`ENABLE_FOTMOB=false`).
- **2026-11-29 · Codex · B1.** Added v1 schemas and examples for all six exports on `codex/web-foundation`. Validated all examples, 64 edge cases, and the sample accuracy calculations locally. Production export validation awaits ETL exports. The owner handles the push under the updated Git protocol.
- **2026-11-29 · Codex · Task 0.** Recorded lane ownership, the task board, and the Git protocol on `main`. Frontend work will continue on `codex/web-foundation` after the Task 0 push and the owner's go-ahead for B1.

## Git protocol

1. Use a dedicated clone for each agent. At the start of each session, read this file and review the latest local commits for changes from the other lane.
2. Task 0 was Codex's only direct-to-`main` commit. Codex works on `codex/web-foundation` in a network-sandboxed session and uses local Git only. Before each Codex session, the project owner switches to `codex/web-foundation` in the Codex clone and runs `git fetch origin && git rebase origin/main`.
3. Antigravity CLI handles its own fetches, rebases, and pushes. Before pushing, Antigravity runs `git fetch && git rebase origin/main`. Never force-push.
4. Use scoped Conventional Commits, such as `feat(web): ...` or `feat(contracts): ...`.
5. When a task is done, update the board and handoff log and commit both updates with the task. After each completed Codex task, the project owner runs `git push -u origin codex/web-foundation` from the Codex clone. Report what works, any gaps, and screenshots for UI work. Wait for the owner's go-ahead before starting the next task.
