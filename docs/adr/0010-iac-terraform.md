# ADR-0010: Infrastructure as code: Terraform with a bootstrap layer

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

All Azure resources must be reproducible and reviewable, and changes must be planned before they are applied.

## Decision

1. Define all Azure resources in Terraform under `infra/`.
2. A bootstrap layer holds remote state storage and the subscription budget (£15, alerts at 50%, 80% and 100%).
3. CI runs `terraform fmt` and `validate` on every PR, and a plan before any apply (ADR-0027).

## Consequences

- Terraform is the most widely asked-for IaC tool in job adverts.
- The state storage account is created once by hand, the classic chicken-and-egg of remote state.

## Alternatives considered

- **Pulumi**: less common in the target job market.
- **Bicep**: Azure-only, so less transferable.
