# ADR-0025: Web front end: Evidence static site on Azure Static Web Apps

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The product must be shareable with interviewers and pilot users at no cost, without exposing the free Azure SQL database to visitor queries. Static Web Apps Free allows 250 MB per environment, 15,000 files and 100 GB of bandwidth a month, with no overage (checked 10 December 2026).

## Decision

1. dbt builds narrow `web_*` marts (niche rows, public columns only).
2. The job exports them to Parquet in an ADLS `publish/` container and triggers a GitHub Actions build of an Evidence site, which deploys to Static Web Apps Free.
3. Queries run in the visitor's browser with DuckDB WebAssembly; visitors never touch Azure SQL.
4. Power BI stays optional on the same gold layer.

## Consequences

- Cost is £0, and filtering is instant.
- Everything published is downloadable, so only web marts with no personal data are published.
- A CI data-budget test keeps the site's data under 50 MB.

## Alternatives considered

- **Power BI only**: sharing needs a Pro licence.
- **Streamlit or a custom app on Container Apps**: always-on cost and a SQL query per visit.
- **Evidence querying Azure SQL at build time**: opens the database firewall to GitHub runners.
