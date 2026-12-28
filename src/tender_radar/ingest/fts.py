"""Find a Tender: page OCDS release packages for a time window into bronze.

    uv run python -m tender_radar.ingest.fts                      # incremental: from the last good run (ADR-0032)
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

from datetime import datetime
from typing import Any

from tender_radar.bronze import LocalBronze
from tender_radar.http_client import FIND_A_TENDER, PoliteClient
from tender_radar.ingest.ocds import MAX_PAGE_SIZE, OcdsEndpoint, ingest_packages, run_cli

FTS_RELEASES = OcdsEndpoint(
    source="fts",
    endpoint="releases",
    url="https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages",
    from_param="updatedFrom",
    to_param="updatedTo",
    policy=FIND_A_TENDER,
)
RELEASES_URL = FTS_RELEASES.url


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
    """Every FTS release updated in the window, into bronze. See `ingest_packages`."""
    return ingest_packages(
        FTS_RELEASES,
        client,
        bronze,
        window_from,
        window_to,
        page_size=page_size,
        max_pages=max_pages,
        now=now,
        run_id=run_id,
    )


def main(argv: list[str] | None = None) -> None:
    run_cli(FTS_RELEASES, "Ingest Find a Tender releases into bronze.", argv)


if __name__ == "__main__":
    main()
