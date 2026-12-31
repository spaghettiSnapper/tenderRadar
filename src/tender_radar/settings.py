"""Configuration: what to track (YAML) and how this environment runs (env vars).

ADR-0014 splits configuration three ways:

- **YAML** (`config/tender_radar.yaml`, committed): *what to track*, such as the
  niche. Changing it is a pull request, so it is reviewed and versioned.
- **Environment variables** (or a local `.env` file, never committed): values
  that differ between a laptop and Azure, such as where bronze is written.
- **Key Vault**: secrets. In Azure the Container Apps Job maps the Key Vault
  secret to an environment variable, so the code only ever reads env vars.

ADR-0028 makes the split structural: the two halves are separate Pydantic
models, each rejecting unknown keys. A secret pasted into the YAML file, or a
niche override set as an environment variable, fails at start-up instead of
being silently used.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    ValidationError,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_CONFIG_FILE = Path("config/tender_radar.yaml")
ENV_PREFIX = "TENDER_RADAR_"

# A CPV prefix is the start of an 8-digit CPV code: "72" means every code
# beginning 72 (IT services). Two digits is a CPV division, the coarsest level.
CpvPrefix = Annotated[str, StringConstraints(pattern=r"^\d{2,8}$")]

# ITL1 (formerly NUTS1) region codes as they appear in OCDS address.region,
# for example UKK for South West. UKC (North East) to UKN (Northern Ireland).
Itl1Region = Annotated[str, StringConstraints(pattern=r"^UK[C-N]$")]

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]

_CPV_DIGITS = re.compile(r"^\s*(\d{2,8})(?:-\d)?\s*$")


class ConfigError(Exception):
    """Configuration is missing or invalid. Raised once, at start-up."""


class _Strict(BaseModel):
    """Base for YAML models: immutable, and unknown keys are an error."""

    # Errors name the key and the rule, never the value: a rejected value may
    # be a secret under the wrong name, where no SecretStr field masks it.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Niche(_Strict):
    """The configured niche: the narrow slice that gets paid enrichment.

    A contract is in the niche when its CPV code starts with one of
    `cpv_prefixes` and with none of `cpv_exclude`. `min_value_gbp` is applied
    later, in silver (phase 5), where a missing value can be handled explicitly.
    """

    name: Slug
    cpv_prefixes: list[CpvPrefix] = Field(min_length=1)
    cpv_exclude: list[CpvPrefix] = Field(default_factory=list)
    min_value_gbp: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _check_prefixes(self) -> Self:
        for field in ("cpv_prefixes", "cpv_exclude"):
            values = getattr(self, field)
            dupes = sorted({v for v in values if values.count(v) > 1})
            if dupes:
                raise ValueError(f"{field} has duplicates: {dupes}")

        # An exclusion that no prefix includes can never apply: almost
        # certainly a typo, so fail loudly rather than ignore it.
        orphans = [x for x in self.cpv_exclude if not self._included(x)]
        if orphans:
            raise ValueError(f"cpv_exclude entries not under any cpv_prefixes entry: {orphans}")
        return self

    def _included(self, digits: str) -> bool:
        return any(digits.startswith(p) for p in self.cpv_prefixes)

    def matches_cpv(self, cpv_code: str | None) -> bool:
        """True if a CPV code such as "72000000" or "72000000-5" is in the niche.

        The optional "-5" is CPV's check digit and is ignored. Anything that
        is not a CPV code (None, empty, letters) is not in the niche.
        """
        if not cpv_code:
            return False
        match = _CPV_DIGITS.match(cpv_code)
        if not match:
            return False
        digits = match.group(1)
        return self._included(digits) and not any(digits.startswith(x) for x in self.cpv_exclude)


class SavedView(_Strict):
    """A filter applied in reports, not a pipeline boundary (ADR-0024)."""

    description: str = ""
    buyer_regions: list[Itl1Region] = Field(min_length=1)


class TrackingConfig(_Strict):
    """What to track. Loaded from the committed YAML file."""

    niche: Niche
    saved_views: dict[Slug, SavedView] = Field(default_factory=dict)


class Environment(StrEnum):
    LOCAL = "local"
    PROD = "prod"


class RuntimeSettings(BaseSettings):
    """How this environment runs. Read from TENDER_RADAR_* env vars or `.env`."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
        frozen=True,
        hide_input_in_errors=True,  # as in _Strict: a rejected value may be a secret
    )

    environment: Environment = Environment.LOCAL
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    config_file: Path = DEFAULT_CONFIG_FILE
    bronze_root: Path = Path("data/bronze")
    # SecretStr hides the value in repr, logs and model_dump(); call
    # .get_secret_value() only at the point of use.
    companies_house_api_key: SecretStr | None = None


class Settings(BaseModel):
    """Everything the pipeline needs, validated together."""

    model_config = ConfigDict(frozen=True)

    runtime: RuntimeSettings
    tracking: TrackingConfig

    @property
    def niche(self) -> Niche:
        return self.tracking.niche


def _describe_yaml_error(exc: yaml.YAMLError) -> str:
    """Say what is wrong and where, without quoting the file.

    PyYAML's own message includes the broken line, which may hold a secret.
    """
    if not isinstance(exc, yaml.MarkedYAMLError):
        return str(exc)  # ReaderError: one illegal character and its position

    # Only the scanner's `problem` is safe to repeat: it quotes one character at
    # most. Later stages quote whole aliases and tags, such as "*my-secret".
    problem = exc.problem if isinstance(exc, yaml.scanner.ScannerError) else None
    parts = []
    for text, mark in ((exc.context, exc.context_mark), (problem, exc.problem_mark)):
        where = f"line {mark.line + 1}, column {mark.column + 1}" if mark else None
        part = " at ".join(p for p in (text, where) if p)
        if part:
            parts.append(part)
    return "; ".join(parts)


def load_tracking_config(path: Path) -> TrackingConfig:
    """Read and validate the YAML file, with the path in any error message."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(
            f"Config file not found: {path}. Run from the repo root or set {ENV_PREFIX}CONFIG_FILE."
        ) from None

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        # `from None`: a traceback would otherwise print the original error too.
        raise ConfigError(f"{path} is not valid YAML: {_describe_yaml_error(exc)}") from None

    try:
        return TrackingConfig.model_validate(data or {})
    except ValidationError as exc:
        raise ConfigError(f"{path} is invalid:\n{exc}") from exc


def load_settings(config_file: Path | None = None) -> Settings:
    """Load and validate all configuration. Call once, at start-up.

    `config_file` overrides TENDER_RADAR_CONFIG_FILE, mainly for tests.
    """
    try:
        runtime = RuntimeSettings()
    except ValidationError as exc:
        raise ConfigError(f"Environment settings ({ENV_PREFIX}*) are invalid:\n{exc}") from exc

    path = config_file or runtime.config_file
    return Settings(runtime=runtime, tracking=load_tracking_config(path))


def main() -> None:
    """Print the validated configuration, secrets masked. Exit 1 if invalid."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        raise SystemExit(f"Configuration error: {exc}") from None
    print(settings.model_dump_json(indent=2))


if __name__ == "__main__":
    main()


__all__ = [
    "ConfigError",
    "Environment",
    "Niche",
    "RuntimeSettings",
    "SavedView",
    "Settings",
    "TrackingConfig",
    "load_settings",
    "load_tracking_config",
]
