"""Shared OCDS paging into bronze, used by every procurement source.

Find a Tender and Contracts Finder serve the same shape of data: an OCDS
release package with up to 100 `releases` per page and the next page as a
full URL in `links.next`. Only the URL, the window parameter names and the
politeness policy differ, so each source is an `OcdsEndpoint` and this module
does the rest (ADR-0006, ADR-0030).
"""

from __future__ import annotations

import argparse
import json
import logging
import secrets
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlsplit

from tender_radar import __version__
from tender_radar.bronze import LocalBronze, Partition, PartitionWriter
from tender_radar.http_client import PoliteClient, SourceError, SourcePolicy
from tender_radar.ingest.watermark import DEFAULT_OVERLAP, CatchUpTooLarge, incremental_window

log = logging.getLogger(__name__)

MAX_PAGE_SIZE = 100


@dataclass(frozen=True)
class OcdsEndpoint:
    """One source's OCDS release-package endpoint."""

    source: str  # bronze partition name, e.g. "fts"
    endpoint: str  # e.g. "releases"
    url: str
    from_param: str  # window start parameter, e.g. "updatedFrom"
    to_param: str
    policy: SourcePolicy


class IngestError(Exception):
    """The run cannot continue safely (for example a malformed page)."""


def format_api_time(value: datetime) -> str:
    """The form both APIs accept: UTC, seconds precision, trailing Z."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_run_id(now: datetime) -> str:
    return f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"


def yesterday_window(today: date) -> tuple[datetime, datetime]:
    """Midnight to midnight UTC for the day before `today`."""
    end = datetime.combine(today, time.min, tzinfo=UTC)
    return end - timedelta(days=1), end


def ingest_packages(
    spec: OcdsEndpoint,
    client: PoliteClient,
    bronze: LocalBronze,
    window_from: datetime,
    window_to: datetime,
    *,
    page_size: int = MAX_PAGE_SIZE,
    max_pages: int = 10_000,
    now: datetime | None = None,
    run_id: str | None = None,
    extra_manifest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Fetch every release in [window_from, window_to) into one bronze partition.

    Returns the run manifest. On any failure the live partition is left as it
    was, a failed manifest is recorded, and the error is raised.
    """
    if window_from.tzinfo is None or window_to.tzinfo is None:
        raise ValueError("window_from and window_to must be timezone-aware")
    if window_from >= window_to:
        raise ValueError(f"empty window: {window_from} is not before {window_to}")
    if not 1 <= page_size <= MAX_PAGE_SIZE:
        raise ValueError(f"page_size must be 1 to {MAX_PAGE_SIZE}")

    started = now or datetime.now(UTC)
    run_id = run_id or new_run_id(started)
    partition = Partition(spec.source, spec.endpoint, started.astimezone(UTC).date())
    writer = bronze.begin(partition, run_id)
    counts = _Counts()

    manifest: dict[str, Any] = {
        "run_id": run_id,
        "source": spec.source,
        "endpoint": spec.endpoint,
        "ingest_date": partition.ingest_date.isoformat(),
        "window_from": format_api_time(window_from),
        "window_to": format_api_time(window_to),
        "window_params": [spec.from_param, spec.to_param],
        "started_at": started.isoformat(),
        "code_version": __version__,
        "status": "running",
        **(extra_manifest or {}),
    }

    try:
        _fetch_pages(spec, client, writer, counts, window_from, window_to, page_size, max_pages)
    except (SourceError, IngestError, OSError) as exc:
        writer.abort()
        manifest |= _totals(writer, client, counts, succeeded=False)
        manifest |= {"status": "failed", "error": str(exc), "finished_at": _now_iso()}
        bronze.write_run_manifest(partition, run_id, manifest)
        log.error("%s ingest %s failed after %d pages: %s", spec.source, run_id, writer.pages, exc)
        raise

    manifest |= _totals(writer, client, counts, succeeded=True)
    manifest |= {"status": "succeeded", "finished_at": _now_iso()}
    manifest["partition"] = str(writer.commit(manifest))
    bronze.write_run_manifest(partition, run_id, manifest)
    if counts.outside_window:
        log.warning(
            "%s ingest %s: %d of %d releases are dated outside the window; "
            "check the API still honours %s/%s",
            spec.source,
            run_id,
            counts.outside_window,
            counts.releases,
            spec.from_param,
            spec.to_param,
        )
    log.info(
        "%s ingest %s: %d releases in %d pages -> %s",
        spec.source,
        run_id,
        counts.releases,
        writer.pages,
        manifest["partition"],
    )
    return manifest


