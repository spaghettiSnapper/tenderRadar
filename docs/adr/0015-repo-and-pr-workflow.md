# ADR-0015: Small reviewed PRs with CLAUDE.md, docs/interview/ and docs/course/

- Status: Accepted (repository visibility superseded by ADR-0027)
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The project is built by Claude Code and reviewed by David, who wants to learn from each change and be able to explain it in interviews. The original decision also made the repository private.

## Decision

1. Work arrives as small PRs, each reviewable in about 10 minutes, following the build plan.
2. `CLAUDE.md` holds the working rules; `docs/course/` holds concept notes; `docs/interview/` holds interview answers.
3. The repository visibility part of this decision (private) is superseded by ADR-0027, which made the repository public. The workflow part stands.

## Consequences

- Every change is reviewed and explained.
- Raw data never lives in the repo, whatever its visibility (ADR-0022).

## Alternatives considered

- **Large feature PRs**: too big to review and learn from.
- **Private repo**: originally chosen; reversed in ADR-0027 for free rulesets, environment approvals and portfolio visibility.
