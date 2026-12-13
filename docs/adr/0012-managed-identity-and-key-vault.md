# ADR-0012: Managed identity for Azure-to-Azure access; Key Vault holds only the Companies House key

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

The job reaches storage, SQL, Azure OpenAI and Key Vault. Connection strings and keys in app settings are the most common way cloud credentials leak.

## Decision

1. One user-assigned managed identity for the job, with role assignments on storage, SQL (Entra-only auth), Azure OpenAI and Key Vault.
2. Key Vault holds the only secret: the Companies House API key, mapped into the job as an environment variable (ADR-0028).

## Consequences

- No passwords or connection strings anywhere in config.
- Local development uses `az login` credentials through the same code path.

## Alternatives considered

- **Connection strings in app settings**: secrets in plain configuration, which need rotating.
