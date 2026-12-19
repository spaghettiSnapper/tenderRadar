# ADR-0023: Link Contracts Finder and Find a Tender notices through a procurement_key in silver

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Legacy above-threshold notices were often published on both CF and FTS, and one process can carry different OCIDs for tender and award. Counting each platform separately double-counts contracts.

## Decision

1. Silver assigns one `procurement_key` per procurement, linking by explicit FTS reference where present, otherwise by buyer, title similarity, value and award date.
2. Unlinked pairs stay separate and are counted as a data-quality metric.

## Consequences

- Contract histories can span both platforms and both legal regimes.
- Linking quality is visible, not assumed.

## Alternatives considered

- **Treat each platform separately**: double counts.
