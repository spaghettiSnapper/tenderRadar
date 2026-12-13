# ADR-0016: Keep every OCDS release in bronze and silver, not only compiled records

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

OCDS publishes each notice as a release; a record compiles all releases of one procurement (ocid) into a current view and loses the intermediate states. Extensions, value changes and terminations are only visible by comparing releases.

## Decision

1. Bronze and silver keep every release. Records are fetched only to check a compile.
2. Gold derives contract changes by comparing consecutive releases with `LAG()` in dbt (ADR-0019).

## Consequences

- "How often does this buyer extend?" becomes answerable.
- More rows in silver, which is acceptable at this volume.

## Alternatives considered

- **Compiled records only**: simpler, but loses the change history the radar depends on.
