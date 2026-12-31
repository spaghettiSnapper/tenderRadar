"""Companies House: the monthly "basic company data" bulk file into bronze.

    uv run python -m tender_radar.ingest.companies_house           # latest file, if new
    uv run python -m tender_radar.ingest.companies_house --force   # download it again

Companies House publishes a snapshot of every live company as one zipped CSV,
`BasicCompanyDataAsOneFile-YYYY-MM-DD.zip`, listed on its download page
https://download.companieshouse.gov.uk/en_output.html. Checked live on
31 December 2026: the file then was `BasicCompanyDataAsOneFile-2026-12-31.zip`,
491,927,550 bytes, sent with `Content-Length`, and the page says the snapshot
is "updated within 5 working days of the previous month end". The date in the
name is the day it was published, not a fixed day of the month. Silver loads it into
`company_basic` for supplier name matching and company status (design doc,
"Medallion flow"). This module only gets the file into bronze, safely:

1. **Find** the current file name on the download page. We read only the
   one link to the bulk file, never data from the page (ADR-0034 explains why
   this is not the scraping ADR-0003 rules out).
2. **Skip** if a successful run has already stored that file, so a daily
   schedule downloads it once a month, not 30 times. A skipped run makes one
   small request (the page) and no download.
3. **Stream** it to staging through `PoliteClient.download`, hashing as it
   arrives: the body is never held in memory.
4. **Verify** it before it becomes visible: the byte count matches
   `Content-Length`, the zip opens, every member's CRC-32 matches, and there
   is a CSV inside. Companies House publishes no checksum of its own, so the
   SHA-256 we record is our fingerprint for later runs and for silver, not a
   check against theirs.
5. **Commit** the zip unchanged, with a manifest, into its own run folder
   (append-only bronze, ADR-0033).

Decisions and trade-offs: ADR-0034.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from tender_radar import __version__
from tender_radar.bronze import LocalBronze, Partition
from tender_radar.http_client import (
    COMPANIES_HOUSE_DOWNLOAD,
    PoliteClient,
    SourceError,
)
from tender_radar.ingest.ocds import IngestError, new_run_id

log = logging.getLogger(__name__)

SOURCE = "companieshouse"
ENDPOINT = "basic_company_data"
DOWNLOAD_PAGE = "https://download.companieshouse.gov.uk/en_output.html"

# The single-file snapshot. The page also links the same data split into parts
# (BasicCompanyData-YYYY-MM-DD-partN_M.zip); this pattern deliberately skips those.
_FILE_LINK = re.compile(
    r"""href\s*=\s*["']?([^"'\s>]*?(BasicCompanyDataAsOneFile-(\d{4}-\d{2}-\d{2})\.zip))""",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SnapshotFile:
    """One bulk file offered on the download page."""

    url: str
    name: str
    snapshot_date: date


def find_latest_snapshot(page_html: str, page_url: str = DOWNLOAD_PAGE) -> SnapshotFile:
    """The newest single-file snapshot linked from the download page."""
    found: dict[date, SnapshotFile] = {}
    for href, name, day in _FILE_LINK.findall(page_html):
        try:
            snapshot_date = date.fromisoformat(day)
        except ValueError:
            continue
        found[snapshot_date] = SnapshotFile(urljoin(page_url, href), name, snapshot_date)
    if not found:
        raise IngestError(
            f"no BasicCompanyDataAsOneFile-YYYY-MM-DD.zip link on {page_url}; "
            "the page or the file naming may have changed"
        )
    return found[max(found)]


def stored_snapshots(bronze: LocalBronze) -> dict[str, dict[str, Any]]:
    """Snapshot file name -> manifest of the successful run that stored it."""
    stored: dict[str, dict[str, Any]] = {}
    for _path, manifest in bronze.run_manifests(SOURCE, ENDPOINT):
        if isinstance(manifest, dict) and manifest.get("status") == "succeeded":
            name = manifest.get("file_name")
            if isinstance(name, str):
                stored[name] = manifest
    return stored


def verify_zip(path: Path) -> dict[str, Any]:
    """Check the archive is whole and describe it. Raises IngestError if not.

    `testzip()` decompresses every member and compares its CRC-32 with the one
    in the archive, so this reads the full uncompressed CSV once (a few GB,
    tens of seconds), without keeping it in memory.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            bad = archive.testzip()
            if bad is not None:
                raise IngestError(f"{path.name}: CRC mismatch in member {bad}")
            members = [
                {"name": i.filename, "bytes": i.file_size, "compressed_bytes": i.compress_size}
                for i in archive.infolist()
                if not i.is_dir()
            ]
            csvs = [m["name"] for m in members if m["name"].lower().endswith(".csv")]
            if not csvs:
                raise IngestError(f"{path.name}: no CSV inside (members: {members})")
            with archive.open(csvs[0]) as raw:
                header = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="").readline()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error) as exc:
        raise IngestError(f"{path.name}: not a readable zip: {exc}") from exc
    return {
        "members": members,
        "csv_member": csvs[0],
        "csv_columns": [c.strip() for c in header.rstrip("\r\n").split(",")],
    }


def ingest_snapshot(
    client: PoliteClient,
    bronze: LocalBronze,
    *,
    force: bool = False,
    page_url: str = DOWNLOAD_PAGE,
    now: datetime | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Store the newest monthly snapshot in bronze unless it is already there.

    Returns the run manifest, whose status is `succeeded`, `skipped` or (after
    which the error is raised) `failed`. Every run's manifest is recorded.
    """
    started = now or datetime.now(UTC)
    run_id = run_id or new_run_id(started)
    partition = Partition(SOURCE, ENDPOINT, started.astimezone(UTC).date())
    manifest: dict[str, Any] = {
        "run_id": run_id,
        "source": SOURCE,
        "endpoint": ENDPOINT,
        "ingest_date": partition.ingest_date.isoformat(),
        "started_at": started.isoformat(),
        "code_version": __version__,
        "status": "running",
    }

    writer = None
    try:
        page = client.get(page_url, headers={"Accept": "text/html"})
        snapshot = find_latest_snapshot(page.text, str(page.url))
        manifest |= {
            "file_name": snapshot.name,
            "file_url": snapshot.url,
            "snapshot_date": snapshot.snapshot_date.isoformat(),
        }

        earlier = stored_snapshots(bronze).get(snapshot.name)
        if earlier is not None and not force:
            manifest |= {
                "status": "skipped",
                "reason": f"already stored by run {earlier.get('run_id')}",
                "finished_at": _now_iso(),
                "requests": client.stats.requests,
            }
            bronze.write_run_manifest(partition, run_id, manifest)
            log.info("%s: %s already in bronze; nothing to do", SOURCE, snapshot.name)
            return manifest

        writer = bronze.begin(partition, run_id)
        log.info("%s: downloading %s", SOURCE, snapshot.url)
        download = client.download(snapshot.url, writer.new_file(snapshot.name))
        archive = verify_zip(download.path)
    except (SourceError, IngestError, OSError) as exc:
        if writer is not None:
            writer.abort()
        manifest |= {
            "status": "failed",
            "error": str(exc),
            "finished_at": _now_iso(),
            "requests": client.stats.requests,
            "retries": client.stats.retries,
        }
        bronze.write_run_manifest(partition, run_id, manifest)
        log.error("%s ingest %s failed: %s", SOURCE, run_id, exc)
        raise

    manifest |= {
        "bytes": download.bytes,
        "sha256": download.sha256,
        "content_length": download.content_length,
        "response_headers": download.headers,
        "same_bytes_as_run": _same_bytes_as(bronze, download.sha256),
        **archive,
        "requests": client.stats.requests,
        "retries": client.stats.retries,
        "throttled": client.stats.throttled,
        "seconds_waited": round(client.stats.seconds_waited, 1),
        "status": "succeeded",
        "finished_at": _now_iso(),
    }
    manifest["partition"] = str(writer.commit(manifest))
    bronze.write_run_manifest(partition, run_id, manifest)
    log.info(
        "%s ingest %s: %s, %.0f MB, sha256 %s -> %s",
        SOURCE,
        run_id,
        snapshot.name,
        download.bytes / 1e6,
        download.sha256[:12],
        manifest["partition"],
    )
    return manifest


def _same_bytes_as(bronze: LocalBronze, sha256: str) -> str | None:
    """The run id of an earlier stored file with identical bytes, if any (a forced
    re-download, or a month where Companies House republished the same file)."""
    for manifest in stored_snapshots(bronze).values():
        if manifest.get("sha256") == sha256:
            return manifest.get("run_id")
    return None


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def main(argv: list[str] | None = None) -> None:
    from tender_radar.settings import ConfigError, load_settings

    parser = argparse.ArgumentParser(
        description="Store the latest Companies House basic company data snapshot in bronze."
    )
    parser.add_argument(
        "--force", action="store_true", help="download even if this snapshot is stored"
    )
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"Configuration error: {exc}") from None
    logging.basicConfig(level=settings.runtime.log_level, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    bronze = LocalBronze(settings.runtime.bronze_root)
    with PoliteClient(COMPANIES_HOUSE_DOWNLOAD) as client:
        try:
            manifest = ingest_snapshot(client, bronze, force=args.force)
        except (SourceError, IngestError, OSError) as exc:
            raise SystemExit(f"{SOURCE} ingest failed: {exc}") from None
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
