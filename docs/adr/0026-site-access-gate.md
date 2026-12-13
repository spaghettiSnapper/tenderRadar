# ADR-0026: Gate the whole site with Static Web Apps sign-in, on by default and switchable

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

David wants control over who sees the site before it is reviewed, with the option to make it public later. Static Web Apps Free supports pre-configured GitHub and Microsoft sign-in, route rules by role, and roles assigned by invitation for up to 25 users. Custom Entra tenant auth and function-assigned roles need Standard.

## Decision

1. One catch-all route, `/*`, allows only a custom `member` role, so pages and `/data/*` Parquet files are gated together.
2. People are invited with the `member` role. The built-in `authenticated` role is not used, because it admits anyone with a GitHub or Microsoft account.
3. A repository variable, `SITE_ACCESS` (`gated` by default, or `public`), chooses which route config the deploy copies in.
4. A post-deploy smoke test fetches a page and a Parquet file anonymously and fails on a 200 while gated.

## Consequences

- Removing or restoring the gate is a variable change and a redeploy.
- Every signed-in user sees the same data; per-user data would need an API.

## Alternatives considered

- **Public from day one**: no control before review.
- **Gate in app code**: a static site cannot enforce it.
- **Custom Entra tenant auth**: needs Standard.
- **Per-user data**: needs an API.
