# ADR-0001: Record architecture decisions as ADRs in docs/adr/

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Decisions on a solo project get forgotten, and an interviewer will ask why a tool or pattern was chosen. A design document drifts from the code; a wiki lives apart from it.

## Decision

1. Each significant decision is a short Markdown file in `docs/adr/`, numbered `NNNN-title.md`, using `docs/adr/template.md`.
2. ADRs are never deleted. A changed decision gets a new ADR, and the old one is marked `Superseded by ADR-NNNN`.
3. A new ADR starts as Proposed and becomes Accepted when David agrees in review.
4. Tender Radar starts a fresh sequence; decisions from the earlier Locost design are not carried over as files.

## Consequences

- The reasoning is versioned with the code and reviewed in the same PR.
- `docs/adr/README.md` must be kept up to date as the index.

## Alternatives considered

- **Wiki page**: separate from the code, not reviewed with it.
- **Design document only**: drifts, and loses the history of why a decision changed.
