# ADR-0021: Personal data minimisation: no officer names or buyer contact names in silver or gold

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Companies House officer details and contact names in notices are personal data under data protection law, even though they are public. Companies House imposes no rules on reuse of register data, but data protection law still applies.

## Decision

1. Store officer counts and appointment and resignation dates only, never names.
2. Drop buyer contact names and emails when parsing to silver.

## Consequences

- Director churn is still measurable from counts and dates.
- Bronze holds raw responses as received; it stays private and is never published.

## Alternatives considered

- **Store full officer records**: more risk for no product benefit.
