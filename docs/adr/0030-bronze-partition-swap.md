# ADR-0030: Bronze pages are raw bytes, written to staging and swapped in per partition

- Status: Proposed; decision 3 superseded by ADR-0033 (append-only run folders)
- Date: 2026-12-19
- Deciders: David

## Context

ADR-0006 puts raw API pages in bronze, partitioned by source, endpoint and
ingest date, and the design requires reruns to be idempotent: rerunning a day
replaces that day's partition without duplicates. Two things can go wrong with
writing pages straight into the partition:

- A run that fails on page 7 leaves 6 new pages mixed with yesterday's
  attempt, and nothing says which is which.
- A rerun that finds fewer pages (data was withdrawn, or the window changed)
  leaves stale `page-0009.json.gz` files behind.

Checked against the live Find a Tender API on 19 December 2026: four hours of
updates (12:00 to 16:00 on 18 December) was 274 releases in 3 pages, 3.6 MB
raw and 0.4 MB gzipped. A `stages=planning,tender,award` filter silently
returned no releases, and omitting `stages` returns every release type,
including contract amendments and terminations.

## Decision

1. **Store the response body exactly as received**, gzipped, one file per page
   (`page-0001.json.gz`). No parsing or re-serialising before bronze.
2. **Gzip with a fixed timestamp** (`mtime=0`), so the same body always
   produces the same bytes and the same hash.
3. **Write to staging, then swap.** A run writes to `_staging/<run_id>/...`.
   Only when every page is written does it move the old partition aside, move
   the new one into place, and delete the old one.
4. **A manifest for every run.** `manifest.json` sits inside a committed
   partition, and a copy of every run's manifest, including failed runs, goes
   to `_manifests/source=.../endpoint=.../<run_id>.json`. It records the
   window, page and release counts, bytes, HTTP statistics and the outcome.
5. **No `stages` filter on Find a Tender.** Ingest everything (ADR-0004) and
   decide what matters in silver.
6. **Follow `links.next` only back to the same endpoint**, and stop if a cursor
   repeats, so a bad link can neither leak requests elsewhere nor loop forever.

## Consequences

- Readers of bronze only ever see complete partitions.
- A failed run leaves yesterday's good data in place and a manifest saying why.
- One partition holds one run per source per day. The backfill (phase 4)
  will need its own partitioning by window, or it would overwrite the daily
  partition; that is a decision for its PR.
- On ADLS Gen2 with a hierarchical namespace, directory renames are atomic,
  so the Azure writer keeps the same pattern.
- The swap has a brief moment with no partition between the two renames. No
  reader runs at the same time as ingest, so this is acceptable.

## Alternatives considered

- **Write pages in place and delete the partition first**: a failure halfway
  loses the previous good data.
- **Append with a run ID in each file name**: no stale files, but duplicates
  on every rerun, which silver would then have to remove.
- **Parse to Parquet before storing**: loses the exact response, which is the
  point of bronze (ADR-0006).
