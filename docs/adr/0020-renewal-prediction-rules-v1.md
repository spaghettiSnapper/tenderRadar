# ADR-0020: Renewal prediction v1 is rules-based, with confidence tiers, stored per run and backtested

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The biggest product risk is that an end date is a weak predictor of a re-tender: contracts are extended, rolled into frameworks or directly awarded. There is too little labelled history for a trustworthy model at the start.

## Decision

1. Predict a re-tender window from the contract period, adjusted for change and termination notices and the buyer's typical lead time.
2. Give each prediction a confidence tier (high, medium, low) and a reason.
3. Store every run's predictions so they can be backtested against re-tenders that are later published.

## Consequences

- The radar shows a measured hit rate rather than false precision.
- Rules are versioned (`rule_version`) so a change can be compared with the last.

## Alternatives considered

- **A machine-learning model in v1**: too little labelled history, and harder to explain.
