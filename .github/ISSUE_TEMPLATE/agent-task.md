---
name: Agent task
about: Structured task issue for Antigravity CLI or Codex CLI
title: "[ID] Short imperative task title"
labels: []
assignees: []
---

## Context
Why this task exists, relevant phase/lane context, and links to docs or prior issues/PRs.

## Scope
Concrete deliverables and file paths strictly within the owning agent's lane.

## Acceptance criteria
- [ ] Measurable, verifiable acceptance criterion.

## Depends on
None (or list `Depends on #N`).

## Out of scope
Explicit boundaries and work belonging to other issues or the other agent's lane.

## Definition of done
- [ ] All acceptance criteria met without inventing or silently dropping data.
- [ ] Relevant lint, typecheck, and automated tests pass.
- [ ] One PR opened on `ag/issue-<N>-<slug>` or `codex/issue-<N>-<slug>` with `Closes #N` in the PR body and label `needs-human` on the PR.
- [ ] Never merge your own PR; leave clear verification and data-gap notes.
