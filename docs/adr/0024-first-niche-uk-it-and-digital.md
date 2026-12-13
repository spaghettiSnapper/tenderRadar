# ADR-0024: First niche: UK-wide IT and digital

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The niche analysis showed South West buyers at about 6% of awards and defence under 1%, and that IT is not regional: only 18% of IT awards go to a supplier in the delivery region. Two generic CPV codes, 72000000 and 48000000, cover 39% of IT awards.

## Decision

1. The first niche is UK-wide IT and digital: CPV prefixes 72, 48, 642, 3020, 3021, 3023, 3223, 3225, 3240 to 3242 and 3250, with CCTV (32234) excluded. Configured in `config/tender_radar.yaml`.
2. South West is a saved view (a report filter), not a pipeline boundary.
3. Defence is dropped from the design.
4. Building maintenance and facilities management is the planned second configuration, to prove the niche is config only.

## Consequences

- Sub-niches such as data and analytics come from the LLM's `service_category`, not from CPV.
- Enrichment volume is larger than a regional niche; the call caps and content-hash gate (ADR-0009) keep cost bounded.

## Alternatives considered

- **South West plus defence**: about 6% and under 1% of awards, too thin.
- **Facilities management first**: a better commercial bet but lower volume, and further from David's domain.
- **Health and social care**: the weakest data.
