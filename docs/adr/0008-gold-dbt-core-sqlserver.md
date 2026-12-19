# ADR-0008: Gold transformations in dbt Core with the dbt-sqlserver adapter

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Gold is a Kimball star schema with tests, documentation and lineage. Transformations should be version-controlled SQL that a reviewer can read.

## Decision

1. Build gold (and the web marts) with dbt Core and the dbt-sqlserver adapter.
2. Use dbt tests for keys, ranges and relationships, dbt snapshots for SCD2, and seeds for reference data and manual overrides.

## Consequences

- dbt is the industry standard for this layer and is free.
- SQL stays SQL, so David's T-SQL experience transfers directly.

## Alternatives considered

- **Stored procedures**: no built-in testing, lineage or docs.
- **pandas**: moves set-based work out of the database and is harder to review.
