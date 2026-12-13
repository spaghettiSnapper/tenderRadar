# ADR-0013: Container images in GitHub Container Registry

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The pipeline image needs a registry. GitHub says GHCR storage and bandwidth are currently free (checked 10 December 2026); Azure Container Registry Basic has a fixed monthly fee.

## Decision

1. Push the image to GHCR, tagged by commit SHA, from GitHub Actions.
2. Container Apps pulls the image by SHA, so prod runs exactly what was tested.

## Consequences

- Cost is £0.
- If GHCR starts charging (GitHub promises at least a month's notice), switch to ACR Basic in Terraform.

## Alternatives considered

- **Azure Container Registry Basic**: a fixed fee for no benefit at this scale.
