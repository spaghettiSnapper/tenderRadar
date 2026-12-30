# ADR-0032: Incremental windows from a high-water mark in the run manifests, with a 1-day overlap

- Status: Proposed
- Amended by: ADR-0033. As first written, a same-day rerun after a catch-up
  replaced the catch-up's partition with a narrower window and lost data;
  bronze is now append-only.
- Date: 2026-12-28
- Deciders: David

## Context

The design reads each source daily "from the previous run's high-water mark
minus a 1-day overlap", so that a late-published release or a retried run is
never missed. Until now the ingest CLI always took a fixed window (yesterday,
or `--from`/`--to`), which misses anything if a day's run fails and is not
rerun by hand.

The mark has to live somewhere. Every run already writes a manifest to
`_manifests/` in bronze, with its status and its window (ADR-0030).

## Decision

1. **The high-water mark is derived, not stored**: the latest `window_to` of
   any run whose manifest says `succeeded`. Failed runs, and manifests that
   cannot be read, are ignored. (T-SQL: `SELECT MAX(window_to) FROM RunLog
   WHERE status = 'succeeded'`.)
2. **The next window is [mark − 1 day, now)**, with `now` floored to the
   minute. With no mark (first run), it starts at midnight UTC yesterday.
3. **A gap of more than 31 days fails** with a message pointing at the
   backfill, rather than pulling months into one daily partition.
4. Running a source's CLI with no arguments is now the incremental run.
   `--from` and `--to` must be given together for an explicit window, which
   is recorded as `window_mode: explicit` and does not change how the mark is
   worked out.
5. Manifests record `window_mode`, `high_water_mark_before` and `overlap_hours`.

## Consequences

- A failed or skipped day heals itself: the next good run starts from the
  last good mark, not from "yesterday".
- There is no separate state file or table to keep in step with the data, and
  nothing new to provision in Azure. The cost is reading one small JSON file
  per past run, which is a few hundred files a year.
- The overlap means a release can land in two runs' folders. Silver must
  MERGE on (source, release id), as the design already requires (ADR-0016);
  bronze never de-duplicates.
- An explicit window that ends later than every daily run would move the
  mark. Explicit windows are for testing and repairs, so this is acceptable;
  the manifest shows which runs were explicit.

## Alternatives considered

- **A watermark file or table updated after each run**: a second source of
  truth that can disagree with the data, for example after a partial restore.
- **The latest release date seen in the data**: depends on publishers' clocks
  and on releases being in the window (see ADR-0031). The requested window is
  what we control.
- **No overlap, exact continuation**: cheaper by a day of releases, but loses
  anything published late with an earlier timestamp.
