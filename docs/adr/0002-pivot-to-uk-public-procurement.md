# ADR-0002: Pivot from an eBay listings tracker to UK public procurement data

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The project began as the Locost Market Tracker, built on the eBay Browse API. eBay rejected the developer application, so that source is unavailable. The engineering platform designed for it (Azure, Terraform, dbt, medallion layers, LLM extraction) is still the goal of the portfolio.

## Decision

1. Rebuild the product around UK public procurement: a contract renewal radar and supplier health check for small IT and digital suppliers.
2. Keep the engineering platform from the Locost design unchanged; change the source, the data model, the licence position and the product.

## Consequences

- Licence position improves: procurement data is published under the Open Government Licence v3.0, which allows commercial reuse with attribution.
- Hard problems move from licence to data quality: missing identifiers, duplicates across two platforms, end dates that do not always mean a re-tender.
- Public sector data is relevant to public sector and SC-cleared employers, which matches the job search.

## Alternatives considered

- **Scraping eBay**: against its terms.
- **Another marketplace**: similar restrictive API terms and the same approval risk.
