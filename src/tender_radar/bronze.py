"""Bronze: raw API pages, stored exactly as received (ADR-0006, ADR-0030, ADR-0033).

Layout under the bronze root:

    source=fts/endpoint=releases/ingest_date=2026-12-29/run_id=20261229T060012Z-a1b2c3/
        page-0001.json.gz
        page-0002.json.gz
        manifest.json
    source=companieshouse/endpoint=basic_company_data/ingest_date=2026-12-31/run_id=.../
        BasicCompanyDataAsOneFile-2026-12-01.zip                (bulk files: stored as received)
        manifest.json
    _manifests/source=fts/endpoint=releases/<run_id>.json   (every run, pass or fail)
    _staging/<run_id>/...                                   (only while a run is writing)

Bronze is append-only. Each successful run gets its own `run_id=` folder,
which is never replaced or deleted. A run writes into staging first and moves
the finished folder into place in one rename, so readers never see a
half-written run, and a failed run leaves nothing behind but its manifest.

Two runs can return the same release (the 1-day overlap, or a rerun). That is
expected: silver MERGEs on (source, release id), so the copies collapse there.

This is the local-disk version. ADLS Gen2 with a hierarchical namespace
supports the same directory rename, so the Azure writer (phase 2) keeps the
same pattern.
"""

from __future__ import annotations

import gzip
import json
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

MANIFESTS_DIR = "_manifests"
STAGING_DIR = "_staging"


@dataclass(frozen=True)
class Partition:
    """One bronze partition: a source, an endpoint and the day it was ingested."""

    source: str
    endpoint: str
    ingest_date: date

    @property
    def relpath(self) -> Path:
        return (
            Path(f"source={self.source}")
            / f"endpoint={self.endpoint}"
            / f"ingest_date={self.ingest_date.isoformat()}"
        )


def gzip_bytes(content: bytes) -> bytes:
    """Gzip with a fixed timestamp, so the same input always gives the same bytes."""
    return gzip.compress(content, compresslevel=6, mtime=0)


class LocalBronze:
    """Bronze on the local file system, rooted at `TENDER_RADAR_BRONZE_ROOT`."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def partition_path(self, partition: Partition) -> Path:
        """The day's folder, holding one `run_id=` folder per successful run."""
        return self.root / partition.relpath

    def run_path(self, partition: Partition, run_id: str) -> Path:
        return self.partition_path(partition) / f"run_id={run_id}"

    def begin(self, partition: Partition, run_id: str) -> PartitionWriter:
        """Start writing one run's pages. Nothing is visible until `commit()`."""
        return PartitionWriter(self, partition, run_id)

    def manifests_path(self, source: str, endpoint: str) -> Path:
        return self.root / MANIFESTS_DIR / f"source={source}" / f"endpoint={endpoint}"

    def write_run_manifest(
        self, partition: Partition, run_id: str, manifest: dict[str, Any]
    ) -> Path:
        """Record a run, whatever its outcome, outside any data partition."""
        folder = self.manifests_path(partition.source, partition.endpoint)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{run_id}.json"
        _write_json(path, manifest)
        return path

    def run_manifests(self, source: str, endpoint: str) -> Iterator[tuple[Path, Any]]:
        """Every recorded run for a source and endpoint, as (path, parsed JSON).

        A file that cannot be read or parsed is yielded as (path, None), so the
        caller decides whether to skip it; one corrupt file must not stop ingest.
        """
        folder = self.manifests_path(source, endpoint)
        if not folder.is_dir():
            return
        for path in sorted(folder.glob("*.json")):
            try:
                yield path, json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                yield path, None


class PartitionWriter:
    """Writes one run's pages to staging, then moves them into place in one step."""

    def __init__(self, bronze: LocalBronze, partition: Partition, run_id: str) -> None:
        self.bronze = bronze
        self.partition = partition
        self.run_id = run_id
        self.staging = bronze.root / STAGING_DIR / run_id / partition.relpath
        self.final = bronze.run_path(partition, run_id)
        if self.staging.exists() or self.final.exists():
            raise FileExistsError(f"run {run_id} has already written to bronze")
        self.staging.mkdir(parents=True)
        self.pages = 0
        self.bytes_raw = 0
        self.bytes_stored = 0

    def write_page(self, content: bytes) -> Path:
        """Store one raw response body as the next page, gzipped."""
        self.pages += 1
        path = self.staging / f"page-{self.pages:04d}.json.gz"
        compressed = gzip_bytes(content)
        path.write_bytes(compressed)
        self.bytes_raw += len(content)
        self.bytes_stored += len(compressed)
        return path

    def new_file(self, name: str) -> Path:
        """A path in staging for a file the caller writes itself, such as a large
        download that is streamed straight to disk. Stored as received, not gzipped."""
        unsafe = "/" in name or "\\" in name or name.startswith(".")
        if not name or unsafe or name == "manifest.json":
            raise ValueError(f"not a plain file name: {name!r}")
        path = self.staging / name
        if path.exists():
            raise FileExistsError(f"{name} is already in this run")
        return path

    def commit(self, manifest: dict[str, Any]) -> Path:
        """Add the manifest and move this run's folder into bronze. Nothing is replaced."""
        _write_json(self.staging / "manifest.json", manifest)
        self.final.parent.mkdir(parents=True, exist_ok=True)
        self.staging.rename(self.final)  # one step: readers see all of the run or none
        self._remove_staging_root()
        return self.final

    def abort(self) -> None:
        """Throw away this run's pages. Earlier runs are untouched."""
        self._remove_staging_root()

    def _remove_staging_root(self) -> None:
        shutil.rmtree(self.bronze.root / STAGING_DIR / self.run_id, ignore_errors=True)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
