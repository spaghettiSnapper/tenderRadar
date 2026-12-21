"""Find a Tender: page OCDS release packages for a time window into bronze.

    uv run python -m tender_radar.ingest.fts                      # yesterday (UTC)
    uv run python -m tender_radar.ingest.fts --from 2026-12-18T00:00:00Z --to 2026-12-19T00:00:00Z

Facts checked against the live API on 19 December 2026:

- `GET /api/1.0/ocdsReleasePackages?limit=&updatedFrom=&updatedTo=` returns
  releases newest first, at most 100 per page (`limit` over 100 is a 400).
- Dates must include a time (`2026-12-18T00:00:00`, `Z` optional); a bare date
  is a 400.
- The next page is a full URL in `links.next`, carrying an opaque `cursor`.
  The last page has no `links` key.
- With no `stages` filter every release type comes back, including contract
  amendments and terminations. `stages=planning,tender,award` silently
  returns nothing, and a repeated `stages` keeps only the last value, so we
  never filter here: collect wide (ADR-0004), choose in silver.
"""

from __future__ import annotations

import argparse
import json
import logging
import secrets
from dataclasses import asdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlsplit

from tender_radar import __version__
from tender_radar.bronze import LocalBronze, Partition, PartitionWriter
from tender_radar.http_client import FIND_A_TENDER, PoliteClient, SourceError

log = logging.getLogger(__name__)

SOURCE = "fts"
ENDPOINT = "releases"
RELEASES_URL = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
MAX_PAGE_SIZE = 100


class IngestError(Exception):
    """The run cannot continue safely (for example a malformed page)."""


def format_api_time(value: datetime) -> str:
    """The form the API accepts: UTC, seconds precision, trailing Z."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_run_id(now: datetime) -> str:
    return f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(3)}"


def ingest_releases(
    client: PoliteClient,
    bronze: LocalBronze,
    window_from: datetime,
    window_to: datetime,
    *,
    page_size: int = MAX_PAGE_SIZE,
    max_pages: int = 10_000,
    now: datetime | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Fetch every release updated in [window_from, window_to) into one bronze partition.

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
    partition = Partition(SOURCE, ENDPOINT, started.astimezone(UTC).date())
    writer = bronze.begin(partition, run_id)

    manifest: dict[str, Any] = {
        "run_id": run_id,
        "source": SOURCE,
        "endpoint": ENDPOINT,
        "ingest_date": partition.ingest_date.isoformat(),
        "window_from": format_api_time(window_from),
        "window_to": format_api_time(window_to),
        "started_at": started.isoformat(),
        "code_version": __version__,
        "status": "running",
    }

    try:
        releases = _fetch_pages(client, writer, window_from, window_to, page_size, max_pages)
    except (SourceError, IngestError, OSError) as exc:
        writer.abort()
        manifest |= _totals(writer, client, releases=None)
        manifest |= {"status": "failed", "error": str(exc), "finished_at": _now_iso()}
        bronze.write_run_manifest(partition, run_id, manifest)
        log.error("FTS ingest %s failed after %d pages: %s", run_id, writer.pages, exc)
        raise

    manifest |= _totals(writer, client, releases=releases)
    manifest |= {"status": "succeeded", "finished_at": _now_iso()}
    manifest["partition"] = str(writer.commit(manifest))
    bronze.write_run_manifest(partition, run_id, manifest)
    log.info(
        "FTS ingest %s: %d releases in %d pages -> %s",
        run_id,
        releases,
        writer.pages,
        manifest["partition"],
    )
    return manifest


def _fetch_pages(
    client: PoliteClient,
    writer: PartitionWriter,
    window_from: datetime,
    window_to: datetime,
    page_size: int,
    max_pages: int,
) -> int:
    url: str = RELEASES_URL
    params: dict[str, Any] | None = {
        "limit": page_size,
        "updatedFrom": format_api_time(window_from),
        "updatedTo": format_api_time(window_to),
    }
    seen_urls: set[str] = set()
    releases = 0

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
        releases += len(page_releases)

        next_url = (body.get("links") or {}).get("next")
        if not next_url or not page_releases:
            return releases
        _check_next_url(next_url, seen_urls)
        if writer.pages >= max_pages:
            raise IngestError(f"stopped after {max_pages} pages; is the window too wide?")
        seen_urls.add(next_url)
        url, params = next_url, None  # the next link already carries every parameter


def _check_next_url(next_url: str, seen: set[str]) -> None:
    """Only follow links back to the same API, and never loop."""
    expected = urlsplit(RELEASES_URL)
    actual = urlsplit(next_url)
    if (actual.scheme, actual.netloc, actual.path) != (
        expected.scheme,
        expected.netloc,
        expected.path,
    ):
        raise IngestError(f"refusing to follow next link to another endpoint: {next_url}")
    if next_url in seen:
        raise IngestError(f"next link repeated, paging would loop: {next_url}")


def _totals(writer: PartitionWriter, client: PoliteClient, releases: int | None) -> dict[str, Any]:
    return {
        "pages": writer.pages,
        "releases": releases,
        "bytes_raw": writer.bytes_raw,
        "bytes_stored": writer.bytes_stored,
        "http": asdict(client.stats),
    }


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def yesterday_window(today: date) -> tuple[datetime, datetime]:
    """Midnight to midnight UTC for the day before `today`."""
    end = datetime.combine(today, time.min, tzinfo=UTC)
    return end - timedelta(days=1), end


def main(argv: list[str] | None = None) -> None:
    from tender_radar.settings import ConfigError, load_settings

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--from", dest="window_from", type=_parse_time, help="ISO time, UTC")
    parser.add_argument("--to", dest="window_to", type=_parse_time, help="ISO time, UTC")
    parser.add_argument("--page-size", type=int, default=MAX_PAGE_SIZE)
    args = parser.parse_args(argv)

    try:
        settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"Configuration error: {exc}") from None
    logging.basicConfig(level=settings.runtime.log_level, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too chatty

    default_from, default_to = yesterday_window(datetime.now(UTC).date())
    window_from = args.window_from or default_from
    window_to = args.window_to or default_to

    bronze = LocalBronze(settings.runtime.bronze_root)
    with PoliteClient(FIND_A_TENDER) as client:
        try:
            manifest = ingest_releases(
                client, bronze, window_from, window_to, page_size=args.page_size
            )
        except (SourceError, IngestError) as exc:
            raise SystemExit(f"FTS ingest failed: {exc}") from None
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
