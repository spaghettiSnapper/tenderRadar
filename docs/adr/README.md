# Architecture decision records

One file per significant decision, using [template.md](template.md). ADRs are
never deleted: a changed decision gets a new ADR, and the old one is marked
superseded (ADR-0001). **Accepted** means David has made the decision;
**Proposed** means it waits for his review.

ADRs 0001 to 0026 were transcribed from the decision log in the
[system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr) of
10 December 2026. Later ADRs were written with the PR that made the decision.

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-record-decisions-as-adrs.md) | Record architecture decisions as ADRs in docs/adr/ | Accepted |
| [0002](0002-pivot-to-uk-public-procurement.md) | Pivot from an eBay listings tracker to UK public procurement data | Accepted |
| [0003](0003-sources-ocds-apis-and-companies-house.md) | Sources: Find a Tender and Contracts Finder OCDS APIs, and Companies House | Proposed |
| [0004](0004-collect-wide-refine-narrow.md) | Collect wide, refine narrow | Accepted |
| [0005](0005-compute-container-apps-jobs.md) | Compute: Azure Container Apps Jobs, cron-triggered | Accepted |
| [0006](0006-bronze-raw-json-adls.md) | Bronze: raw gzipped JSON in ADLS Gen2, partitioned by source, endpoint and ingest date | Accepted |
| [0007](0007-silver-gold-azure-sql-free.md) | Silver and gold: Azure SQL Database free offer | Accepted |
| [0008](0008-gold-dbt-core-sqlserver.md) | Gold transformations in dbt Core with the dbt-sqlserver adapter | Accepted |
| [0009](0009-llm-extraction-azure-openai.md) | LLM extraction: Azure OpenAI with structured outputs, Pydantic validation and content-hash gating | Accepted |
| [0010](0010-iac-terraform.md) | Infrastructure as code: Terraform with a bootstrap layer | Accepted |
| [0011](0011-cicd-github-actions-oidc.md) | CI/CD: GitHub Actions with OIDC federation to Azure | Accepted |
| [0012](0012-managed-identity-and-key-vault.md) | Managed identity for Azure-to-Azure access; Key Vault holds only the Companies House key | Accepted |
| [0013](0013-container-images-ghcr.md) | Container images in GitHub Container Registry | Accepted |
| [0014](0014-configuration-split.md) | Configuration split: YAML for what to track, env vars per environment, Key Vault for secrets | Accepted |
| [0015](0015-repo-and-pr-workflow.md) | Small reviewed PRs with CLAUDE.md, docs/interview/ and docs/course/ | Accepted (repository visibility superseded by ADR-0027) |
| [0016](0016-keep-every-ocds-release.md) | Keep every OCDS release in bronze and silver, not only compiled records | Proposed |
| [0017](0017-backfill-through-apis.md) | Backfill through the same APIs in one-week windows with checkpoints | Proposed |
| [0018](0018-supplier-entity-resolution-cascade.md) | Supplier entity resolution as a cascade, favouring precision over recall | Proposed |
| [0019](0019-gold-kimball-patterns.md) | Gold: one Kimball fact pattern per question, with dim_supplier as SCD2 | Proposed |
| [0020](0020-renewal-prediction-rules-v1.md) | Renewal prediction v1 is rules-based, with confidence tiers, stored per run and backtested | Proposed |
| [0021](0021-personal-data-minimisation.md) | Personal data minimisation: no officer names or buyer contact names in silver or gold | Proposed |
| [0022](0022-ogl-attribution-and-publication.md) | OGL attribution; results may be shown publicly; raw data stays private | Proposed |
| [0023](0023-procurement-key-cf-fts-linking.md) | Link Contracts Finder and Find a Tender notices through a procurement_key in silver | Proposed |
| [0024](0024-first-niche-uk-it-and-digital.md) | First niche: UK-wide IT and digital | Accepted |
| [0025](0025-web-front-end-evidence-swa.md) | Web front end: Evidence static site on Azure Static Web Apps | Accepted |
| [0026](0026-site-access-gate.md) | Gate the whole site with Static Web Apps sign-in, on by default and switchable | Accepted |
| [0027](0027-ci-cd-github-actions-oidc.md) | CI/CD with GitHub Actions, one gated prod environment and OIDC to Azure | Proposed |
| [0028](0028-configuration-loading.md) | Load configuration as two strict Pydantic models, validated at start-up | Proposed |
| [0029](0029-polite-http-client.md) | One polite HTTP client built on httpx, with per-source policies | Proposed |
| [0030](0030-bronze-partition-swap.md) | Bronze pages are raw bytes, written to staging and swapped in per partition | Proposed; partly superseded by 0033 |
| [0031](0031-cf-published-window-and-window-check.md) | Read Contracts Finder by published window, and count releases dated outside the window | Proposed |
| [0032](0032-watermark-from-run-manifests.md) | Incremental windows from a high-water mark in the run manifests, with a 1-day overlap | Proposed |
| [0033](0033-append-only-bronze-run-folders.md) | Bronze is append-only, with one folder per run; reruns never replace data | Proposed |
| [0034](0034-companies-house-bulk-file-to-bronze.md) | Store the monthly Companies House bulk file in bronze unchanged, verified before commit | Proposed |
