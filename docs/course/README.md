# Course: data engineering by building Tender Radar

Each note explains one concept the way it is used in this repo: the idea
first, then how the code does it, with T-SQL and SQL Server analogies where
they help. Notes are written in the PR that introduces the concept, so the
list below is a plan; a note links once it exists.

| # | Topic | Build phase | Key ideas |
| --- | --- | --- | --- |
| 01 | [CI/CD basics](01-ci-cd-basics.md) | 0 | Workflows, required checks, rulesets, environments, OIDC |
| 01b | [OIDC federation](01b-oidc-federation.md) | 0 | How GitHub signs in to Azure without a password, command by command |
| 02 | [Configuration and validation](02-configuration-and-validation.md) | 0 | Config split, Pydantic models as CHECK constraints, secrets |
| 03 | [HTTP clients that are polite](03-polite-http-clients.md) | 1 | Pacing, retries, `Retry-After`, back-off, recorded test responses |
| 04 | [OCDS: releases, records and paging](04-ocds-paging-and-bronze.md) | 1 | Releases vs compiled records, cursors, the ocid |
| 05 | [Incremental loads and idempotency](05-incremental-loads.md) | 1 | Watermarks with overlap, reruns without duplicates (MERGE thinking) |
| 05b | [Bulk files and checksums](05b-bulk-files-and-checksums.md) | 1 | Streaming downloads, Content-Length, CRC vs SHA-256, skip what you have |
| 06 | The medallion architecture | 1 to 6 | Bronze, silver, gold; rebuildability; collect wide, refine narrow |
| 07 | Terraform and remote state | 2 | Providers, state, plan and apply, the bootstrap layer |
| 08 | Identity in Azure | 2 | Managed identity, RBAC, Key Vault, Entra-only SQL auth |
| 09 | Containers and scheduled jobs | 3 | Dockerfiles, images by SHA, Container Apps Jobs, cron |
| 10 | Flattening JSON into relational tables | 4 | Parsing nested OCDS into typed silver tables, rejects |
| 11 | Entity resolution | 5 | Deterministic keys, blocking, fuzzy scores, precision vs recall |
| 12 | LLMs as a data source | 5 | Structured outputs, validation, content-hash gating, cost caps |
| 13 | Evaluating extraction | 5 | Gold sets, per-field metrics, CI gates on quality |
| 14 | dbt fundamentals | 6 | Models, sources, tests, seeds, lineage |
| 15 | Kimball patterns in practice | 6 | Transaction, accumulating and periodic snapshot facts; SCD2 |
| 16 | Backtesting a prediction | 6 | Snapshots per run, hit rates, confidence tiers |
| 17 | Static data sites | 7 | Parquet hand-off, Evidence, DuckDB in the browser, data budgets |
| 18 | Access control on a static site | 7 | Static Web Apps auth, roles, route rules, smoke tests |
| 19 | Observability | 8 | Metrics, logs, alerts on failed runs and volume drops |
