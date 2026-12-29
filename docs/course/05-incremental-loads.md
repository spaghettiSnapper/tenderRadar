# Incremental loads and idempotency

## The idea

A daily pipeline should load only what changed since last time (incremental),
and running it twice should give the same result as running it once
(idempotent). Together they let you rerun anything, any time, without fear.

## The high-water mark

T-SQL analogy: the classic incremental load on a `ModifiedDate` column.

```sql
DECLARE @from datetime2 = (SELECT MAX(WindowTo) FROM etl.RunLog
                           WHERE Source = 'fts' AND Status = 'Succeeded');
SET @from = DATEADD(day, -1, @from);          -- the overlap
-- load rows WHERE ModifiedDate >= @from AND ModifiedDate < SYSUTCDATETIME()
```

Tender Radar does exactly this, but its "RunLog" is the run manifests already
kept in bronze (`_manifests/`). `read_high_water_mark` scans them for the
latest `window_to` of a **succeeded** run. A failed run never moves the mark,
so the next run automatically covers the gap.

## Why overlap?

Without overlap, a release stamped 05:59 but only visible in the API at 06:05
would fall between two runs and be lost for good. Going back one day costs a
few hundred repeated releases and closes that hole.

The repeats are harmless because every layer is idempotent:

| Layer | How a repeat is absorbed | T-SQL equivalent |
| --- | --- | --- |
| Bronze | A rerun on the same day replaces that day's partition (staging and swap) | `TRUNCATE` + reload of one partition via `SWITCH` |
| Silver (phase 4) | `MERGE` on (source, release id) | `MERGE ... WHEN MATCHED THEN UPDATE WHEN NOT MATCHED THEN INSERT` |

## Guard rails

- **First run**: no mark yet, so start at midnight yesterday.
- **Long gap**: more than 31 days since the last good run fails with a hint
  to use the backfill, instead of pulling months into one daily partition.
- **Explicit windows** (`--from` and `--to`) are still possible for repairs,
  and the manifest says `window_mode: explicit`.

## Try it

```bash
uv run python -m tender_radar.ingest.cf      # first run: from yesterday
uv run python -m tender_radar.ingest.cf      # again: from (last window_to - 1 day)
ls data/bronze/_manifests/source=cf/endpoint=releases/
uv run pytest tests/test_watermark.py -v
```

Then make a run fail (for example, disconnect the network) and run again:
the window still starts from the last *good* run.
