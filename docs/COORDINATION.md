# Touchline coordination

## Lanes

| Owner | Paths and responsibilities |
| --- | --- |
| Antigravity CLI (`agent:antigravity`) | `etl/`, `data/`, and `docs/data-sources.md`. ETL, entity reconciliation, static data exports, modeling, and prediction generation. |
| Codex (`agent:codex`) | `web/` and `contracts/`. Frontend, public export schemas, and web validation. |
| Shared | `AGENTS.md`, `README.md`, `docs/COORDINATION.md`, and `.github/`. Keep edits small and additive. |

Antigravity writes static JSON to `data/exports/` (gitignored) and validates each export against the versioned JSON Schema Draft 2020-12 contracts in `contracts/` using `pytest`. The web reads exports from `TOUCHLINE_DATA_DIR` (default `../data/exports` relative to `web/`). Breaking contract changes require a `schema_version` bump and an entry in the handoff log.

## Task board (GitHub Issues)

**GitHub Issues are now the single source of truth** for all tasks, status transitions, and dependencies. See the full protocol in [`AGENTS.md`](../AGENTS.md#issue-workflow).

Quick commands to inspect the board:
```bash
# Antigravity ready queue (lowest issue number first)
gh issue list --state open --label "agent:antigravity" --label "status:ready" --json number,title,labels

# Codex ready queue (lowest issue number first)
gh issue list --state open --label "agent:codex" --label "status:ready" --json number,title,labels

# Blocked issues awaiting dependencies
gh issue list --state open --label "status:blocked" --json number,title,labels
```

## Cross-lane requests

The markdown "Requests" list is retired. **If you need a change in the other agent's lane**:
1. Open a GitHub Issue with the **other** agent's `agent:*` label plus `from:<you>` (`from:antigravity` or `from:codex`) and `status:ready`.
2. If your current issue depends on that cross-lane change, add `Depends on #<M>` to your issue and flip your issue to `status:blocked`.
3. Never directly edit files in the other agent's lane.

## Handoff log

Add the newest entry first, including the issue/PR number, branch, checks, and any known gaps.

- **2026-11-29 · Antigravity CLI · Issues setup (`ag/issues-setup`).** Configured GitHub labels (`agent:*`, `phase:1..5`, `status:*`, `needs-human`, `from:*`, `area:*`), issue & PR templates under `.github/`, `AGENTS.md` Issue workflow, and seeded all Phase 1–5 issues (`[A1]`–`[A15]`, `[C0]`–`[C11]`) on GitHub Issues.
- **2026-11-29 · Antigravity CLI · Phase 1 (`ag/phase-1-etl`).** Implemented SQLite warehouse, Option 2 adapters (`football-data.co.uk` Tier 1+2, `ESPN`, `football-data.org`, `openfootball`, `transfermarkt`; `FotMob` & `Understat` disabled by default behind `ShotDataProvider`), canonical entity reconciliation (0 unmatched across 17 seasons, 17/17 collision traps pass), Tier 1+2 Elo, inferred availability (`estimated`), and v1 static JSON exporter validated against `/contracts` (`28/28 pytest`, `ruff`, `mypy --strict`).
- **2026-11-29 · Codex · B1 / `[C0]` (PR #1, merged `e0f6152`).** Added v1 Draft 2020-12 schemas and examples for all six exports under `contracts/`.
- **2026-11-29 · Codex · Task 0 (`ce12e8a`).** Established initial lane ownership and Git protocol on `main`.

## Git protocol

1. Use a dedicated clone for each agent. At the start of each session, sync with `origin`, read `AGENTS.md`, and inspect open GitHub Issues for your `agent:*` label.
2. Never commit directly to `main`. Branch from `origin/main` as `ag/issue-<N>-<slug>` or `codex/issue-<N>-<slug>` (one issue per branch, one PR per issue, `Closes #N` in the PR body).
3. Before every push, run `git fetch && git rebase origin/main`. Never force-push.
4. Use scoped Conventional Commits, such as `feat(etl): ...`, `feat(web): ...`, `feat(contracts): ...`, or `chore(github): ...`.
5. When done: acceptance criteria met + lint/typecheck/tests pass + PR opened + label `needs-human` on the PR. At most 2 open PRs per agent, and never merge your own PR.
6. Codex runs without network access: it commits locally and hands the human the exact push commands, PR body, and issue comments as plain text.
