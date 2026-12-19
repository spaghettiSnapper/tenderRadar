# ADR-0003: Sources: Find a Tender and Contracts Finder OCDS APIs, and Companies House

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The product needs notices (tenders, awards, contract changes) and company health. Facts checked 10 December 2026 in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr): Find a Tender (FTS) serves OCDS release packages with `limit` up to 100 and a cursor, and returns 429 or 503 with `Retry-After` when overloaded. Contracts Finder (CF) serves OCDS search with `limit` up to 100 and a cursor, and returns 403 when over its limit, with the docs advising a 5-minute wait. Neither publishes a numeric rate limit or needed a key for reads. Companies House allows 600 API requests per 5 minutes with a free key, and publishes a free monthly bulk company file (about 469 MB zipped).

## Decision

1. Read FTS `ocdsReleasePackages` and CF `Published/Notices/OCDS/Search` by date window, daily.
2. Load the Companies House monthly bulk file for all live companies; call the REST API only for niche suppliers.
3. Use only documented APIs and bulk files. No scraping of web pages.
4. Polite by design: one request at a time per source, 1-second gap, `Retry-After` honoured, a specific 5-minute back-off on a CF 403, and a token bucket of 500 calls per 5 minutes for Companies House.

## Consequences

- All three sources are free and official, with clear reuse terms.
- Limits are unpublished for FTS and CF, so pacing is conservative and every run's call count is logged.
- If FTS adds authentication for reads, the key goes in Key Vault behind the same HTTP adapter.

## Alternatives considered

- **Paid tender-intelligence data**: cost, and the licence would not allow showing results.
- **Scraping notice pages**: fragile and unnecessary when OCDS APIs exist.
- **EU TED**: no longer covers UK procurement after Brexit.
