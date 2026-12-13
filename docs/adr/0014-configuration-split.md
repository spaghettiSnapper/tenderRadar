# ADR-0014: Configuration split: YAML for what to track, env vars per environment, Key Vault for secrets

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Some settings are product decisions (the niche, the prompt version) and must be reviewed. Others differ between a laptop and Azure. A few are secrets.

## Decision

1. YAML, committed: what to track (niche, saved views, later the prompt version).
2. Environment variables: per-environment values such as paths and log level.
3. Key Vault: secrets, surfaced to the job as environment variables.
4. How the code loads and validates this is ADR-0028.

## Consequences

- Changing what is tracked is always a reviewed PR.
- The same image runs in every environment.

## Alternatives considered

- **Everything in YAML**: secrets in the repo.
- **Azure App Configuration**: a paid service for a handful of values.
- **A settings table in SQL**: unreviewed changes, and the database must be awake to start.
