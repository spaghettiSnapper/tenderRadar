# ADR-0005: Compute: Azure Container Apps Jobs, cron-triggered

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The pipeline is a daily batch of about 20 minutes, plus a one-off backfill of a few hours. Container Apps consumption gives 180,000 vCPU-seconds and 360,000 GiB-seconds free per subscription per month (checked 10 December 2026).

## Decision

1. One container image runs as a scheduled Container Apps Job: ingest, parse, enrich, dbt build, publish.
2. The backfill is a separate execution of the same job.

## Consequences

- Expected compute cost is £0: about 36,000 vCPU-seconds a month at 0.5 vCPU for 20 minutes a day.
- The same image runs locally in Docker, which makes debugging easy.
- No long-running orchestrator; dependencies between steps live in code.

## Alternatives considered

- **Azure Functions**: execution time limits on consumption, awkward for a multi-step batch.
- **Azure Data Factory**: per-activity cost, and less transferable code.
- **Databricks jobs**: far too expensive for the data volume.
