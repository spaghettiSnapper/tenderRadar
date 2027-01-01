# ADR-0028: Load configuration as two strict Pydantic models, validated at start-up

- Status: Proposed
- Date: 2026-12-11
- Deciders: David

## Context

ADR-0014 (Accepted, in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr))
splits configuration three ways: YAML for *what to track* (the niche), environment
variables for per-environment values, Key Vault for secrets. ADR-0024 fixes the
first niche as UK-wide IT and digital.

This ADR decides *how* the code loads that configuration. The risks it has to
handle are a typo that silently changes what is tracked (for example
`cpv_prefix:` instead of `cpv_prefixes:`), a secret committed to the YAML file,
and a run that starts, spends API calls, then fails hours later on a bad value.

## Decision

1. **Two models, one per source.** `TrackingConfig` (plain Pydantic) holds the
   YAML; `RuntimeSettings` (pydantic-settings `BaseSettings`) holds the
   `TENDER_RADAR_*` environment variables and an optional local `.env` file.
   `load_settings()` returns both inside one `Settings` object.
2. **Unknown keys are errors** in both (`extra="forbid"`). A misspelt YAML key,
   or a secret pasted into the YAML file, fails validation. Real environment
   variables that do not match a field are ignored (the OS environment is full
   of unrelated variables), so the niche cannot be overridden from the
   environment.
3. **Validate once, at start-up**, and fail with the file path in the message.
   Models are frozen, so nothing changes configuration mid-run.
4. **Secrets are `SecretStr`**, masked in `repr`, logs and JSON dumps. In Azure,
   the Container Apps Job maps the Key Vault secret to an environment variable,
   so the code has one way to read it everywhere. A secret under an unknown key
   never reaches a `SecretStr` field, so validation errors also leave out the
   rejected value (`hide_input_in_errors=True`). The cost is that they no longer
   show harmless bad values either, only the key and the rule it broke.
   YAML syntax errors likewise give the line and column but not the line itself,
   which PyYAML's own message would quote.
5. **Domain checks beyond types**: CPV prefixes are 2 to 8 digits with no
   duplicates, every exclusion must sit under an included prefix (otherwise it
   can never apply and is probably a typo), and saved-view regions must be ITL1
   codes (`UKC` to `UKN`).
6. The YAML path defaults to `config/tender_radar.yaml` and can be changed with
   `TENDER_RADAR_CONFIG_FILE`, which is how the planned facilities-management
   configuration will run without code changes.

## Consequences

- A bad config stops the job before any request is made; the error says which
  file and which key.
- `uv run python -m tender_radar.settings` prints the effective configuration
  with secrets masked, which is also a cheap smoke test for the container.
- Adding a field means adding it to a model first; there is no free-form
  `dict` of settings to grow unnoticed.
- Precedence is simple because each value has exactly one source: env vars
  beat `.env`, which beats code defaults. YAML values never compete with env.

## Alternatives considered

- **One `BaseSettings` with pydantic-settings' YAML source.** Fewer lines, but
  every YAML value could then also be overridden by an environment variable,
  which undoes ADR-0014's "niche changes are reviewed PRs". Rejected.
- **Plain `dict` from `yaml.safe_load`**: no validation; typos surface as
  `KeyError` deep in a run. Rejected.
- **Azure App Configuration**: a managed service with a cost and another
  dependency for a handful of values. Rejected in ADR-0014.
