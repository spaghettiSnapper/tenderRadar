# OCDS releases, cursor paging and the bronze layer

## The idea: releases and records

The Open Contracting Data Standard (OCDS) describes a procurement as a series
of **releases**: one per notice or update (a tender, an award, a contract
change, a termination). Every release for the same procurement shares an
**ocid**. A **record** compiles all releases for one ocid into a current view.

T-SQL analogy: releases are the rows of an audit or history table, one per
change; a record is the current-state row you would get by taking the latest
value of each column. Tender Radar keeps the releases (ADR-0016), because the
history is how we see contracts being extended.

Each tag tells you what a release is. From four hours of Find a Tender data
on 18 December 2026 the tags included `tender`, `award`, `contract`,
`tenderUpdate`, `contractAmendment` and `contractTermination`.

## Cursor paging

The API returns at most 100 releases a page. Rather than page numbers, each
page ends with a full URL for the next one:

```json
"links": { "next": "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?limit=100&updatedFrom=...&cursor=dXBk..." }
```

The `cursor` is an opaque bookmark. The last page has no `links` at all. So the
loop is: call the first URL with the window, store the page, follow
`links.next` exactly as given, and stop when there isn't one.

Why cursors, not `OFFSET`? T-SQL analogy: `OFFSET 5000 ROWS FETCH NEXT 100`
gets slower and can skip or repeat rows if data changes between calls. A
cursor is keyset paging, `WHERE id < @last_seen_id ORDER BY id DESC`, which is
stable and fast. The cursor here even decodes to something like
`...|nextCursor=772376`, which is exactly that kind of key.

Two guards in `ingest/fts.py`: follow next links only to the same endpoint,
and stop if a cursor repeats, so a bug on their side can't make us loop.

## Two sources, one loop

Find a Tender and Contracts Finder serve the same OCDS shape, so
`ingest/ocds.py` holds one paging loop and each source is a small
`OcdsEndpoint`: its URL, its window parameters and its politeness policy.
They differ in ways that matter:

| | Find a Tender | Contracts Finder |
| --- | --- | --- |
| Window parameters | `updatedFrom` / `updatedTo` | `publishedFrom` / `publishedTo` (no updated filter) |
| Bare date allowed | No, needs a time | Yes |
| Rate-limit signal | 429 / 503 with `Retry-After` | 403, wait 5 minutes |
| `stages=a,b,c` | Silently returns nothing | Works |

**Unknown parameters are silently ignored.** Ask Contracts Finder for
`updatedFrom` and you get a 200 with today's newest notices, not your window.
T-SQL analogy: a typo in a `WHERE` column would fail to compile, but here it
is as if the `WHERE` clause were quietly dropped. So every run counts releases
dated outside the window (`releases_outside_window` in the manifest): a
reconciliation check, like comparing row counts after a load.

## The bronze layer

Bronze stores what the API sent, byte for byte, gzipped:

```
bronze/source=fts/endpoint=releases/ingest_date=2026-12-19/run_id=20261219T060012Z-a1b2c3/page-0001.json.gz
```

The `key=value` folder names are **Hive-style partitions**: tools such as
Spark, DuckDB and Synapse read them as columns and can skip folders. Think of
them as a partitioned table's partition function, where the folder is the
partition.

**Staging, then one move.** A run writes to `_staging/<run_id>/`, then moves
the finished folder to `ingest_date=.../run_id=<run_id>/` in one rename.
Readers never see a half-written run, and a failed run leaves nothing behind.
Bronze is **append-only**: a rerun adds another `run_id=` folder and never
replaces an earlier one (ADR-0033). T-SQL analogy: an insert-only landing
table; de-duplication waits for the `MERGE` into silver.

**The run manifest** is the batch control table: one JSON document per run
with the window, pages, releases, bytes, HTTP stats and outcome. Failed runs
get one too, under `_manifests/`.

## Try it

```bash
uv run python -m tender_radar.ingest.fts --from 2026-12-18T12:00:00Z --to 2026-12-18T16:00:00Z
uv run python -m tender_radar.ingest.cf --from 2026-12-18T00:00:00Z --to 2026-12-19T00:00:00Z
zcat data/bronze/source=fts/endpoint=releases/ingest_date=*/run_id=*/page-0001.json.gz | head -c 600
cat data/bronze/source=fts/endpoint=releases/ingest_date=*/run_id=*/manifest.json
```

Run it twice and check that you get a second `run_id=` folder and the first is untouched.
