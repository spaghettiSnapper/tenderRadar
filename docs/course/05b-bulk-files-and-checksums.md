# Bulk files: downloading a big file safely, and knowing it arrived whole

Notes 04 and 05 were about APIs that hand you data in small pages. Companies
House also publishes something different: one large file, once a month. This
note explains how we download it without running out of memory, how we know
it arrived whole, and why it only downloads once a month even though the job
runs every day.

Contents:
[1 The problem](#1-the-problem) ·
[2 Terms](#2-terms) ·
[3 Streaming instead of loading](#3-streaming-instead-of-loading) ·
[4 Knowing the file is whole](#4-knowing-the-file-is-whole) ·
[5 Which file?](#5-which-file) ·
[6 Once a month, not every day](#6-once-a-month-not-every-day) ·
[7 The code, step by step](#7-the-code-step-by-step) ·
[8 What can go wrong](#8-what-can-go-wrong) ·
[9 Try it](#9-try-it) ·
[10 Check yourself](#10-check-yourself)

## 1. The problem

To spot a supplier in a contract notice and check its health, silver needs a
list of every live UK company: name, number, status, postcode. There are about
5.5 million. Companies House publishes them as
`BasicCompanyDataAsOneFile-2026-12-31.zip`: one zip of 492 MB, containing one
CSV of 2.8 GB with 55 columns (checked 31 December 2026).

The obvious approach is the one we use for API pages:

```python
response = client.get(url)  # the whole body is now in memory
path.write_bytes(response.content)
```

That has three problems.

- **Memory.** `response.content` holds all 492 MB in RAM. Our container job
  will run with 0.5 to 1 GB, and Python needs room for other things.
  The T-SQL equivalent is `SELECT *` into a table variable with no `WHERE`:
  fine on your laptop, fails in production.
- **Silent truncation.** If the connection drops at 300 MB, some servers and
  proxies just close the stream. You can end up with 300 MB on disk, a 200
  status code, and no exception. A 300 MB zip with the end missing is not a
  smaller version of the data: it usually won't open at all, or worse, opens
  and fails halfway through loading.
- **Waste.** The job runs daily. The file changes monthly. Downloading
  492 MB thirty times a month to get one new file is rude to Companies House
  and slow for us.

## 2. Terms

- **Bulk file**: a whole dataset published as a file, instead of an API you
  page through. Common for registers and reference data.
- **Snapshot**: a copy of the whole dataset as it was on one date. The file
  is not a list of changes; next month's file replaces this one entirely.
- **Streaming**: reading a response body a piece (a *chunk*) at a time and
  dealing with each piece before reading the next, so only one chunk is in
  memory at once. Like a `FAST_FORWARD` cursor or `bcp` reading row batches,
  rather than loading everything into a temp table first.
- **`Content-Length`**: an HTTP response header where the server says how many
  bytes the body will be. If fewer arrive, something went wrong.
- **Checksum / hash**: a short fingerprint computed from every byte of a
  file. Change one byte and the fingerprint changes completely. Two kinds
  appear here:
  - **CRC-32**: a 4-byte checksum built into every zip file, one per file
    inside it. Fast, designed to catch accidental damage. SQL Server's
    `CHECKSUM()` is the same idea, and also not designed to resist tampering.
  - **SHA-256**: a 32-byte cryptographic hash (shown as 64 hex characters).
    Practically impossible for two different files to share one. SQL Server's
    `HASHBYTES('SHA2_256', ...)` computes the same function.
- **Zip member**: a file inside a zip archive. Ours has one: the CSV.
- **Staging**: the private folder a run writes into before it is visible in
  bronze (note 04). Same idea as loading a staging table, then
  `ALTER TABLE ... SWITCH` into the real one.

## 3. Streaming instead of loading

httpx, the HTTP library under our `PoliteClient`, can return a response
before the body has been read. You then pull the body out in chunks:

```python
request = http.build_request("GET", url, headers={"Accept": "*/*"})
response = http.send(request, stream=True)  # headers are here, body is not yet
with dest.open("wb") as out:
    for chunk in response.iter_bytes(1024 * 1024):  # 1 MB at a time
        out.write(chunk)
```

Line by line:

- `build_request` + `send(..., stream=True)`: send the request, read the
  status line and headers, and stop. The body is still on the network.
- `Accept: */*`: our client normally sends `Accept: application/json`. A
  zip is not JSON, and a strict server could refuse with 406, so the download
  says it will take anything.
- `iter_bytes(1024 * 1024)`: hand back the body 1 MB at a time. Memory use is
  about 1 MB however big the file is.
- `out.write(chunk)`: each chunk goes straight to disk.

While each chunk passes through, we also feed it to a hash:

```python
sha256 = hashlib.sha256()
for chunk in response.iter_bytes(chunk_size):
    out.write(chunk)
    sha256.update(chunk)
...
sha256.hexdigest()  # '3f9a…' 64 hex characters
```

`update()` can be called many times; the result is the same as hashing the
whole file in one go. So we get the fingerprint for free, without reading the
file a second time.

### Keeping the politeness

Note 03 built one retry loop: pace requests, honour `Retry-After` on 429/503,
back off on 500/502/504 and dropped connections, give up after 5 attempts.
`download()` must follow exactly the same rules, so this PR moved that loop
into one private method, `_with_retries(url, send, on_success)`:

- `send` makes one attempt and returns a response. For `get()` it is a normal
  GET; for `download()` it is the streamed send above.
- `on_success` turns a 2xx response into a result. For `get()` it returns the
  response; for `download()` it streams the body to disk.

If `on_success` raises a network error part-way through the body, the loop
treats it like any other transient failure: wait, then try again. Because
`dest.open("wb")` truncates the file, the next attempt starts from byte zero.

## 4. Knowing the file is whole

We check three things, cheapest first.

**1. The byte count.** After the last chunk, compare what we wrote with what
the server promised:

```python
expected = response.headers.get("Content-Length")
if expected is not None and expected.isdigit() and int(expected) != written:
    raise IncompleteBody(f"got {written} of {expected} bytes")
```

`IncompleteBody` is caught by the retry loop as transient. This catches the
"connection closed early, no error" case from section 1. It cannot catch
damage that keeps the length the same.

**2. Every CRC inside the zip.** A zip stores a CRC-32 for each member,
computed by whoever made the zip. Python can check them all:

```python
with zipfile.ZipFile(path) as archive:
    bad = archive.testzip()  # None if every member's CRC matches
```

`testzip()` decompresses every member and compares. It reads the full CSV
(2.8 GB uncompressed) once, streaming, so it takes a few seconds to tens of
seconds but no extra memory. The whole real run, download included, took 19
seconds on 31 December 2026. This catches flipped bits and a broken end-of-file, which is
where a zip keeps its table of contents. A truncated zip usually fails even
earlier, with `BadZipFile`, because that table is missing.

**3. It contains what we expect.** At least one member ends in `.csv`, and we
read its first line to record the column names. If Companies House renames a
column, the manifest shows it before silver fails on it.

### What about SHA-256? Who are we checking against?

You might expect to compare our SHA-256 with one Companies House publishes.
**They don't publish one.** The server does send an `ETag` header, and some
servers make that the file's MD5, but this one ends in `-59`: the mark of a
file uploaded in 59 parts, whose ETag is a hash of hashes, not of the file. So the hash
is not a check on arrival. It is a fingerprint we keep, which lets us:

- prove later that silver was loaded from *exactly* these bytes (lineage);
- see that a forced re-download produced an identical file
  (`same_bytes_as_run` in the manifest);
- spot if someone or something changed a file in bronze after it was written.

The CRCs do the arrival check. The SHA-256 does the "is this still the file
we got" check. Being clear about which hash does which job is the point.

## 5. Which file?

The file name has a date in it. Which date?

My first version guessed: "the monthly snapshot will be dated the 1st", so
it could work out the name with no extra request. When the download host was
reachable, the guess turned out wrong:

```bash
curl -sI https://download.companieshouse.gov.uk/BasicCompanyDataAsOneFile-2026-12-01.zip
# HTTP/2 404
curl -sI https://download.companieshouse.gov.uk/BasicCompanyDataAsOneFile-2026-12-31.zip
# HTTP/2 200, content-length: 491927550
```

The date is the day the file was **published**, and the page only promises
"within 5 working days of the previous month end". You can't compute it. (A
good lesson in itself: an assumption that was only in a design doc became a
404 the first time it met the real server. That is why every source fact in
this repo is checked live and dated.)

So the run reads the official download page,
`https://download.companieshouse.gov.uk/en_output.html`, and takes one thing
from it: the link to the single-file snapshot.

```python
_FILE_LINK = re.compile(
    r"""href\s*=\s*["']?([^"'\s>]*?(BasicCompanyDataAsOneFile-(\d{4}-\d{2}-\d{2})\.zip))""",
    re.IGNORECASE,
)
```

Reading the pattern from the inside out:

- `BasicCompanyDataAsOneFile-(\d{4}-\d{2}-\d{2})\.zip`: the file name, with the
  date captured as a group. `\d{4}` is four digits. The part files are named
  `BasicCompanyData-2026-12-31-part1_7.zip`, which doesn't match, on purpose.
- `[^"'\s>]*?`: anything before the name inside the link (a folder, or a full
  URL), stopping at a quote, a space or `>`.
- `href\s*=\s*["']?`: it must be the target of a link, with or without quotes.

`find_latest_snapshot` collects every match, keeps the newest date, and turns
the (usually relative) link into a full URL with `urljoin(page_url, href)`. No
match at all fails the run with "the page or the file naming may have
changed".

**Isn't this scraping?** ADR-0003 says we use "documented APIs and bulk files"
and don't scrape web pages. Scraping means taking *data* out of HTML meant for
people, like notice details from a tender page. Here the data is the bulk
file, and the page is how Companies House tells you where it is. We read one
link and nothing else. ADR-0034 records that reading, so it is a decision, not
a quiet exception.

## 6. Once a month, not every day

Once it knows the file name, the run looks through its own history:

```python
def stored_snapshots(bronze):
    stored = {}
    for _path, manifest in bronze.run_manifests(SOURCE, ENDPOINT):
        if isinstance(manifest, dict) and manifest.get("status") == "succeeded":
            stored[manifest["file_name"]] = manifest
    return stored
```

If that file name is already there, the run writes a `skipped` manifest and
stops after **one small request** (the page), without downloading. This is the same idea as the
high-water mark in note 05: the run manifests are the state, so there is no
separate "last downloaded" setting to drift out of step.

In T-SQL terms:

```sql
IF EXISTS (SELECT 1 FROM etl.RunLog
           WHERE Source = 'companieshouse' AND FileName = @file AND Status = 'succeeded')
    RETURN;   -- already loaded this file
```

Notice the check is by file name, not by calendar month. If Companies House
publishes twice in a month, we take both; if it publishes late, we just keep
skipping until the new name appears.

`--force` skips the check, for when you want to download again on purpose.
Bronze is append-only (ADR-0033), so the new copy goes in a new run folder
beside the old one; nothing is overwritten.

## 7. The code, step by step

`ingest_snapshot()` in `src/tender_radar/ingest/companies_house.py`:

1. Make a run id and a partition:
   `source=companieshouse/endpoint=basic_company_data/ingest_date=<today>`.
2. Fetch the download page and find the newest single-file link.
3. Then:
   - if a successful run already stored that file (and no `--force`): write a
     `skipped` manifest, return;
   - start a staging folder (`bronze.begin`), and ask it for a path with
     `writer.new_file(name)`. `new_file` refuses names with `/`, `\`, a leading
     `.`, or `manifest.json`, so a strange name can't write outside the run
     folder or overwrite the manifest;
   - `client.download(url, path)`;
   - `verify_zip(path)`: CRCs, a CSV, its header.
4. If anything failed (network, verification, disk): throw away staging,
   write a `failed` manifest with the error, re-raise.
5. Otherwise write the manifest into the folder and rename it into bronze
   (`writer.commit`), then record the manifest in `_manifests/` too.

The manifest from the real run on 31 December 2026 (shortened):

```json
{
  "status": "succeeded",
  "file_name": "BasicCompanyDataAsOneFile-2026-12-31.zip",
  "snapshot_date": "2026-12-31",
  "bytes": 491927550,
  "content_length": 491927550,
  "sha256": "c2c50f4204bd546a61aa25a31d8bffa544cf3311d4b91b7cbbb645d31581c80f",
  "members": [{"name": "BasicCompanyDataAsOneFile-2026-12-31.csv",
               "bytes": 2801821337, "compressed_bytes": 491927320}],
  "csv_columns": ["CompanyName", "CompanyNumber", "RegAddress.CareOf", "…55 in all"],
  "same_bytes_as_run": null,
  "requests": 2,
  "retries": 0
}
```

`requests` is 2: the page, then the file.

Why keep the zip zipped? Bronze stores data **as received** (note 04). Unzipped
it would be about five times bigger, and silver can read a CSV straight out of
a zip.

## 8. What can go wrong

| What happens | What you see | Why it's handled that way |
| --- | --- | --- |
| Connection drops mid-file | `retries` goes up; run succeeds on a later attempt | Transient; restart from byte zero |
| Body shorter than `Content-Length`, no error | Same as above | `IncompleteBody` is treated as transient |
| It keeps dropping | Run fails after 5 attempts, `failed` manifest | Don't retry forever; a person should look |
| Server sends an HTML error page with a 200 | `not a readable zip` | Verification catches it; nothing reaches bronze |
| Bits flipped in transit or on disk | `CRC mismatch` or a zlib error | Same |
| No new file yet | `skipped`, one page request | Normal on most days |
| Page changes, or the file is renamed | "the page or the file naming may have changed" | Fail loudly rather than guess |
| Page links a file that isn't there | 404, `failed` manifest | A 404 is not retried: it won't fix itself |
| A column is renamed | Run succeeds, `csv_columns` differs from last month | Silver (phase 4) will compare and stop |
| Disk fills up mid-download | `OSError`, `failed` manifest, staging removed | Nothing half-written is left visible |

Not handled on purpose: resuming from where a download stopped (HTTP `Range`).
It saves bandwidth on a bad day, but adds code and testing for a monthly file.
If downloads often fail late, that is the upgrade.

## 9. Try it

### Watch a hash change completely

```bash
uv run python -c "
import hashlib
print(hashlib.sha256(b'Tender Radar').hexdigest())
print(hashlib.sha256(b'Tender radar').hexdigest())
"
```

One letter changes case and the whole fingerprint changes. Now check that
hashing in pieces gives the same answer:

```bash
uv run python -c "
import hashlib
h = hashlib.sha256(); h.update(b'Tender '); h.update(b'Radar')
print(h.hexdigest() == hashlib.sha256(b'Tender Radar').hexdigest())
"
```

### Break a zip and watch verification catch it

Save as `breakzip.py` outside the repo:

```python
import io, zipfile
from pathlib import Path
from tender_radar.ingest.companies_house import verify_zip
from tender_radar.ingest.ocds import IngestError

buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("data.csv", "CompanyName,CompanyNumber\n" + "EXAMPLE LTD,00000001\n" * 5000)
good = buf.getvalue()

for label, body in [
    ("whole", good),
    ("cut in half", good[: len(good) // 2]),
    ("one byte flipped", good[:100] + bytes([good[100] ^ 0xFF]) + good[101:]),
]:
    Path("x.zip").write_bytes(body)
    try:
        print(label, "->", verify_zip(Path("x.zip"))["csv_columns"])
    except IngestError as e:
        print(label, "-> rejected:", e)
```

```bash
uv run python /path/to/breakzip.py
```

Before you run it, predict which line each case fails on. Which check catches
the half file, and which catches the flipped byte?

<details>
<summary>Answer</summary>

The half file fails to open at all (`BadZipFile`): a zip's table of contents
is at the end, and that half is gone. The flipped byte opens fine and fails
when the data is decompressed and checked, as a CRC mismatch or a zlib error.
</details>

### Run the tests for this note

```bash
uv run pytest -q tests/test_ingest_companies_house.py tests/test_http_client.py -k "download or snapshot or zip or month"
```

Read `test_a_body_cut_short_is_retried_from_the_start`: it serves 100 bytes
with a `Content-Length` of the full file, then the full file.

### The real thing (about 490 MB, under a minute)

```bash
export TENDER_RADAR_BRONZE_ROOT=/tmp/bronze-ch
uv run python -m tender_radar.ingest.companies_house    # downloads
uv run python -m tender_radar.ingest.companies_house    # "skipped" after one page request
ls /tmp/bronze-ch/source=companieshouse/endpoint=basic_company_data/*/
unset TENDER_RADAR_BRONZE_ROOT
```

## 10. Check yourself

<details>
<summary>1. Why not just <code>client.get(url)</code> and write <code>response.content</code> to disk?</summary>

It holds the whole 492 MB body in memory before writing a byte, and can't
hash or check it as it arrives. Streaming keeps memory at about one chunk.
</details>

<details>
<summary>2. A download "succeeds" with a 200 but the file is 300 MB instead of 492 MB. Which check catches it first?</summary>

The byte count against `Content-Length`. It raises `IncompleteBody`, which the
retry loop treats as transient, so the download starts again.
</details>

<details>
<summary>3. Companies House publishes no checksum. So what is our SHA-256 for?</summary>

It's our fingerprint of what we received: lineage from silver back to exact
bytes, spotting that a forced re-download was identical, and detecting later
changes to bronze. The zip's own CRCs are what check the file on arrival.
</details>

<details>
<summary>4. Why does the run read the download page, when the project rule is "no scraping"?</summary>

The file's date is its publication day, which can't be worked out in advance
(the 1st-of-month guess was a 404). The page is the documented way to find the
bulk file, and we read only that one link, no data. Scraping is taking data
out of HTML; this is finding a file. ADR-0034 records it.
</details>

<details>
<summary>5. The new file isn't up yet and last month's is stored. What does the daily run do?</summary>

One request for the page, finds last month's file name, sees it stored,
records a `skipped` manifest. No download.
</details>

<details>
<summary>6. Why is the zip stored zipped in bronze?</summary>

Bronze keeps data as received, and unzipped it would be about five times the
size. Silver can read the CSV straight from the zip.
</details>

## Sources

- Our decision: [ADR-0034](../adr/0034-companies-house-bulk-file-to-bronze.md);
  the retry rules are [ADR-0029](../adr/0029-polite-http-client.md), append-only
  bronze is [ADR-0033](../adr/0033-append-only-bronze-run-folders.md)
- File name, size, headers and CSV columns from a live run on 31 December 2026;
  publication timing from the download page
  (<https://download.companieshouse.gov.uk/en_output.html>)
- httpx streaming: <https://www.python-httpx.org/quickstart/#streaming-responses>
- Python `zipfile.ZipFile.testzip`: <https://docs.python.org/3/library/zipfile.html>
