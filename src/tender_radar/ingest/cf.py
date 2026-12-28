"""Contracts Finder: page OCDS search results for a time window into bronze.

    uv run python -m tender_radar.ingest.cf                       # incremental: from the last good run (ADR-0032)
    uv run python -m tender_radar.ingest.cf --from 2026-12-18T00:00:00Z --to 2026-12-19T00:00:00Z

Facts checked against the live API on 21 December 2026:

- `GET /Published/Notices/OCDS/Search?limit=&publishedFrom=&publishedTo=`
  returns releases newest first, at most 100 per page (`limit=101` is a 400
  with code 3200). A bare date is accepted as well as a full time.
- Paging is the same as Find a Tender: a full URL in `links.next` with a
  `cursor`, and no `links` key on the last page.
- **There is no updated-time filter.** `updatedFrom`/`updatedTo` are silently
  ignored and you get the latest notices instead. Amendments are published as
  new releases (tags such as `tenderAmendment`, `awardUpdate`), so a published
  window still catches them.
- Unlike Find a Tender, `stages=a,b,c` works here, but we still never filter
  (ADR-0004).
- Over its rate limit Contracts Finder answers 403 and asks for a 5-minute
  wait; the `CONTRACTS_FINDER` policy handles that (ADR-0029).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from tender_radar.bronze import LocalBronze
from tender_radar.http_client import CONTRACTS_FINDER, PoliteClient
from tender_radar.ingest.ocds import MAX_PAGE_SIZE, OcdsEndpoint, ingest_packages, run_cli

CF_RELEASES = OcdsEndpoint(
    source="cf",
    endpoint="releases",
    url="https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search",
    from_param="publishedFrom",
    to_param="publishedTo",
    policy=CONTRACTS_FINDER,
)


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
    """Every CF release published in the window, into bronze. See `ingest_packages`."""
    return ingest_packages(
        CF_RELEASES,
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
    run_cli(CF_RELEASES, "Ingest Contracts Finder releases into bronze.", argv)


if __name__ == "__main__":
    main()
