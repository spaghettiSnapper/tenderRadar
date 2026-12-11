# Configuration and validation with Pydantic

## The idea

A pipeline needs two kinds of settings that change for different reasons:

- **What to track** (the niche): a product decision. It should be reviewed,
  versioned and identical in every environment, so it lives in a committed
  YAML file.
- **How this environment runs** (paths, log level, the Companies House key): an
  operations detail that differs between a laptop and Azure, so it comes from
  environment variables. Secrets come from Key Vault, mapped into environment
  variables by the Container Apps Job.

T-SQL analogy: the YAML file is a reference table shipped in the dacpac (like
a `dbo.Niche` seed), and environment variables are the SQLCMD variables that
differ per publish profile. You would not put a password in the seed data,
and you would not let a publish profile rewrite your reference data.

## Validation at the boundary

YAML and environment variables are just text. Pydantic turns that text into
typed Python objects and rejects anything that does not fit, *before* the
pipeline does any work.

| Pydantic | T-SQL equivalent |
| --- | --- |
| A model class (`Niche`) | A table definition |
| A typed field (`min_value_gbp: int`) | A typed column instead of `nvarchar` |
| `Field(ge=0)` | `CHECK (min_value_gbp >= 0)` |
| `StringConstraints(pattern=...)` | `CHECK (cpv LIKE '[0-9][0-9]%')` |
| `@model_validator` | A table-level `CHECK` that compares columns |
| `extra="forbid"` | Inserting into a column that does not exist fails |
| `frozen=True` | A read-only view: no updates after load |

**Fail fast.** A typo in `cpv_prefixes` that silently dropped software
contracts would only be noticed weeks later, as missing rows in a report.
Rejecting the file at start-up turns that into a one-second error with the
file and key named.

## How the niche filter works

A CPV code is an 8-digit product code, optionally with a check digit
(`72000000-5`). Prefixes work like `LIKE` patterns:

```sql
WHERE (cpv LIKE '72%' OR cpv LIKE '48%' OR cpv LIKE '642%' ...)
  AND NOT (cpv LIKE '32234%')   -- CCTV
```

`Niche.matches_cpv()` is exactly that in Python. Because an exclusion that no
prefix includes can never apply, the model rejects it as a likely typo.

## Secrets

`SecretStr` wraps a value so that `print`, logging and `model_dump_json()` show
`**********`. You call `.get_secret_value()` only at the moment you build the
HTTP header. Analogy: a column with Dynamic Data Masking; the value is there,
but casual reads do not reveal it.

## Try it

```bash
uv run python -m tender_radar.settings          # print effective config
TENDER_RADAR_LOG_LEVEL=LOUD uv run python -m tender_radar.settings   # see a validation error
uv run pytest tests/test_settings.py -v
```

Then break `config/tender_radar.yaml` on purpose (rename `cpv_prefixes`, add
`cpv_exclude: ["45"]`) and read the error messages.