def ingest_incremental(
    spec: OcdsEndpoint,
    client: PoliteClient,
    bronze: LocalBronze,
    *,
    now: datetime | None = None,
    page_size: int = MAX_PAGE_SIZE,
    overlap: timedelta = DEFAULT_OVERLAP,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Ingest from the last good run's high-water mark minus the overlap, up to now."""
    now = now or datetime.now(UTC)
    planned = incremental_window(bronze, spec.source, spec.endpoint, now, overlap=overlap)
    log.info(
        "%s: %s window %s to %s (high-water mark %s)",
        spec.source,
        planned.mode,
        format_api_time(planned.window_from),
        format_api_time(planned.window_to),
        format_api_time(planned.high_water_mark) if planned.high_water_mark else "none",
    )
    return ingest_packages(
        spec,
        client,
        bronze,
        planned.window_from,
        planned.window_to,
        page_size=page_size,
        now=now,
        run_id=run_id,
        extra_manifest={
            "window_mode": planned.mode,
            "high_water_mark_before": (
                format_api_time(planned.high_water_mark) if planned.high_water_mark else None
            ),
            "overlap_hours": overlap.total_seconds() / 3600,
        },
    )


@dataclass
class _Counts:
    releases: int = 0
    outside_window: int = 0


def _fetch_pages(
    spec: OcdsEndpoint,
    client: PoliteClient,
    writer: PartitionWriter,
    counts: _Counts,
    window_from: datetime,
    window_to: datetime,
    page_size: int,
    max_pages: int,
) -> None:
    url: str = spec.url
    params: dict[str, Any] | None = {
        "limit": page_size,
        spec.from_param: format_api_time(window_from),
        spec.to_param: format_api_time(window_to),
    }
    seen_urls: set[str] = set()

    while True:
        response = client.get(url, params)
        try:
            body = json.loads(response.content)
        except ValueError as exc:
            raise IngestError(f"page {writer.pages + 1} is not JSON") from exc
        page_releases = body.get("releases") if isinstance(body, dict) else None
        if not isinstance(page_releases, list):
            raise IngestError(f"page {writer.pages + 1} has no 'releases' list")

        writer.write_page(response.content)  # the exact bytes received
        counts.releases += len(page_releases)
        counts.outside_window += sum(
            not _in_window(r, window_from, window_to) for r in page_releases
        )

        next_url = (body.get("links") or {}).get("next")
        if not next_url or not page_releases:
            return
        _check_next_url(spec, next_url, seen_urls)
        if writer.pages >= max_pages:
            raise IngestError(f"stopped after {max_pages} pages; is the window too wide?")
        seen_urls.add(next_url)
        url, params = next_url, None  # the next link already carries every parameter


def _in_window(release: Any, window_from: datetime, window_to: datetime) -> bool:
    """True if the release's date falls in the window (or cannot be read).

    APIs silently ignore parameters they do not know, so a renamed window
    parameter would return the latest notices instead of our window. Counting
    releases dated outside the window makes that visible in the manifest.
    """
    try:
        dated = datetime.fromisoformat(str(release["date"]))
    except (KeyError, TypeError, ValueError):
        return True
    if dated.tzinfo is None:
        dated = dated.replace(tzinfo=UTC)
    return window_from <= dated <= window_to


def _check_next_url(spec: OcdsEndpoint, next_url: str, seen: set[str]) -> None:
    """Only follow links back to the same API endpoint, and never loop."""
    expected = urlsplit(spec.url)
    actual = urlsplit(next_url)
    if (actual.scheme, actual.netloc.lower(), actual.path) != (
        expected.scheme,
        expected.netloc.lower(),
        expected.path,
    ):
        raise IngestError(f"refusing to follow next link to another endpoint: {next_url}")
    if next_url in seen:
        raise IngestError(f"next link repeated, paging would loop: {next_url}")


def _totals(
    writer: PartitionWriter, client: PoliteClient, counts: _Counts, *, succeeded: bool
) -> dict[str, Any]:
    return {
        "pages": writer.pages,
        "releases": counts.releases if succeeded else None,
        "releases_outside_window": counts.outside_window,
        "bytes_raw": writer.bytes_raw,
        "bytes_stored": writer.bytes_stored,
        "http": asdict(client.stats),
    }


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def run_cli(spec: OcdsEndpoint, description: str, argv: list[str] | None = None) -> None:
    """Command line for one source.

    With no window it runs incrementally from the last good run (ADR-0032);
    `--from` and `--to` together run an explicit window instead.
    """
    from tender_radar.settings import ConfigError, load_settings

    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--from", dest="window_from", type=_parse_time, help="ISO time, UTC")
    parser.add_argument("--to", dest="window_to", type=_parse_time, help="ISO time, UTC")
    parser.add_argument("--page-size", type=int, default=MAX_PAGE_SIZE)
    args = parser.parse_args(argv)
    if (args.window_from is None) != (args.window_to is None):
        parser.error("give both --from and --to, or neither for an incremental run")

    try:
        settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"Configuration error: {exc}") from None
    logging.basicConfig(level=settings.runtime.log_level, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too chatty

    bronze = LocalBronze(settings.runtime.bronze_root)
    with PoliteClient(spec.policy) as client:
        try:
            if args.window_from is None:
                manifest = ingest_incremental(spec, client, bronze, page_size=args.page_size)
            else:
                manifest = ingest_packages(
                    spec,
                    client,
                    bronze,
                    args.window_from,
                    args.window_to,
                    page_size=args.page_size,
                    extra_manifest={"window_mode": "explicit"},
                )
        except (SourceError, IngestError, CatchUpTooLarge) as exc:
            raise SystemExit(f"{spec.source} ingest failed: {exc}") from None
    print(json.dumps(manifest, indent=2))
