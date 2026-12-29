# From an API to files you can trust: OCDS, paging and bronze

This note follows one ingest run from the first request to the finished
folder. Every number comes from a real run: Contracts Finder releases for
18 December 2026, fetched on 29 December.

It helps to have read [polite HTTP clients](03-polite-http-clients.md), which
covers what happens inside a single request. What decides the time window is in
[incremental loads](05-incremental-loads.md).

Contents:
[1 The problem](#1-the-problem) ·
[2 What the data is](#2-what-the-data-is-releases-and-records) ·
[3 Fetching it page by page](#3-fetching-it-page-by-page) ·
[4 The loop in our code](#4-the-loop-in-our-code) ·
[5 Two sources, one loop](#5-two-sources-one-loop) ·
[6 Did we get what we asked for?](#6-did-we-get-what-we-asked-for) ·
[7 Bronze](#7-bronze-keep-exactly-what-was-sent) ·
[8 All of a run, or none of it](#8-all-of-a-run-or-none-of-it) ·
[9 The manifest](#9-the-manifest) ·
[10 When it fails](#10-when-it-fails) ·
[11 Try it](#11-try-it) ·
[12 Check yourself](#12-check-yourself)

## 1. The problem

If the government gave us a database login, ingest would be one line:

```sql
INSERT INTO bronze.Release SELECT * FROM gov.Release WHERE PublishedDate >= @from AND PublishedDate < @to;
```

We get a web API instead, and three things change:

1. **It returns at most 100 rows a time.** We have to ask repeatedly and know
   when to stop.
2. **There is no transaction around it.** If request 7 of 10 fails, nothing
   rolls back requests 1 to 6 for us.
3. **It is someone else's system.** It can change, misbehave, or answer a
   different question from the one we asked, without raising an error.

The rest of this note is how the code deals with each.

## 2. What the data is: releases and records

Both sources publish in the **Open Contracting Data Standard** (OCDS), a JSON
format for public procurement.

- A **release** is one event: a tender was published, an award was made, an
  award was corrected. Once published, it isn't edited.
- The **ocid** identifies the whole procurement. Every release about it
  carries the same ocid.
- A **record** is all the releases for one ocid merged into its current state.

T-SQL analogy: releases are the rows of an audit table and the ocid is the
business key. A record is the current-state row you would build from them.

Here are two real releases from the run, for a contract called "Provision of
CON137 TrIS Service Integration and Management":

| `ocid` | `id` | `tag` | `date` |
| --- | --- | --- | --- |
| `ocds-b5fd17-be8364da-…` | `3839ad13-…-925032` | `awardUpdate` | 18 Dec, 09:03 |
| `ocds-b5fd17-be8364da-…` | `3839ad13-…-925054` | `awardUpdate` | 18 Dec, 10:31 |

The same procurement was updated twice in one morning. Two rows, one ocid, two
ids. If we stored only records, we would see the 10:31 state and never know
there had been a 09:03 one.

**That history is the product.** Contracts being extended or changed is what a
renewal radar needs to see, so we keep every release (ADR-0016). Working out
"what does this contract look like now?" is left to later layers.

The **tag** says what kind of event it was. The 149 releases that day:

| Tag | Count |
| --- | --- |
| `award` | 126 |
| `tender` | 14 |
| `awardUpdate` | 7 |
| `planning` | 1 |
| `tenderAmendment` | 1 |

## 3. Fetching it page by page

The first request asks for a window of time:

```
GET https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search
    ?limit=100&publishedFrom=2026-12-18T00:00:00Z&publishedTo=2026-12-19T00:00:00Z
```

The answer holds up to 100 releases, and a link to the next page:

```json
{
  "releases": [ { "ocid": "...", "id": "...", "tag": ["award"], "date": "..." } ],
  "links": { "next": "https://www.contractsfinder.service.gov.uk/...&cursor=cHVibGlz..." }
}
```

Page 2 had the remaining 49 and no `links` at all. That is how you know you
have finished.

### Why a cursor and not page numbers?

The obvious design is `page=1`, `page=2`, like this:

```sql
SELECT * FROM Release ORDER BY PublishedDate DESC OFFSET 100 ROWS FETCH NEXT 100 ROWS ONLY;
```

`OFFSET` counts rows from the top at the moment you ask. Results come newest
first, so suppose three releases are published between your two requests.
Everything shifts down by three, and page 2 begins with the last three rows of
page 1. If rows were removed you would skip some instead, which is worse,
because nothing looks wrong.

A **cursor** remembers a position in the data, not a count. It is
**keyset paging**:

```sql
SELECT TOP (100) * FROM Release WHERE Id < @last_id_seen ORDER BY Id DESC;
```

New rows at the top don't matter, because we are asking for what comes after a
row we have already seen. It also stays fast on deep pages, since the database
can seek to the position rather than count its way there.

The cursor looks like noise but is only Base64, an encoding and not
encryption. One of the Find a Tender cursors in our tests decodes to:

```
updatedFrom=2026-12-12T00:00:00|updatedTo=2026-12-13T14:57:48|nextCursor=769817
```

There is the `@last_id_seen`. We never build or decode cursors in the
pipeline, though. How they work inside is the source's business and could
change. We follow the link we are given.

## 4. The loop in our code

This is the heart of `_fetch_pages` in `ingest/ocds.py`, trimmed to the steps
that matter:

```python
url = spec.url
params = {"limit": page_size, spec.from_param: ..., spec.to_param: ...}
seen_urls = set()

while True:
    response = client.get(url, params)            # 1
    body = json.loads(response.content)           # 2
    writer.write_page(response.content)           # 3

    next_url = (body.get("links") or {}).get("next")   # 4
    if not next_url or not page_releases:
        return
    _check_next_url(spec, next_url, seen_urls)    # 5
    seen_urls.add(next_url)
    url, params = next_url, None                  # 6
```

1. **Ask.** `client` is the `PoliteClient`, so pacing and retries have already
   happened by the time this returns.
2. **Read it**, but only to find the releases and the next link. If it isn't
   JSON, or has no `releases` list, the run stops with an error.
3. **Save the original bytes**: `response.content`, not `body`. Section 7
   explains why.
4. **Find the next link.** `body.get("links")` gives `None` when the key is
   missing, and `None.get(...)` would crash. `or {}` swaps the `None` for an
   empty dictionary, so the answer is simply "no next link". It does the job
   of `ISNULL(links, '{}')`.
5. **Check the link before following it.** Two rules: it must point to the
   same address we started from, and we must not have seen it before. The
   first stops a bad link sending us somewhere else. The second stops an
   endless loop.
6. **Move on.** `params` becomes `None` because the link already contains the
   limit, the window and the cursor.

There is one more guard, `max_pages`. It is a stop for the case nobody thought
of, like a `MAXRECURSION` limit on a recursive CTE.

## 5. Two sources, one loop

Find a Tender and Contracts Finder send the same shape of data, so they share
the loop. What differs is held in a small definition for each:

```python
CF_RELEASES = OcdsEndpoint(
    source="cf",
    endpoint="releases",
    url="https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search",
    from_param="publishedFrom",
    to_param="publishedTo",
    policy=CONTRACTS_FINDER,
)
```

T-SQL analogy: one parameterised stored procedure and a config row per source,
instead of two copies of the procedure that slowly drift apart.

The differences, all found by calling the live APIs:

| | Find a Tender | Contracts Finder |
| --- | --- | --- |
| Window | By **updated** time | By **published** time. There is no updated filter |
| A date without a time | Refused with a 400 | Accepted |
| "Slow down" signal | 429 or 503 with `Retry-After` | 403, then wait 5 minutes |
| `stages=planning,tender,award` | Returns nothing, with a 200 | Works |

We don't use `stages` on either. Bronze takes everything (ADR-0004), and
choosing what matters happens later.

**Is reading by published time a problem?** A change to a Contracts Finder
notice arrives as a new release with its own publish date, so it falls inside
a later window and we catch it. If a notice were ever edited in place, we would
miss it. ADR-0031 records that risk.

## 6. Did we get what we asked for?

Send Contracts Finder a parameter it doesn't know, and it ignores it:

```
GET ...?limit=100&updatedFrom=2026-12-18T00:00:00Z      →  200 OK, the newest notices
```

SQL Server would refuse to run a query with a misspelt column. Here it is as
if the `WHERE` clause were deleted and the query ran anyway. The status is
200, the JSON is valid and there are plenty of rows. Nothing in the response
says it is the wrong data.

So the code checks the content. For each release, `_in_window` compares its
`date` with the window we asked for, and the run counts the ones outside:

| `releases_outside_window` | What it suggests |
| --- | --- |
| 0 | The filter worked. Our run: 0 of 149 |
| A few | Dates at the edges, or a publisher using the field differently |
| Most of them | The API is no longer applying our window |

It is a **reconciliation check**, like comparing row counts and date ranges
after a load. It writes a warning and does not fail the run, because a few
strays in someone else's data shouldn't stop ours arriving.

## 7. Bronze: keep exactly what was sent

Bronze is the first layer of storage. Its one rule: **store the response byte
for byte, before interpreting it.**

Why not go straight to a table, or tidy the JSON first? Because our
understanding will be wrong somewhere. Suppose in March we find that the
parser has been misreading contract end dates since December:

- **With bronze**, we fix the parser and run it again over the saved files.
- **Without it**, we must download three months again, slowly, from sources
  that may have changed since.

The pages are compressed with gzip. Our day was 912,797 bytes raw and 101,624
stored, about 9 to 1, because JSON repeats its field names constantly.

One detail: gzip normally writes the current time into the file, so
compressing the same page twice gives two different files. We fix that time to
zero (`mtime=0`). Identical input then gives identical output, and comparing
two files tells you whether the *data* changed.

### Where the files go

```
data/bronze/
  source=cf/endpoint=releases/ingest_date=2026-12-29/
      run_id=20261229T115538Z-030736/
          page-0001.json.gz      65 KB
          page-0002.json.gz      36 KB
          manifest.json
  _manifests/source=cf/endpoint=releases/
      20261229T115538Z-030736.json
```

The `name=value` folders are **Hive-style partitions**. Tools such as Spark
and DuckDB treat them as columns, so a query filtered to one `ingest_date` can
skip every other folder. It is partition elimination, with folders in place of
a partition function.

`ingest_date` is the day we **fetched** the data, not the day it was
published. This run fetched releases from 18 December, and they are filed
under 29 December.

`run_id` is the start time plus a few random characters, so every run has its
own folder. The next section explains why that matters.

## 8. All of a run, or none of it

Two things can go wrong when writing files, and each has its own answer.

### A run that fails halfway: staging, then one move

Suppose the run fails on page 2. If pages were written straight into bronze, a
reader would find page 1 and have no way to know that more was meant to
follow. We have no transaction, so we build something close to one:

```
1. Write every page to   _staging/<run_id>/...     nobody reads this
2. All pages written?
     no  → delete the staging folder
     yes → rename it to  .../ingest_date=<today>/run_id=<run_id>/
```

The rename is a single step, so readers see the whole run or nothing. It does
the job of `COMMIT`: the slow, fragile work happens out of sight, and the
visible change is instant.

### A second run on the same day: add, never replace

Bronze is **append-only**. A rerun gets a new `run_id=` folder beside the
first, and nothing that was stored is ever overwritten or deleted.

| This morning | This afternoon | Bronze for today |
| --- | --- | --- |
| 5 pages stored | Succeeds with 3 pages | Two folders: 5 pages and 3 pages |
| 5 pages stored | Fails after 2 pages | One folder: the 5 pages |

So the same release can be in bronze twice. That is deliberate. Bronze answers
"what did the source send us, and when?", and if it sent something twice, that
is the true answer. Silver, planned for phase 4, answers "what releases are
there?" by using `MERGE` on source and release ID, which leaves one row each.

T-SQL analogy: an insert-only landing table with a `LoadId` column, and a
`MERGE` from there into the clean table.

### Why not replace the day's data instead?

We did at first. A rerun swapped the day's whole folder for the new one, like
`ALTER TABLE ... SWITCH PARTITION`. There were no duplicates and it looked
tidier. It could also lose data. We caught it in a test, not in real use:

1. Ingest is off from 22 to 24 December. On the 25th, a catch-up run fetches
   five days and stores them under 25 December.
2. An hour later someone runs it again. The window is worked out from the last
   success, which is now an hour old, so this run asks for about one day.
3. It succeeds, and replaces five days of data with one.

The missing days would never be fetched again, because as far as the pipeline
knew, they had been loaded. Replacing is only safe if the new data covers at
least as much as the old, and nothing guaranteed that. Appending needs no such
promise (ADR-0033).

A pipeline is **idempotent** if repeating a run gives the same result. Here
that is true of bronze and silver together: bronze gains a folder, and silver
ends up with the same rows.

## 9. The manifest

Each run writes one JSON file saying what it did. It is the batch control
table, `etl.RunLog`. From our run, shortened:

```json
{
  "run_id": "20261229T115538Z-030736",
  "status": "succeeded",
  "window_from": "2026-12-18T00:00:00Z",
  "window_to": "2026-12-19T00:00:00Z",
  "window_params": ["publishedFrom", "publishedTo"],
  "pages": 2,
  "releases": 149,
  "releases_outside_window": 0,
  "bytes_raw": 912797,
  "bytes_stored": 101624,
  "http": { "requests": 2, "retries": 0, "by_status": { "200": 2 } }
}
```

There are two copies. The one inside the run's folder describes the data beside
it. The one in `_manifests/` is a history of every run **including failures**,
which leave nothing else behind. The incremental load reads that history to
decide where to start next.

## 10. When it fails

| Message | What happened | What to do |
| --- | --- | --- |
| `page N is not JSON` | Probably an HTML error or maintenance page | Try later. Open the URL in a browser if it persists |
| `page N has no 'releases' list` | Valid JSON in a shape we don't expect | Check whether the API has changed |
| `refusing to follow next link to another endpoint` | The link points somewhere new | Find out why before allowing it |
| `next link repeated, paging would loop` | The source sent us in a circle | Rerun. Report it to them if it continues |
| `stopped after N pages; is the window too wide?` | The `max_pages` limit | Use a shorter window |
| A warning about releases `dated outside the window` | The run succeeded, but see section 6 | Check the count in the manifest |

In every error case the staging folder is deleted, earlier runs are untouched,
and a failed manifest is written.

## 11. Try it

Use a separate folder, to keep the demo apart from your real data:

```bash
export TENDER_RADAR_BRONZE_ROOT=/tmp/bronze-demo

# The run in this note. It makes two requests.
uv run python -m tender_radar.ingest.cf --from 2026-12-18T00:00:00Z --to 2026-12-19T00:00:00Z

find /tmp/bronze-demo -type f
```

Look inside a page, and find the procurement that was updated twice:

```bash
zcat /tmp/bronze-demo/source=cf/endpoint=releases/ingest_date=*/run_id=*/page-*.json.gz \
  | jq -r '.releases[] | select(.ocid | startswith("ocds-b5fd17-be8364da")) | [.date, .tag[0], .id] | @tsv'
```

Now predict before you run:

1. Run the same command again for only the morning, `--to
   2026-12-18T12:00:00Z`. How many `run_id=` folders are there now, and are the
   afternoon's releases still in bronze?
2. Repeat the `zcat` command. How many rows does it print this time?

<details>
<summary>Answers</summary>

1. Two. The first folder still holds all 149 releases, afternoon included. The
   second holds the morning's 49.
2. Four. Both updates were published before noon, so each is now in both
   folders: same ocid, same id, stored twice. These are true duplicates, and
   the ones silver's `MERGE` will remove.
</details>

Then `unset TENDER_RADAR_BRONZE_ROOT`. The tests worth reading alongside this
are `test_failure_keeps_earlier_runs_and_records_failed_run` in
`tests/test_ingest_fts.py`, and
`test_same_day_rerun_after_catch_up_loses_nothing` in `tests/test_watermark.py`.

## 12. Check yourself

<details>
<summary>1. Two releases have the same ocid and different ids. Is one of them a duplicate?</summary>

No. They are two events in the same procurement. A duplicate would have the
same id as well.
</details>

<details>
<summary>2. Why does the code write <code>response.content</code> and not <code>json.dumps(body)</code>?</summary>

To keep the bytes as they were sent. Reading JSON and writing it out again can
change spacing, number formats and characters. Bronze has to be the original,
or it can't settle an argument about what the source said.
</details>

<details>
<summary>3. Three releases are published while we are between pages 1 and 2. What does each paging style do?</summary>

`OFFSET` paging returns the last three rows of page 1 again. A cursor carries
on after the last row we saw, so nothing repeats.
</details>

<details>
<summary>4. A run gets a 200 for every page and stores 149 releases. What would make you doubt it?</summary>

A high `releases_outside_window`. The status codes show the source answered,
not that it answered our question.
</details>

<details>
<summary>5. A run fails on page 2 of 2. What is left on disk?</summary>

Everything from earlier runs, no staging folder, and one new failed manifest
in `_manifests/`.
</details>

## Sources

- [OCDS: releases and records](https://standard.open-contracting.org/latest/en/primer/releases_and_records/)
- API behaviour: checked against the live services on 19 and 21 December 2026,
  recorded in [ADR-0030](../adr/0030-bronze-partition-swap.md) and
  [ADR-0031](../adr/0031-cf-published-window-and-window-check.md)
- Append-only bronze: [ADR-0033](../adr/0033-append-only-bronze-run-folders.md)
- Also: [ADR-0006](../adr/0006-bronze-raw-json-adls.md) (bronze) and
  [ADR-0016](../adr/0016-keep-every-ocds-release.md) (keep every release)
