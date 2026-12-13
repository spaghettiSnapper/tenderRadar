# ADR-0011: CI/CD: GitHub Actions with OIDC federation to Azure

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The project needs automated checks and deploys with no long-lived cloud credentials.

## Decision

1. Use GitHub Actions for CI and CD.
2. Authenticate to Azure with OIDC workload identity federation, not a stored client secret.
3. Details (environments, identities, rulesets, supply chain) are in ADR-0027.

## Consequences

- Nothing in GitHub can be stolen and replayed against Azure.
- Federated credential subjects must match GitHub's immutable subject format for new repositories (ADR-0027).

## Alternatives considered

- **Azure DevOps**: a second platform for no gain.
- **Stored service-principal secret**: a long-lived credential that needs rotating and can leak.
