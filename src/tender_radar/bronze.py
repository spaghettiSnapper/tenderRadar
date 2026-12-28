"""Bronze: raw API pages, stored exactly as received (ADR-0006, ADR-0030).

Layout under the bronze root:

    source=fts/endpoint=releases/ingest_date=2026-12-19/
        page-0001.json.gz
        page-0002.json.gz
        manifest.json
    _manifests/source=fts/endpoint=releases/<run_id>.json   (every run, pass or fail)
    _staging/<run_id>/...                                   (only while a run is writing)

A run writes into its own staging folder and only replaces the live partition
when every page is safely written. So a failed run never leaves a half-written
partition, and rerunning a day replaces that day's pages completely: no
duplicates, no stale pages left over from a longer earlier run.

This is the local-disk version. ADLS Gen2 with a hierarchical namespace
supports the same directory renames, so the Azure writer (phase 2) keeps the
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
TRASH_DIR = "_trash"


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
        return self.root / partition.relpath

    def begin(self, partition: Partition, run_id: str) -> PartitionWriter:
        """Start writing a partition. Nothing is visible until `commit()`."""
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
    """Writes one run's pages to staging, then swaps them in as the partition."""

    def __init__(self, bronze: LocalBronze, partition: Partition, run_id: str) -> None:
        self.bronze = bronze
        self.partition = partition
        self.run_id = run_id
        self.staging = bronze.root / STAGING_DIR / run_id / partition.relpath
        if self.staging.exists():
            raise FileExistsError(f"staging folder already exists for run {run_id}")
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

    def commit(self, manifest: dict[str, Any]) -> Path:
        """Add the manifest and replace the live partition with this run's pages."""
        _write_json(self.staging / "manifest.json", manifest)
        final = self.bronze.partition_path(self.partition)
        final.parent.mkdir(parents=True, exist_ok=True)

        trash = self.bronze.root / TRASH_DIR / self.run_id
        if final.exists():
            trash.parent.mkdir(parents=True, exist_ok=True)
            final.rename(trash)  # move the old partition aside in one step
        self.staging.rename(final)  # then put the new one in place
        shutil.rmtree(trash, ignore_errors=True)
        self._remove_staging_root()
        return final

    def abort(self) -> None:
        """Throw away this run's pages. The live partition is untouched."""
        self._remove_staging_root()

    def _remove_staging_root(self) -> None:
        shutil.rmtree(self.bronze.root / STAGING_DIR / self.run_id, ignore_errors=True)


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8"
    )
