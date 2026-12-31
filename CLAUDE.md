# CLAUDE.md

Guidance for Claude Code (and any other contributor) working in this repo.

## What this is

Tender Radar: a daily batch pipeline that turns UK public procurement notices
(Find a Tender, Contracts Finder) and Companies House records into a renewal
radar, buyer profiles and a supplier health check for small IT and digital
suppliers. It is also a data engineering portfolio and learning project, so
the reasoning matters as much as the code.

## Commands

```bash
uv sync                                   # install
uv run pytest                             # tests
uv run ruff check . && uv run ruff format --check .
uv run python -m tender_radar.settings    # print validated config
uv run python -m tender_radar.ingest.fts  # incremental ingest to local bronze (also .cf)
uv run python -m tender_radar.ingest.companies_house  # monthly bulk file, skipped if stored
```

CI runs the same checks. The required checks are the job names `python`,
`terraform` and `workflow-lint` in `.github/workflows/ci.yml`; renaming a job
means changing the `protect-main` ruleset too.

## Layout

- `src/tender_radar/`: the package. `settings.py` loads all configuration;
  `http_client.py` is the only way to call a source; `bronze.py` writes raw
  pages; `ingest/ocds.py` is the shared paging loop and `ingest/` has one
  small module per source.
- `config/tender_radar.yaml`: what to track (the niche). Reviewed via PR.
- `tests/`: pytest. Network calls are never made in tests; use recorded responses.
- `docs/adr/NNNN-title.md`: decisions. Index in `docs/adr/README.md`.
- `docs/course/NN-topic.md`: concepts, explained for a T-SQL developer.
- `docs/interview/topic.md`: short interview answers backed by the ADRs.
- `infra/` (later): Terraform. `.github/workflows/`: CI/CD.

## How to work here

- **Small PRs**, each reviewable in about 10 minutes, following the build plan
  in the system design. Each PR description has a "What to look at" section.
- **An ADR for every significant decision**, using `docs/adr/template.md`. Take
  the next free number. Never delete or rewrite an accepted ADR; supersede it
  with a new one. New ADRs start as Proposed until David accepts them.
- **Docs travel with code.** A PR that introduces a concept adds or updates a
  course note; a PR with an interview-worthy point adds 2 to 5 Q&As.
- **Explain concept first, then code**, with T-SQL analogies where they help.
- **Verify current facts** (API limits, prices, service features) from primary
  sources and date them; do not rely on memory.
- **Be direct about trade-offs and risks**, including licence and data quality.

## Rules the code must keep

- **Collect wide, refine narrow** (ADR-0004): ingest and parse all UK data;
  spend LLM calls, Companies House API calls and fuzzy matching only on the
  configured niche.
- **Configuration split** (ADR-0014, ADR-0028): what to track in YAML,
  per-environment values in `TENDER_RADAR_*` env vars, secrets in Key Vault.
  Never commit a secret or a `.env` file.
- **Be polite to the sources** (ADR-0003): one request at a time per source,
  honour `Retry-After`, back off 5 minutes on a Contracts Finder 403, stay
  under 500 Companies House calls per 5 minutes. No scraping of web pages.
- **Bronze is append-only raw data**; silver rebuilds from bronze and gold from
  silver. Every step is idempotent.
- **No personal data beyond need** (ADR-0021): no officer names or buyer contact
  names in silver or gold.
- **Attribution** (ADR-0022): OGL v3.0 for Find a Tender and Contracts Finder;
  credit Companies House as the source.
- **Low cost, industry standard**: prefer free tiers, never at the expense of
  using the standard tool for the job.
