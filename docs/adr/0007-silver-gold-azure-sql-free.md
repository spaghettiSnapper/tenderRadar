# ADR-0007: Silver and gold: Azure SQL Database free offer

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Silver and gold need a relational engine that dbt supports and that plays to David's T-SQL strength. The Azure SQL free offer gives each database 100,000 vCore-seconds, 32 GB of data and 32 GB of backup a month, for up to 10 databases per subscription (checked 10 December 2026).

## Decision

1. Use Azure SQL Database free offer databases for silver and gold.
2. Set the free-limit behaviour to auto-pause until next month, so overrunning stops the database rather than billing.

## Consequences

- Cost is £0, but vCore-seconds are the constraint to watch: a daily run is estimated at about 68,000 a month.
- The backfill transform runs against a local SQL Server container, and the website never queries the database (ADR-0025).
- An alert fires at 10% of the allowance remaining.

## Alternatives considered

- **PostgreSQL Flexible Server**: a fixed monthly cost.
- **Microsoft Fabric**: capacity cost far above the budget.
- **DuckDB files only**: cheap, but loses the SQL Server skills story and managed-identity access.
