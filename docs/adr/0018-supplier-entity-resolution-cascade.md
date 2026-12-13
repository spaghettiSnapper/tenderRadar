# ADR-0018: Supplier entity resolution as a cascade, favouring precision over recall

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The same supplier appears under GB-COH, GB-CFS, GB-FTS and GB-PPON identifiers, or under a name only; most FTS suppliers lack organisation identifiers. A false merge corrupts incumbent re-award rates and health checks; a missed match only leaves a supplier unlinked.

## Decision

1. Resolve each supplier mention cheapest and most certain first: Companies House numbers (all UK); identifier propagation (all UK); name and postcode matching (niche only); Companies House search (niche residue only); manual overrides as a dbt seed.
2. Auto-accept at 0.95 or more with postcode agreement; send 0.85 to 0.95 to a review queue; leave lower scores unresolved.
3. Target precision of 98% or better on a labelled set of about 200 pairs; track the share of niche award value resolved.

## Consequences

- Reviewed matches survive rebuilds via the overrides seed.
- Non-company suppliers (councils, NHS trusts, charities) are typed and excluded from health checks.

## Alternatives considered

- **A probabilistic library such as Splink in v1**: more power than the volume needs, and harder to explain.
- **Companies House search for every mention**: exceeds the rate limit.
