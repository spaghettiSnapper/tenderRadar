# ADR-0006: Bronze: raw gzipped JSON in ADLS Gen2, partitioned by source, endpoint and ingest date

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Raw API responses must be kept exactly as received so silver and gold can be rebuilt after a parsing bug, a niche change or a prompt change, without calling the APIs again.

## Decision

1. Store every API page as gzipped JSON in ADLS Gen2, at `source=<fts|cf>/endpoint=<name>/ingest_date=YYYY-MM-DD/page-NNNN.json.gz`, plus a run manifest per run.
2. Bronze is append-only; rerunning a day overwrites only that day's partition.
3. The monthly Companies House bulk zip is stored as downloaded.

## Consequences

- Bronze is the system of record for everything downstream.
- Storage stays under £0.50 a month (under 10 GB gzipped after backfill, cool tier after 30 days).

## Alternatives considered

- **Raw JSON straight into SQL**: uses the free database's limited compute and storage for data that is rarely read.
- **Parquet at bronze**: needs a schema decision before the data is understood; that belongs in silver.
