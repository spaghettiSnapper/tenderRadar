# Incremental loads: fetching only what's new, without missing anything

This note explains how a run decides which period to ask for. What it then
does with that period, page by page, is in
[OCDS, paging and bronze](04-ocds-paging-and-bronze.md).

Contents:
[1 The problem](#1-the-problem) ·
[2 The idea](#2-the-idea-remember-how-far-you-got) ·
[3 Working out a window](#3-working-out-a-window) ·
[4 Why go back a day?](#4-why-go-back-a-day) ·
[5 Where the mark lives](#5-where-the-mark-lives) ·
[6 The code](#6-the-code) ·
[7 Repeats, and what idempotent means](#7-repeats-and-what-idempotent-means) ·
[8 The bug we had](#8-the-bug-we-had) ·
[9 Limits and traps](#9-limits-and-traps) ·
[10 Try it](#10-try-it) ·
[11 Check yourself](#11-check-yourself)

## 1. The problem

Ingest runs once a day. Each time, it has to choose a period to ask the API
for. The simplest rule is "yesterday":

```sql
WHERE PublishedDate >= @yesterday AND PublishedDate < @today
```

It works until the first bad day. If Tuesday's run fails, Wednesday's run asks
for Tuesday's releases, and nobody ever asks for Monday's. Nothing reports a
problem, because every later run succeeds. You find out when a customer asks
why a contract is missing.

The other simple rule is "everything, every time". That never misses, but it
downloads years of data daily from a public service, and we have promised to
be polite.

We want something in between: **ask only for what is new, and recover from a
bad day without anyone stepping in.**

## 2. The idea: remember how far you got

Instead of assuming that yesterday went well, look up what was last loaded
successfully and carry on from there. That point is the **high-water mark**,
like the line a tide leaves on a harbour wall.

You may well have written this in T-SQL:

```sql
DECLARE @mark datetime2 = (
    SELECT MAX(WindowTo) FROM etl.RunLog
    WHERE Source = 'fts' AND Status = 'succeeded'
);
DECLARE @from datetime2 = DATEADD(DAY, -1, @mark);   -- go back a day: section 4
DECLARE @to   datetime2 = SYSUTCDATETIME();
```

| Word | Meaning |
| --- | --- |
| **Window** | The period one run asks for: from and to. The start is included and the end is not |
| **High-water mark** | The latest window end among runs that **succeeded** |
| **Overlap** | How far before the mark the next window starts. Ours is one day |
| **Incremental** | Loading what's new since last time, not everything |
| **Backfill** | A separate job that loads a long stretch of history |

## 3. Working out a window

It is always the same two steps:

1. Find the last **successful** run's `window_to`. That is the mark.
2. Take off a day. That is the start. The end is always now.

Here is a week with two failures. Every run is at 06:00:

| Run | Result | Mark before the run | Window asked for |
| --- | --- | --- | --- |
| Mon | Succeeds | Sun 06:00 | Sat 06:00 to Mon 06:00 |
| Tue | **Fails** | Mon 06:00 | Sun 06:00 to Tue 06:00 |
| Wed | **Fails** | Mon 06:00 | Sun 06:00 to Wed 06:00 |
| Thu | Succeeds | Mon 06:00 | Sun 06:00 to Thu 06:00 |
| Fri | Succeeds | Thu 06:00 | Wed 06:00 to Fri 06:00 |

Look at the third column. The mark stays at Monday through both failures, so
Thursday's window stretches to cover everything missed. No one had to notice,
work out the gap or run a repair. By Friday the window is back to normal.

Two mistakes are easy to make here:

- **Counting a failed run.** A failed run shows that somebody tried, not that
  anything was loaded.
- **Stopping after step 1.** The mark is not the start of the window.

## 4. Why go back a day?

If Monday loaded everything up to 06:00, why not start at exactly 06:00?

Because the time **on** a release and the time you can **see** it are
different things. Suppose a release is stamped 05:59, but the source takes six
minutes to make it available:

```
05:59   the release is stamped
06:00   our run asks for everything up to 06:00. The release isn't visible yet
06:05   it becomes visible, still stamped 05:59
```

Tomorrow's run would start at 06:00 and the release is stamped 05:59. It falls
between the two, permanently. Going back a day picks it up.

SQL Server has the same trap. A long transaction sets `ModifiedDate` at 05:59
and commits at 06:05. A load at 06:00 can't see the row (or is blocked by it),
and the next load starts too late to include it.

One day is a judgement and not a law. It costs a repeat of about a day's
releases, 149 of them on a typical weekday from Contracts Finder, and it copes
with any delay shorter than a day.

## 5. Where the mark lives

There is no watermark table. The mark is **calculated** each time, from the
manifests that every run already writes to `_manifests/`:

```
_manifests/source=cf/endpoint=releases/
    20261221T060012Z-a1b2c3.json    status: succeeded   window_to: 21 Dec 06:00   ← the mark
    20261222T060009Z-d4e5f6.json    status: failed      window_to: 22 Dec 06:00
```

**Why not store it?** A stored mark is a second version of the truth, and two
versions can disagree. Restore bronze from last week's backup and forget the
watermark table, and it will claim that data is loaded when it isn't. The
pipeline would carry on from there without an error. When the mark comes from
the run history, restoring one restores the other.

It is the usual argument against storing a column you can calculate. The price
is reading one small file per past run, a few hundred a year.

**Why not use the latest date in the data?** `SELECT MAX(ReleaseDate)` looks
simpler. But publishers type those dates, and `MAX` needs only one mistake.
Take a release wrongly dated 30 March 2027:

| | Mark | Next window starts | Result |
| --- | --- | --- | --- |
| From the data | 30 Mar 2027 | 29 Mar 2027 | Everything until March is skipped |
| From our own window | Today 06:00 | Yesterday 06:00 | Normal. One row has an odd date |

`window_to` is a value we chose, so no publisher can move it. **Build control
values from things you control.**

## 6. The code

It is in `ingest/watermark.py`, in two functions. The first finds the mark
(shortened here):

```python
def read_high_water_mark(bronze, source, endpoint):
    latest = None
    for path, manifest in bronze.run_manifests(source, endpoint):  # 1
        if not isinstance(manifest, dict):
            log.warning("skipping unreadable run manifest %s", path)  # 2
            continue
        if manifest.get("status") != "succeeded":  # 3
            continue
        window_to = datetime.fromisoformat(str(manifest["window_to"]))
        if latest is None or window_to > latest:  # 4
            latest = window_to
    return latest
```

1. Go through every run recorded for this source. Each source has its own
   mark.
2. A damaged file is skipped with a warning, so one bad file can't stop
   ingest. Skipping is safe, because at worst the mark comes out earlier and
   we load more than we needed.
3. This is `WHERE status = 'succeeded'`.
4. This is `MAX(window_to)`. `latest is None` handles the first row, when
   there is nothing to compare with. If there are no rows, the function
   returns `None`, as `MAX` returns `NULL` for an empty table.

The second turns the mark into a window:

```python
def plan_window(high_water_mark, now, *, overlap, max_window):
    window_to = now.astimezone(UTC).replace(second=0, microsecond=0)

    if high_water_mark is None:
        start_of_today = datetime.combine(window_to.date(), time.min, tzinfo=UTC)
        window_from = start_of_today - timedelta(days=1)
    else:
        window_from = high_water_mark - overlap

    if window_to - window_from > max_window:
        raise CatchUpTooLarge(...)
    return PlannedWindow(window_from, window_to, high_water_mark)
```

- **No mark** means this source has never run, so it starts at midnight
  yesterday.
- **Everything is in UTC.** In local time, the hour the clocks go back happens
  twice, and a mark inside it would be ambiguous.
- **`now` is passed in**, not read inside the function. That lets a test say
  "it is 06:00 on 22 December" and check the answer exactly.
- **Finding the mark and planning the window are separate.** `plan_window`
  reads no files, so every date rule can be tested without creating any.

## 7. Repeats, and what idempotent means

The overlap means we fetch some releases twice on purpose. That is only
acceptable if a repeat does no harm.

A process is **idempotent** if doing it twice leaves the same result as doing
it once. Compare:

```sql
UPDATE Account SET Balance = Balance + 10;   -- not idempotent: run it twice, add 20
UPDATE Account SET Balance = 110;            -- idempotent: the answer is always 110
```

For us it is a property of the layers together:

| Layer | A repeated release | T-SQL equivalent |
| --- | --- | --- |
| Bronze | Is stored again, in the new run's own folder | An insert-only landing table with a `LoadId` |
| Silver (planned for phase 4) | Matches the existing row, so no new row appears | `MERGE` on source and release ID |

Bronze grows a little and silver ends up the same. That makes this rule
possible: **if you are unsure whether a run worked, run it again.**

## 8. The bug we had

The first version of bronze replaced the whole day's data on each rerun. It
seemed idempotent, and there was a test for it. Combined with this note's
moving window, it could lose data:

| Step | Window asked for | Bronze for 25 Dec |
| --- | --- | --- |
| Good run on 21 Dec, then nothing for three days | | |
| 25 Dec 06:00, catch-up run | 20 Dec 06:00 to 25 Dec 06:00 | Five days of releases |
| 25 Dec 07:00, run again | 24 Dec 06:00 to 25 Dec 07:00 | **Replaced** by one day |

The catch-up moved the mark, so the rerun asked for less, then overwrote more.
The next day's window started after the hole, so it would never have been
filled.

Three lessons are worth keeping:

1. **Two reasonable decisions can combine badly.** Replacing on rerun was fine
   while the window was fixed. Moving windows were fine if nothing was
   replaced.
2. **The test passed because its fake API ignored the dates.** It returned the
   same releases for any window, so a shorter window never returned less. The
   new tests use a fake API that applies the window.
3. **Append first, tidy later.** Bronze now keeps every run (ADR-0033). Extra
   copies can be removed at any time. Missing data can't be put back.

## 9. Limits and traps

- **A gap of more than 31 days stops with an error.** Months of data don't
  belong in one daily run, and the backfill job (phase 4) is meant for that.
  Loading only the last 31 days would be worse, because it would look like
  success.
- **A release delayed by more than a day is missed.** The overlap covers one
  day. A wider overlap is safer and costs more repeats.
- **An explicit window can hide a gap.** You can pass `--from` and `--to` for
  a repair. If that run succeeds, it counts towards the mark like any other.
  Suppose nothing has run for ten days and you run just the last hour by hand.
  The mark jumps to now, and the next normal run no longer sees the ten-day
  gap. **After a gap, run with no arguments first.** ADR-0032 accepts this
  risk, and `window_mode: explicit` in the manifest shows which runs were
  done by hand.

## 10. Try it

### Watch the window move

Use a separate folder, to keep the demo apart from your real data:

```bash
export TENDER_RADAR_BRONZE_ROOT=/tmp/bronze-demo-05
uv run python -m tender_radar.ingest.cf      # no mark yet
uv run python -m tender_radar.ingest.cf      # now there is one
```

On 30 December 2026 the log lines were:

```
cf: first-run window 2026-12-29T00:00:00Z to 2026-12-30T11:29:00Z (high-water mark none)
cf: incremental window 2026-12-29T11:29:00Z to 2026-12-30T11:29:00Z (high-water mark 2026-12-30T11:29:00Z)
```

The second window starts a day before the first one ended. Both runs returned
the same 39 releases, which are now stored twice, in two `run_id=` folders.

Now make a run fail. Disconnect from the network, run it, and wait for it to
give up (about half a minute). Reconnect and run it again. Before you look,
predict the mark the last run will report.

<details>
<summary>Answer</summary>

The second run's `window_to`. The failed run wrote a manifest too, with
`"status": "failed"`, so it was ignored.
</details>

When you have finished: `unset TENDER_RADAR_BRONZE_ROOT`.

### Plan windows without calling anyone

`plan_window` needs no network, so you can ask it anything. Save this outside
the repo as `windows.py`, and write down your answers before running it:

```python
from datetime import UTC, datetime

from tender_radar.ingest.watermark import CatchUpTooLarge, plan_window


def ask(label, mark, now):
    try:
        w = plan_window(mark, now)
        print(f"{label:<22} {w.window_from:%d %b %H:%M} to {w.window_to:%d %b %H:%M}")
    except CatchUpTooLarge:
        print(f"{label:<22} refused: use the backfill")


now = datetime(2026, 12, 22, 6, 0, tzinfo=UTC)
ask("never run before", None, now)
ask("yesterday was fine", datetime(2026, 12, 21, 6, 0, tzinfo=UTC), now)
ask("three days missed", datetime(2026, 12, 18, 6, 0, tzinfo=UTC), now)
ask("30 days since success", datetime(2026, 11, 22, 6, 0, tzinfo=UTC), now)
ask("31 days since success", datetime(2026, 11, 21, 6, 0, tzinfo=UTC), now)
```

```bash
uv run python /path/to/windows.py
```

The last two differ by one day, and only one is refused. Why isn't 31 days
allowed, when the limit is 31?

<details>
<summary>Answer</summary>

The limit applies to the window, and the window includes the overlap. Thirty
days since the last success gives a 31-day window, which just fits. Thirty-one
gives 32.
</details>

## 11. Check yourself

<details>
<summary>1. Runs at 06:00: Thursday succeeded, Friday and Saturday failed. What does Sunday's run ask for?</summary>

Wednesday 06:00 to Sunday 06:00. The mark is Thursday 06:00, and the overlap
takes off a day.
</details>

<details>
<summary>2. The overlap fetches the same releases twice. Why is that not a problem?</summary>

Bronze is allowed to hold repeats, and silver's `MERGE` on source and release
ID will leave one row for each. Repeats can be removed. Missing releases can't
be recovered so easily.
</details>

<details>
<summary>3. Someone deletes all the manifests in <code>_manifests/</code> but none of the pages. What does the next run do?</summary>

It finds no mark and behaves like a first run, starting at midnight yesterday.
No stored data is lost, but if the last success was earlier than that, there is
now a gap nobody will be told about. The manifests are part of the data.
</details>

<details>
<summary>4. Why does an unreadable manifest get a warning, while a 40-day gap gets an error?</summary>

Skipping one manifest is safe: at worst the mark is too early and we load
extra. Guessing what to do about a 40-day gap is not safe, so a person has to
choose.
</details>

<details>
<summary>5. A colleague suggests saving the mark to a small file, "to avoid reading hundreds of manifests". What do you say?</summary>

It would be a little faster, but the file could disagree with the runs it
describes, and the pipeline would skip data without an error. Reading a few
hundred small files once a day is cheap.
</details>

## Sources

- Our decisions: [ADR-0032](../adr/0032-watermark-from-run-manifests.md)
  (windows and the mark) and
  [ADR-0033](../adr/0033-append-only-bronze-run-folders.md) (append-only
  bronze)
- The log lines and counts are from live runs on 30 December 2026. The figure
  of 149 releases is Contracts Finder for 18 December 2026
