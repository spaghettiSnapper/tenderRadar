# Configuration and validation: catch the mistake before the run starts

Tender Radar has to be told two things: what to look for, and where it is
running. This note explains where those settings live, and how a mistake in
them stops the program in the first second rather than spoiling its results.

Contents:
[1 The problem](#1-the-problem) ·
[2 Two kinds of setting](#2-two-kinds-of-setting) ·
[3 What the files look like](#3-what-the-files-look-like) ·
[4 Pydantic: a table definition for settings](#4-pydantic-a-table-definition-for-settings) ·
[5 The code](#5-the-code) ·
[6 Mistakes, and what catches them](#6-mistakes-and-what-catches-them) ·
[7 Which value wins?](#7-which-value-wins) ·
[8 Secrets](#8-secrets) ·
[9 Try it](#9-try-it) ·
[10 Check yourself](#10-check-yourself)

## 1. The problem

The quickest way to configure a program is to type the values into the code:

```python
CPV_PREFIXES = ["72", "48"]
BRONZE = "C:/Users/david/bronze"
API_KEY = "abc123"
```

Each line causes a different problem:

- The **prefixes** decide which contracts we care about. Hidden in code, that
  decision is hard to find and to review.
- The **path** exists on one laptop. The same program can't run in Azure
  without being edited.
- The **key** is a secret, and is now in the Git history of a public
  repository. Deleting the line later doesn't remove it from there.

Moving them into a settings file helps, but brings a new problem. A settings
file is only text, and nothing checks it. Suppose someone types `cpv_prefix`
where the program expects `cpv_prefixes`. Code that reads settings loosely
finds nothing under the right name, and carries on:

```python
prefixes = config.get("cpv_prefixes", [])  # typo in the file: we get []
```

An empty list matches no contracts. The run succeeds and the report is empty.
It could be weeks before anyone asks why.

So there are two jobs: put each setting in the right place, and check all of
them before doing any work.

## 2. Two kinds of setting

Ask one question about each setting: **should it be the same everywhere?**

**If yes, it says what to track.** The list of CPV codes is an example. It's a
decision about the product, so a laptop and Azure must agree on it, and
changing it should be reviewed. These settings live in a YAML file in Git, and
changing one takes a pull request.

**If no, it says how this environment runs.** The folder where bronze is stored
is an example. It has to be different on a laptop and in Azure. These settings
are environment variables, set separately in each place.

**Secrets are a special case of the second kind.** They are environment
variables too, but in Azure their values are kept in Key Vault. Section 8
covers them.

Here is where some real settings go:

| Setting | Same everywhere? | Where it lives |
| --- | --- | --- |
| CPV codes to track | Yes | `config/tender_radar.yaml` |
| Smallest contract value to track | Yes | `config/tender_radar.yaml` |
| Bronze folder | No | Environment variable |
| How much detail to log | No | Environment variable |
| Companies House key | No, and it's secret | Key Vault, or `.env` on a laptop |

T-SQL analogy: the YAML file is reference data deployed with the database
project, the same everywhere. Environment variables are the SQLCMD variables
in a publish profile, one set per server.

| Word | Meaning |
| --- | --- |
| **YAML** | A text format for structured settings. Indentation shows what belongs to what |
| **Environment variable** | A named value the operating system hands to a program when it starts |
| **`.env` file** | A local file of environment variables, for convenience on a laptop. Never committed |
| **CPV code** | The EU's 8-digit code for what a contract buys. `72` at the start means IT services |
| **Validation** | Checking that a value is acceptable before using it |

## 3. What the files look like

The YAML file, shortened:

```yaml
niche:
  name: uk-it-and-digital
  cpv_prefixes:
    - "72"      # IT services
    - "48"      # software packages
  cpv_exclude:
    - "32234"   # CCTV cameras: physical security, not IT
  min_value_gbp: 10000
```

A line with a dash is one item in a list. The quotes matter: `"72"` is text
and `72` is a number. CPV codes are labels made of digits, like phone numbers,
and some start with a zero that a number would lose. They are text here for
the same reason you'd choose `varchar(8)` over `int`.

The niche works like this in SQL:

```sql
WHERE (cpv LIKE '72%' OR cpv LIKE '48%' OR ...)
  AND NOT cpv LIKE '32234%'
```

The environment side is a set of names with the prefix `TENDER_RADAR_`, so
they can't be confused with another program's:

```bash
TENDER_RADAR_LOG_LEVEL=INFO
TENDER_RADAR_BRONZE_ROOT=data/bronze
```

## 4. Pydantic: a table definition for settings

YAML and environment variables arrive as loose text. **Pydantic** is a Python
library that compares them with a definition you write, and either gives you a
proper object or refuses. The definition is called a **model**.

You already know how to do this. It's `CREATE TABLE`:

| In Pydantic | In T-SQL |
| --- | --- |
| A model class, `class Niche` | A table definition |
| A typed field, `min_value_gbp: int` | A typed column |
| `Field(ge=0)` (ge: greater or equal) | `CHECK (min_value_gbp >= 0)` |
| `Field(default=0)` | `DEFAULT 0` |
| A field with no default | `NOT NULL` with no default |
| A pattern, `^\d{2,8}$` | `CHECK` with a pattern: 2 to 8 digits |
| `@model_validator` | A table-level `CHECK` that compares columns |
| `extra="forbid"` | Inserting into a column that doesn't exist fails |
| `frozen=True` | Read-only after loading |

The same idea applies as with constraints in a database. Bad data is turned
away at the door, so nothing inside has to keep checking for it.

## 5. The code

It is all in `settings.py`. This is the niche, shortened:

```python
class Niche(_Strict):  # 1
    name: Slug  # 2
    cpv_prefixes: list[CpvPrefix] = Field(min_length=1)  # 3
    cpv_exclude: list[CpvPrefix] = Field(default_factory=list)  # 4
    min_value_gbp: int = Field(default=0, ge=0)

    @model_validator(mode="after")  # 5
    def _check_prefixes(self) -> Self:
        orphans = [x for x in self.cpv_exclude if not self._included(x)]
        if orphans:
            raise ValueError(f"cpv_exclude entries not under any cpv_prefixes entry: {orphans}")
        return self
```

1. `_Strict` is a small base class of ours. It turns on `extra="forbid"` and
   `frozen=True`, so every YAML model gets both.
2. `Slug` is a text type with a pattern: lower-case words joined by hyphens.
3. A list of CPV prefixes, with at least one in it. An empty niche would track
   nothing, so it is refused.
4. Optional. If the file leaves it out, it is an empty list.
5. This runs after each field has passed on its own, and checks the fields
   against each other. Excluding `45` makes no sense if nothing includes `45`.
   It would have no effect, so it is probably a typo.

Loading happens once, when the program starts:

```python
def load_settings(config_file=None):
    runtime = RuntimeSettings()  # environment variables
    path = config_file or runtime.config_file
    return Settings(runtime=runtime, tracking=load_tracking_config(path))  # YAML
```

If either half is wrong, it raises a `ConfigError`. No request has been sent
and no file has been written. This is called **failing fast**.

## 6. Mistakes, and what catches them

These messages are real, with a few details trimmed.

**A misspelt name.** `cpv_prefix` for `cpv_prefixes`, the example from section
1:

```
Configuration error: config/tender_radar.yaml is invalid:
2 validation errors for TrackingConfig
niche.cpv_prefixes
  Field required
niche.cpv_prefix
  Extra inputs are not permitted
```

There are two errors for one typo: the name we needed is missing, and there is
a name we don't know. Read together, they show you the mistake. Without
`extra="forbid"`, you would get only the first. If the field had been
optional, you would get no error at all, so the rule matters most for those.

**Missing quotes.** `- 72` where `- "72"` was meant:

```
niche.cpv_prefixes.0
  Input should be a valid string
```

`.0` means the first item. Python counts from 0. The message doesn't repeat the
value it refused, which is on purpose. Section 8 explains why.

**A value outside the list.** `TENDER_RADAR_LOG_LEVEL=LOUD`:

```
log_level
  Input should be 'DEBUG', 'INFO', 'WARNING' or 'ERROR'
```

**What it can't catch.** `"73"` where you meant `"72"` is a valid prefix, for
research services. Validation checks that a value is possible, not that it's
what you wanted. That is why the niche is changed by a pull request, where a
person looks at it.

## 7. Which value wins?

For the environment settings, the first of these that has a value is used:

1. A real environment variable
2. The `.env` file
3. The default in the code

The YAML never competes with them, because no setting exists in both places.
That is deliberate. If an environment variable could change the niche, Azure
could be tracking something that nobody had reviewed, and the YAML file would
be misleading. So the two halves are separate models, and setting
`TENDER_RADAR_NICHE` as an environment variable has no effect. ADR-0028
records why.

There is a gap to know about. Unknown names are refused in the YAML and in
`.env`, but **ignored** in real environment variables. They have to be,
because the operating system is full of variables that belong to other
programs. A typo there, such as `TENDER_RADAR_LOGLEVEL`, gives you the default
and no warning. The check is to print the settings, as in section 9.

## 8. Secrets

There is one secret in the settings so far, the Companies House key, which is
needed from phase 5. It is protected in two ways.

**It isn't in the repository.** In Azure it will come from Key Vault. On a
laptop it goes in `.env`, which Git is told to ignore. If someone pastes it
into the YAML, `extra="forbid"` refuses to start. That is a useful alarm, but
if the file was already pushed, the key is public and must be replaced.

**It hides itself.** The field's type is `SecretStr`, which prints as stars:

```
"companies_house_api_key": "**********"
```

To use it, the code has to ask with `.get_secret_value()`. That keeps it out
of logs by accident, and makes every use easy to search for. It is like
Dynamic Data Masking: the value is there, but a casual read doesn't show it.

### The key under the wrong name

`SecretStr` protects a key only once it is in the right field. Suppose `.env`
has `TENDER_RADAR_COMPANIES_HOUSE_KEY`, with `API_` missing. No field matches,
so the line is refused, and nothing has marked its value as secret. Pydantic's
errors normally quote the value they refused. Ours did too, until PR 16, so
the full key would have appeared on screen and in the logs.

Both settings models now have `hide_input_in_errors=True`:

```
tender_radar_companies_house_key
  Extra inputs are not permitted
```

You still see which name is wrong and which rule it broke. The cost is that
harmless mistakes, such as `LOUD`, aren't quoted either.

### The key in a file that can't be read

There was one more way out. If the YAML itself is malformed, it fails before
Pydantic sees it, and the YAML library's error quotes the line it stopped at.
A key on that line would have been printed. PR 18 closed that too. Now you get
the problem and where it is, and you look at the line yourself:

```
config/tender_radar.yaml is not valid YAML: mapping values are not allowed here at line 4, column 21
```

The code has a detail worth knowing:

```python
except yaml.YAMLError as exc:
    raise ConfigError(f"{path} is not valid YAML: {_describe_yaml_error(exc)}") from None
```

When one error leads to another, Python normally prints both, so that you can
trace the cause. Here the original contains the text we are hiding.
`from None` tells Python to leave it out.

The lesson from both fixes is the same. A secret can escape through an error
message as easily as through a log line, so check what your errors print.

## 9. Try it

From the repository's folder:

```bash
uv run python -m tender_radar.settings
```

It prints every setting the program would use, with secrets masked. Run it
first whenever something behaves oddly.

Now make some mistakes. Copy the file, so that you can't damage the real one:

```bash
mkdir -p data
cp config/tender_radar.yaml data/practice.yaml
export TENDER_RADAR_CONFIG_FILE=data/practice.yaml
```

None of these prints anything when it works. In a terminal, silence means
success, and you only hear about failures. To be sure, run `ls data`: you
should see `practice.yaml`, and it should be in VS Code's file tree too. Git
ignores the `data` folder, so the copy can't be committed by accident.

Make each change below in `data/practice.yaml`, and undo it before the next.
Before you run the command, predict whether it will be accepted.

1. Change `min_value_gbp: 10000` to `-5`.
2. Change it to `"10000"`, with quotes.
3. Change the exclusion `"32234"` to `"45"`.
4. Add a second `- "72"` to `cpv_prefixes`.

<details>
<summary>Answers</summary>

1. Refused: `Input should be greater than or equal to 0`.
2. Accepted. Pydantic turns text into a number when the meaning is clear, like
   an implicit conversion from `'10000'` to `int`. It won't go the other way,
   which is why an unquoted `72` was refused as a prefix.
3. Refused: 45 isn't under any included prefix.
4. Refused: `cpv_prefixes has duplicates: ['72']`.
</details>

When you've finished, run `unset TENDER_RADAR_CONFIG_FILE`, or the program will
go on using the practice file in that terminal. The tests cover the same cases:

```bash
uv run pytest tests/test_settings.py -v
```

## 10. Check yourself

<details>
<summary>1. Where would you put these: the bronze folder, the list of saved views, the Companies House key?</summary>

The bronze folder is an environment variable, because it differs by machine.
Saved views go in the YAML, because they are part of the product. The key goes
in Key Vault, or in `.env` on a laptop.
</details>

<details>
<summary>2. Why check settings at the start, and not when each one is first used?</summary>

A bad value used late in the run fails late, perhaps an hour in and after
hundreds of requests. Checked at the start, it fails before anything has
happened.
</details>

<details>
<summary>3. Someone adds <code>TENDER_RADAR_MIN_VALUE_GBP=0</code> in Azure to track smaller contracts. What happens?</summary>

Nothing. The minimum value belongs to the YAML, and unknown environment
variables are ignored. The change needs a pull request.
</details>

<details>
<summary>4. The settings load without errors. What does that prove, and what doesn't it?</summary>

That every value is present, of the right type and within its rules. It doesn't
prove they are the values you meant.
</details>

<details>
<summary>5. Why is "ignore the unknown name and use the default" a bad way to handle a typo?</summary>

The program runs with settings you didn't choose, and tells no one. An error at
the start takes a minute to fix. Wrong results can go unnoticed for weeks.
</details>

## Sources

- Our decisions: [ADR-0014](../adr/0014-configuration-split.md) (where settings
  live), [ADR-0024](../adr/0024-first-niche-uk-it-and-digital.md) (the niche) and
  [ADR-0028](../adr/0028-configuration-loading.md) (loading and checking them)
- [Pydantic: models](https://docs.pydantic.dev/latest/concepts/models/) and
  [settings](https://docs.pydantic.dev/latest/concepts/pydantic_settings/)
- The error messages are from runs on 31 December 2026
