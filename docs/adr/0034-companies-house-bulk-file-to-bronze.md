# ADR-0034: Store the monthly Companies House bulk file in bronze unchanged, verified before commit

- Status: Proposed
- Date: 2026-12-31
- Deciders: David

## Context

Silver needs every live UK company (about 5.5 million rows) for supplier name
matching and company status. Companies House publishes this as one zipped CSV
listed on https://download.companieshouse.gov.uk/en_output.html. There is no
API for the file, no paging and no published checksum.

Checked live on 31 December 2026:

- The file was `BasicCompanyDataAsOneFile-2026-12-31.zip`: 491,927,550 bytes
  (the page says "469Mb"), sent with `Content-Length`, `Last-Modified` 31 Dec
  06:02 GMT. Inside is one CSV, `BasicCompanyDataAsOneFile-2026-12-31.csv`,
  2.8 GB, with 55 columns starting `CompanyName, CompanyNumber`.
- **The date in the name is the publication date**, not a fixed day:
  `…-2026-12-01.zip` and `…-2026-11-01.zip` are 404s. The page says the
  snapshot is "updated within 5 working days of the previous month end".
- The `ETag` ends in `-59`, the form of a multipart upload, so it is not an
  MD5 of the file and can't serve as a checksum.
- The page also lists the same data split into seven part files.

Forces:

- The file is large: holding it in memory (as `PoliteClient.get` does with a
  JSON page) would cost about 0.5 GB of RAM in a small container.
- A download can break off part-way and still look like a 200.
- The job runs daily, but the file changes monthly.
- Project rule: use only documented APIs and bulk files, no scraping of web
  pages (ADR-0003).
- Bronze is append-only (ADR-0033).

## Decision

1. **Find the file name on the download page.** Fetch the page and take the
   newest `BasicCompanyDataAsOneFile-YYYY-MM-DD.zip` link; nothing else on the
   page is read. This is how Companies House documents getting the bulk file,
   so it falls under ADR-0003's "bulk files", not its "scraping": we take no
   data from HTML. If the link is missing the run fails, saying the page or
   naming may have changed.
2. **Skip what is already stored.** Look in the run manifests for a
   successful run that stored that file name. If found, record a `skipped`
   manifest without downloading. `--force` downloads it again.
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

- A daily schedule costs one small page request on the days nothing is new,
  and downloads the file once per new snapshot, whenever it appears.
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
- If the page changes so the link can't be found, runs fail loudly rather
  than loading the wrong thing. The regex is deliberately narrow: it only
  matches the single-file name.
- Each stored month is about 0.5 GB in bronze. At ADLS hot-tier prices that is
  pennies a month; a lifecycle rule can move old months to cool or archive later.

A live run on 31 December 2026 took 19 seconds end to end (download and full
CRC check), and a second run skipped after one page request.

## Alternatives considered

- **Work out the name from the date** (my first version assumed the 1st of
  the month): no HTML at all, but the live check showed the date is the
  publication day, so it would 404. Probing each day backwards would cost up
  to ~35 requests to find one file.
- **`get()` the whole body into memory**: simplest code, but about 0.5 GB of
  RAM for one response, and no way to hash as it arrives.
- **Unzip into bronze**: easier for silver to read, but no longer "as
  received", and about five times the storage. Silver can read the zip directly.
- **Download the multi-part files (`BasicCompanyData-…-partN_M.zip`)**: smaller
  retries, but several files that must all succeed together. One file is
  simpler while a full restart is affordable.
- **Use the Companies House API instead**: 5.5 million companies at 600 calls
  per 5 minutes would take weeks. The API is for niche suppliers only (ADR-0004).
