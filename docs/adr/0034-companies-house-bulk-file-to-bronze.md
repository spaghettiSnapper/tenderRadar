# ADR-0034: Store the monthly Companies House bulk file in bronze unchanged, verified before commit

- Status: Proposed
- Date: 2026-12-31
- Deciders: David

## Context

Silver needs every live UK company (about 5.5 million rows) for supplier name
matching and company status. Companies House publishes this once a month as
one zipped CSV, `BasicCompanyDataAsOneFile-YYYY-MM-DD.zip`, 469 MB on
10 December 2026 (design doc, "Sources and access"), at
https://download.companieshouse.gov.uk/. It has no API, no paging and no
published checksum.

Forces:

- The file is large: holding it in memory (as `PoliteClient.get` does with a
  JSON page) would cost about 0.5 GB of RAM in a small container.
- A download can break off part-way and still look like a 200.
- The job runs daily, but the file changes monthly.
- Project rule: no scraping of web pages (ADR-0003).
- Bronze is append-only (ADR-0033).

## Decision

1. **Name the file from the date, don't read the download page.** The snapshot
   for a month is dated the 1st. Try this month's file; on a 404, try last
   month's. Two 404s fail the run with a message that the naming may have
   changed.
2. **Skip what is already stored.** Before any request, look in the run
   manifests for a successful run that stored that file name. If found, record
   a `skipped` manifest and make no request. `--force` downloads it again.
3. **Stream to disk, hash on the way.** `PoliteClient.download` shares the
   retry loop with `get` (pacing, `Retry-After`, back-off) and writes 1 MB
   chunks straight into the run's staging folder while computing SHA-256. A
   body shorter than `Content-Length`, or a connection that drops mid-body,
   is a transient failure: the next attempt starts again from byte zero.
4. **Verify before commit.** The zip must open, every member's CRC-32 must
   match (`ZipFile.testzip()`), and there must be a CSV inside. Only then is
   the run folder renamed into bronze. A failed check leaves only a `failed`
   manifest.
5. **Store the zip as received.** Not unzipped, not re-gzipped. The manifest
   records the file name, snapshot date, URL, bytes, SHA-256, zip members,
   the CSV header columns, response headers (`ETag`, `Last-Modified`) and, if
   an earlier stored file had identical bytes, that run's id.
6. **Partition like everything else:** `source=companieshouse/
   endpoint=basic_company_data/ingest_date=<run day>/run_id=<id>/`. The
   snapshot date lives in the manifest, because the file name already carries it.

## Consequences

- A daily schedule costs nothing on 29 or 30 days of the month: no request,
  just a manifest.
- Memory use stays flat whatever the file size.
- The SHA-256 is *our* fingerprint, not a check against Companies House, which
  publishes none. What it does give us: proof later that silver was loaded from
  exactly these bytes, and a cheap way to see that a forced re-download
  changed nothing.
- `testzip()` reads the full uncompressed CSV once (a few GB). That costs tens
  of seconds per month, which is cheap insurance against loading a broken file.
- Restarting from byte zero on a dropped connection wastes bandwidth on a bad
  day. Acceptable for a monthly file; `Range` resume is the upgrade if it
  happens often.
- Recording the CSV header means a column change shows up in the manifest
  before silver trips over it.
- If Companies House stops dating the file on the 1st, runs fail loudly with
  two 404s rather than loading the wrong thing.
- Each stored month is about 0.5 GB in bronze. At ADLS hot-tier prices that is
  pennies a month; a lifecycle rule can move old months to cool or archive later.

To verify live (the download host was not reachable from the build session on
31 December 2026): the 1st-of-month naming, that `Content-Length` is sent, and
the CSV member name and header.

## Alternatives considered

- **Parse the download page for the link**: finds the file whatever its date,
  but it is scraping a web page, which ADR-0003 rules out, and breaks if the
  page layout changes.
- **`get()` the whole body into memory**: simplest code, but about 0.5 GB of
  RAM for one response, and no way to hash as it arrives.
- **Unzip into bronze**: easier for silver to read, but no longer "as
  received", and about five times the storage. Silver can read the zip directly.
- **Download the multi-part files (`BasicCompanyData-…-partN_M.zip`)**: smaller
  retries, but several files that must all succeed together. One file is
  simpler while a full restart is affordable.
- **Use the Companies House API instead**: 5.5 million companies at 600 calls
  per 5 minutes would take weeks. The API is for niche suppliers only (ADR-0004).
