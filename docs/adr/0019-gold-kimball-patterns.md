# ADR-0019: Gold: one Kimball fact pattern per question, with dim_supplier as SCD2

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Gold must answer what is ending when, how contracts change, what was predicted on each run, and how supplier health evolves. Each is a different shape of question.

## Decision

1. `fact_contract`: accumulating snapshot per contract, with role-played milestone dates.
2. `fact_contract_change` and `fact_notice`: transaction facts.
3. `fact_renewal_prediction` and `fact_supplier_health_monthly`: periodic snapshots.
4. `dim_supplier` is type 2, built with a dbt snapshot; facts join to the version live at the event date.

## Consequences

- Naming the pattern and grain of each fact is a strong interview answer.
- SCD2 history starts on the day a company is first observed; Companies House gives only current state.

## Alternatives considered

- **SCD2 on the contract dimension**: puts events with measures (days extended, value added) in a dimension.
- **One wide denormalised table**: cannot answer the change and snapshot questions.
