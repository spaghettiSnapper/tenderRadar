# ADR-0033: Bronze is append-only, with one folder per run; reruns never replace data

- Status: Proposed
- Date: 2026-12-29
- Deciders: David
- Supersedes: ADR-0030 decision 3 ("write to staging, then swap" the day's partition)

## Context

ADR-0030 had each run replace that day's whole bronze partition, so that a
rerun left no duplicates. ADR-0032 then made each run's window depend on the
previous run's high-water mark. Together they lose data.

Reproduced on 29 December 2026 with a fake API that honours `updatedFrom` and
`updatedTo` (`test_same_day_rerun_after_catch_up_loses_nothing`):

1. A good run on 21 December, then nothing on 22 to 24 December.
2. On 25 December a catch-up run plans [20 Dec 06:00, 25 Dec 06:00) and stores
   releases from 20 to 24 December in the 25 December partition. The mark
   moves to 25 December.
3. A rerun an hour later plans from the *new* mark minus a day, so asks only
   for [24 Dec 06:00, now). It then replaces the 25 December partition.

Releases from 21 to 23 December are now in no partition, and the next window
starts after them, so they are never fetched again. An explicit `--from` /
`--to` repair run on a day that already had a daily run did the same
(`test_explicit_window_on_a_day_with_a_daily_run_loses_nothing`). The earlier
rerun test passed only because its fake server ignored the window.

The root cause is that "replace the partition" assumes every run on a day
covers the same data, which incremental windows break.

## Decision

1. **Bronze is append-only.** Each successful run writes its own folder
   (one level below the layout in ADR-0006),
   `.../ingest_date=YYYY-MM-DD/run_id=<run_id>/`, which is never replaced or
   deleted. This is what `CLAUDE.md` already promised.
2. **Staging stays**, but commit is now one rename of the finished run folder
   into place: readers see all of a run or none of it, and a failed run leaves
   nothing but its failed manifest.
3. **A run id can write only once**; a second write with the same id fails.
4. **De-duplication belongs to silver**, which MERGEs on (source, release id),
   as ADR-0016 and ADR-0032 already require for the overlap.

## Consequences

- No combination of reruns, catch-ups and explicit windows can delete data
  from bronze.
- Reruns store repeated releases. At today's volumes (a few MB a day gzipped)
  that cost is trivial. A retention or compaction rule can come later if it
  ever matters.
- Readers list `run_id=` folders under a day instead of reading one folder.
  `ingest_date` still allows partition pruning by day.
- ADR-0030's note that the backfill would overwrite the daily partition no
  longer applies; the backfill can write its own run folders.

## Alternatives considered

- **Plan a same-day rerun from the window of the run it replaces**: fixes the
  catch-up case, but explicit windows still overwrite, and the rule is subtle
  enough to break again.
- **Replace only when the new window covers the old one**: correct, but it
  makes a storage layer reason about windows. Append-only is simpler and is
  the usual bronze contract.
