# ADR-0004: Collect wide, refine narrow

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Ingesting and parsing every UK notice costs almost nothing. LLM extraction, Companies House API calls, fuzzy matching and manual review cost money, rate-limited calls or time.

## Decision

1. Ingest and parse all UK notices and all live companies with plain code.
2. Run LLM extraction, Companies House API calls and fuzzy supplier matching only for the niche defined in YAML (ADR-0014, ADR-0024).
3. Changing the niche is a PR; a rebuild of silver and gold applies it to history without re-ingesting.

## Consequences

- National benchmarks stay possible (gold keeps `fact_notice` for the whole UK).
- Reconfiguring for a second market, such as facilities management, needs no code change.

## Alternatives considered

- **Ingest only the niche**: loses benchmarks and forces a re-ingest whenever the niche changes.
- **Enrich everything**: LLM cost and Companies House rate limits make it impractical.
