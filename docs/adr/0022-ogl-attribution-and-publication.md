# ADR-0022: OGL attribution; results may be shown publicly; raw data stays private

- Status: Proposed
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Find a Tender and Contracts Finder state in every OCDS package that the data is under the Open Government Licence v3.0, which allows copying, adapting and commercial reuse with attribution. Companies House asks to be credited as the source. The original wording also kept the repository private; ADR-0027 has since made it public.

## Decision

1. Attribute OGL v3.0 sources and Companies House in the README and on the website's about page.
2. Results may be shown publicly through the website (ADR-0025, ADR-0026).
3. Raw data (bronze) and silver stay private in Azure and are never committed to the repository.

## Consequences

- Keeping history is allowed, so no purge step is needed.
- The public repository holds code and docs only.

## Alternatives considered

- **Publish nothing**: no longer needed under OGL.
- **Public repository with data**: unnecessary exposure of raw data, including personal data in bronze.
