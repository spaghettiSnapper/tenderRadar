# ADR-0017: Backfill through the same APIs in one-week windows with checkpoints

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The radar needs awarded contracts that are still running, so history is needed: assumed from 1 January 2019 on CF and from FTS's start on 1 January 2021. That is roughly 600,000 CF and 300,000 FTS releases, about 9,000 requests at 100 a page, or a few hours at one request a second. The Open Contracting data registry offers free bulk downloads, but they are compiled releases.

## Decision

1. Run the backfill as a separate Container Apps Job execution that pages the same APIs in one-week windows.
2. Write a checkpoint (window, cursor) after each page so a failure resumes where it stopped.
3. Use the registry bulk files only to reconcile counts by month.

## Consequences

- One code path for daily and historical loads.
- Backfill depth is an assumption; extend if the niche has many contracts longer than 8 years.

## Alternatives considered

- **Load registry bulk files as the source**: compiled (no amendment history) and third-party.
- **One unpaged long run**: a failure would restart from the beginning.
