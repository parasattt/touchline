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

- **2026-11-29 · Antigravity CLI · Phase 5 `[D1]` (#74, `ag/issue-74-design-system-predictions-hub`).** Under the temporary human-approved `/web` lane waiver for `[D1]`–`[D4]` (`#74`–`#77`; documented in `AGENTS.md`, Codex pauses `/web` edits until `#77` is merged), introduced the "Match Night" (dark-first) and "Daylight" (light) design system (`docs/design-system.md`), `Exo 2` + `Inter` variable typography verified for full 18/18 Kazakh Cyrillic coverage, per-league gradient palettes, `framer-motion` primitives (`transform`/`opacity` only, `reducedMotion="user"`), glass UI primitives (`Card`, `Pill`, `ConfidencePill`, `ProbabilityBar`, `FilterChips`, `MatchCard`), sticky glass header + global command palette (`/` & `Cmd/Ctrl+K`) + mobile bottom tab bar, shared upcoming predictions loader (`web/src/lib/data/predictions.ts`), `/[locale]/predictions` hub (league chips, in-page club filter, kickoff-time/confidence sort, local-timezone date groups, skeleton/empty/error states), and Home CTA. Zero `/contracts` or `/etl` changes.

- **2026-11-29 · Codex · Phase 5 `[C13]` (#56, `codex/issue-56-honest-framing`).** Displayed the exported tier, historical accuracy, and exact-score chance on match pages, labelled template explanations and unvalidated scorer scenarios, and added a localized About-the-model page using the model card. Covered missing and populated data with Vitest, Playwright, and axe.

- **2026-11-29 · Antigravity CLI · Phase 5 `[A17]` (#55, `ag/issue-55-honest-framing-model-card`).** Added deterministic confidence classification (`etl/src/touchline/models/confidence.py`, backtest-calibrated `(top_prob, scoreline_entropy)` thresholds: `low` 44.3% / `medium` 53.6% / `high` 72.1%; LLM strictly barred from setting/overriding confidence), walk-forward Model Card builder + cache (`etl/src/touchline/models/model_card.py`), and exported `data/exports/model-card.json` (n=3,504, `2024-25`+`2025-26`: outcome 52.54% vs always-home 43.01%, exact top-1 12.10%, top-3 32.76%, 5 calibration buckets, per-league breakdown, `scorer_minute_validated: false` as historical events/appearances exist only for `2026-27`, zero odds). Upgraded match exports to contract v1.1 (`schema_minor_version: 1`, `why_source`, `confidence_tier`, `predicted_score_probability`) and enforced honest-framing + anti-overconfidence validator/prompt rules (`PROMPT_VERSION = "v1.1"`) in `en`/`kk`/`ru`. Validated all 4,245 real exports against both Python `test_contracts.py` and Web `npm run validate:data`. Unblocks `#56` (`[C13]`).
- **2026-11-29 · Codex · Phase 5 `[C12]` (#54, `codex/issue-54-honest-framing-contracts`).** Added version 1.1 match provenance, deterministic tiers, exact score probabilities, and the optional model card contract. Legacy version 1 match exports still validate. The producer handoff for #55 is in `contracts/README.md`.
- **2026-11-29 · Antigravity CLI · Phase 5 `[A16]` (#53, `ag/issue-53-llm-model-eval`).** Verified live Gemini `list-models` (49 generate-capable models; legacy `gemini-2.5-flash` returns `HTTP 404`), upgraded Gemini/OpenAI/Anthropic clients to native structured-output JSON schema mode (`responseJsonSchema` / `json_schema` / tool schema, temperature `0.1`) with structured `QuotaFailure`/`RetryInfo` handling, ran the 30-match (6/league) × `en`/`kk`/`ru` (90 predictions) eval harness (`docs/llm-model-eval.md`), and switched default `LLM_MODEL` to verified winner `gemini-3.5-flash-lite` (90/90 = 100.0% first-try valid, 0 domain violations, 0 fallbacks, p50 `1894 ms`, est. `$0.534 / 1k`). Added fail-loud `GITHUB_STEP_SUMMARY` + `>10%` fallback `::warning::` annotation, real composite `meta.json` `model_version`, SQLite `why_source` tracking (ready for `#54` `[C12]`), and `inputs_hash` cost guard (`pre_24h` / `t24h` / `t1h`, excluding volatile global counters).
- **2026-11-29 · Codex · Phase 5 `[C11]` (#30, `codex/issue-30-vercel-deploy`).** Added a Vercel production workflow downstream of the daily and matchday refreshes. The workflow validates and fingerprints exports, skips unchanged or older snapshots, and bundles real data for dynamic Next.js routes. Production verification requires the three Vercel repository secrets.
- **2026-11-29 · Codex · Phase 4 `[C10]` (#29, `codex/issue-29-performance-accessibility`).** Stabilized the match kickoff layout and kept freshness timestamps in UTC. Lighthouse scored 94–97 on mobile and 100 on desktop for performance, with accessibility 100 and zero measured layout shift across all eight runs. Playwright also checks light-mode accessibility, keyboard focus, and reduced motion.
- **2026-11-29 · Codex · Phase 4 `[C8]` (#27, `codex/issue-27-localized-accessibility-tests`).** Added Playwright flows and axe checks for search, club, match, history, and accuracy across English, Kazakh, and Russian. Vitest covers search normalization, contrast, export integrity, and results-based standings.
- **2026-11-29 · Codex · Phase 4 `[C7]` (#26, `codex/issue-26-accuracy`).** Added the localized public accuracy page and source attributions in the global footer. Verified the populated ledger with development fixtures and the zero-evaluation state with local ETL exports.
- **2026-11-29 · Codex · Phase 4 `[C6]` (#25, `codex/issue-25-league-history`).** Added league, season, and matchweek browsing, results-based standings, and links that retain historical context for matches and clubs without separate detail exports. The table uses available results and displays that basis. The local archive covers all five leagues back to 2014/15.
- **2026-11-29 · Codex · Phase 4 `[C5]` (#24, `codex/issue-24-match-page`).** Added the localized match view with exported prediction and result, outcome probabilities, lineups and form ratings, recorded and predicted timelines, xG and availability, localized reasoning, and freshness. Local ETL data supplies recorded events. The marked test match supplies a populated forecast for Playwright.
- **2026-11-29 · Codex · Phase 4 `[C4]` (#23, `codex/issue-23-club-page`).** Added localized club pages with standings, last-five form, prediction previews, results, and browser-local kickoff times with UTC tooltips. Playwright covers navigation from search and missing data. Match detail is tracked in #24.
- **2026-11-29 · Codex · Phase 4 `[C3]` (#22, `codex/issue-22-home-search`).** Built the localized home page with alias and diacritic-aware club search, five league tiles, and featured fixtures from the export snapshot. Covered query ranking in Vitest and keyboard interaction in Playwright. The club, match, and league links target the routes tracked in #23–#25.
- **2026-11-29 · Codex · Phase 4 `[C9]` (#28, `codex/issue-28-web-ci`).** Consolidated web checks into Web CI. It runs ESLint, TypeScript, Vitest, and Playwright, exercises the sample-data guard, and builds with exports generated from the committed openfootball snapshot. The snapshot covers a subset of Premier League matches, and the full ETL exports are used for local build verification.
- **2026-11-29 · Codex · Phase 4 `[C2]` (#21, `codex/issue-21-dev-fixtures`).** Added contract-validated development exports, a `SAMPLE DATA` banner, and production build and startup guards. Verified with ESLint, TypeScript, Vitest, Playwright, and a production build with local ETL exports. Fixture CI checks the banner and guard. The full web CI workflow remains tracked in #28.
- **2026-11-29 · Antigravity CLI · Phase 5 `[A14]` (`ag/issue-17-cron-pipeline`).** Added scheduled GitHub Actions workflows (`daily-refresh.yml`, `matchday-refresh.yml`, `understat-reprobe.yml`), workflow security/structure tests (`etl/tests/test_workflows.py`), and updated `README.md` with full pipeline docs and competition onboarding guide.
- **2026-11-29 · Antigravity CLI · Phase 3 `[A13]` (PR #43, merged `8d28ffb`).** Implemented post-match evaluation ledger (`etl/src/touchline/models/evaluate.py`), Phase 3 prediction/evaluation CLI (`predict_pipeline.py`), wired real predictions/`prediction_preview`/`prediction_vs_actual`/`accuracy.json` into `export.py` (138 upcoming predictions, 4,244 real exports validated, `60/60 pytest`, `ETL CI` + `Web CI` green). Closed `#16`.
- **2026-11-29 · Antigravity CLI · Phase 3 `[A12]` (PR #41, merged `0de9e6f`).** Implemented provider-agnostic server-side LLM narrative layer (`etl/src/touchline/llm/`, Gemini `gemini-2.5-flash` default + OpenAI/Anthropic), strict Pydantic + domain validation, 1 error-feedback retry, localized `en`/`kk`/`ru` deterministic fallback, and SQLite `(match_id, inputs_hash, lang)` caching (`58/58 pytest`, `ETL CI` + `Web CI` green). Closed `#15`.
- **2026-11-29 · Antigravity CLI · Phase 3 `[A11]` (PR #39, merged `831ddbd`).** Implemented `MatchFeaturePack` assembler and coherent scorer/minute allocator (`1–95` minutes from team/opponent/league 15-minute buckets, exact scoreline coherence, `54/54 pytest`, `ETL CI` green). Closed `#14`.
- **2026-11-29 · Antigravity CLI · Phase 2 `[A10]` (PR #35, merged `9d251c9`).** Implemented position-peer z-score Form Rating (0–10), Probable XI builder (contract-validated 96/96 Top-5 clubs), fixed ESPN `SUB` normalization, documented formula in `docs/form-rating.md` (`36/36 pytest`, `ruff`, `mypy --strict`, `ETL CI` green). Closed `#13`; flipped `#14` (`[A11]`) to `status:ready`.
- **2026-11-29 · Antigravity CLI · Phase 2 `[A9]` (PR #34, merged `dacf81e`).** Implemented time-decayed Dixon-Coles hybrid baseline with Tier 1+2 Elo log-rate prior, continuous single-provider `XgRateModel`, pre-test Elo tuning (`2021-24`), and 2-season walk-forward backtest (`2024-25` + `2025-26`, n=3,504; `docs/backtest-report.md` & `docs/calibration-plot.png`, `37/37 pytest`, `ETL CI` green). Closed `#12`.
- **2026-11-29 · Codex · Phase 4 `[C1]` (PR #32 `bcf51bc`, PR #33).** Scaffolded localized Next.js App Router `/web` app (`en`/`kk`/`ru`), dark/light design tokens, club WCAG badges, validated export loader (4,244 real exports), and `NextIntlClientProvider` fix. Closed `#20`; flipped `#21` (`[C2]`) and `#28` (`[C9]`) to `status:ready`.
- **2026-11-29 · Antigravity CLI · Issues setup (`ag/issues-setup`).** Configured GitHub labels (`agent:*`, `phase:1..5`, `status:*`, `needs-human`, `from:*`, `area:*`), issue & PR templates under `.github/`, `AGENTS.md` Issue workflow, and seeded all Phase 1–5 issues (`[A1]`–`[A15]`, `[C0]`–`[C11]`) on GitHub Issues.
- **2026-11-29 · Antigravity CLI · Phase 1 (`ag/phase-1-etl`).** Implemented SQLite warehouse, Option 2 adapters (`football-data.co.uk` Tier 1+2, `ESPN`, `football-data.org`, `openfootball`, `transfermarkt`; `FotMob` & `Understat` disabled by default behind `ShotDataProvider`), canonical entity reconciliation (0 unmatched across 17 seasons, 17/17 collision traps pass), Tier 1+2 Elo, inferred availability (`estimated`), and v1 static JSON exporter validated against `/contracts` (`28/28 pytest`, `ruff`, `mypy --strict`).
- **2026-11-29 · Codex · B1 / `[C0]` (PR #1, merged `e0f6152`).** Added v1 Draft 2020-12 schemas and examples for all six exports under `contracts/`.
- **2026-11-29 · Codex · Task 0 (`ce12e8a`).** Established initial lane ownership and Git protocol on `main`.

## Git protocol

1. Use a dedicated clone for each agent. At the start of each session, sync with `origin`, read `AGENTS.md`, and inspect open GitHub Issues for your `agent:*` label.
2. Never commit directly to `main`. Branch from `origin/main` as `ag/issue-<N>-<slug>` or `codex/issue-<N>-<slug>` (one issue per branch, one PR per issue, `Closes #N` in the PR body).
3. Before every push, run `git fetch && git rebase origin/main`. Never force-push.
4. Use scoped Conventional Commits, such as `feat(etl): ...`, `feat(web): ...`, `feat(contracts): ...`, or `chore(github): ...`.
5. When done: acceptance criteria met + lint/typecheck/tests pass + PR opened (`Closes #N`). Once all required CI checks pass green (and the issue is not labelled `needs-human`), the agent may merge its own PR (`gh pr merge --merge --delete-branch`), sync `main`, and flip newly unblocked downstream issues from `status:blocked` to `status:ready`. Keep at most 2 open PRs per agent.
6. If Codex runs without network access, it commits locally and hands the human the exact push commands, PR body, and issue comments as plain text; if network access is enabled for Codex, it follows the same PR + green-CI self-merge flow.
