"""Tests for configuration loading (ADR-0014, ADR-0028)."""

import os
import traceback
from pathlib import Path

import pytest

from tender_radar.settings import (
    ConfigError,
    Environment,
    Niche,
    load_settings,
    load_tracking_config,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
COMMITTED_CONFIG = REPO_ROOT / "config" / "tender_radar.yaml"

VALID_YAML = """
niche:
  name: test-niche
  cpv_prefixes: ["72", "3223"]
  cpv_exclude: ["32234"]
"""


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """No stray TENDER_RADAR_* variables or developer .env file leak into tests."""
    for key in list(os.environ):
        if key.startswith("TENDER_RADAR_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def write(tmp_path: Path, text: str, name: str = "config.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- The committed config -------------------------------------------------


def test_committed_config_is_valid() -> None:
    config = load_tracking_config(COMMITTED_CONFIG)
    assert config.niche.name == "uk-it-and-digital"
    assert config.saved_views["south-west"].buyer_regions == ["UKK"]


@pytest.mark.parametrize(
    ("cpv", "expected"),
    [
        ("72000000", True),  # generic IT services
        ("72000000-5", True),  # with check digit
        ("48000000", True),  # software
        ("64200000", True),  # telecoms services
        ("32420000", True),  # network equipment
        ("32234000", False),  # CCTV cameras: excluded
        ("32230000", True),  # parent of the CCTV exclusion stays in
        ("64100000", False),  # postal services: 64 but not 642
        ("45000000", False),  # construction
        ("79000000", False),  # business services
    ],
)
def test_committed_niche_membership(cpv: str, expected: bool) -> None:
    niche = load_tracking_config(COMMITTED_CONFIG).niche
    assert niche.matches_cpv(cpv) is expected


# --- Niche rules ------------------------------------------------------------


def make_niche(**overrides: object) -> Niche:
    fields: dict[str, object] = {"name": "n", "cpv_prefixes": ["72"]} | overrides
    return Niche.model_validate(fields)


@pytest.mark.parametrize("bad", [None, "", "abc", "7", "72-000000", "720000001"])
def test_non_cpv_values_are_not_in_niche(bad: str | None) -> None:
    assert make_niche().matches_cpv(bad) is False


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"cpv_prefixes": []}, "at least 1"),
        ({"cpv_prefixes": ["7a"]}, "pattern"),
        ({"cpv_prefixes": ["7"]}, "pattern"),
        ({"cpv_prefixes": ["72", "72"]}, "duplicates"),
        ({"cpv_exclude": ["45"]}, "not under any"),
        ({"min_value_gbp": -1}, "greater than or equal"),
        ({"name": "UK IT"}, "pattern"),
        ({"cpv_prefix": ["72"]}, "Extra inputs"),  # typo in a key
    ],
)
def test_invalid_niche_is_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        make_niche(**overrides)


# --- Loading the YAML file --------------------------------------------------


def test_missing_file_names_the_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found: .*nope.yaml"):
        load_tracking_config(tmp_path / "nope.yaml")


def test_broken_yaml_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_tracking_config(write(tmp_path, "niche: [unclosed"))


def test_empty_file_reports_missing_niche(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="niche"):
        load_tracking_config(write(tmp_path, ""))


def test_secret_in_yaml_is_rejected(tmp_path: Path) -> None:
    text = VALID_YAML + "companies_house_api_key: abc123\n"
    with pytest.raises(ConfigError, match="Extra inputs"):
        load_tracking_config(write(tmp_path, text))


def test_secret_in_yaml_is_not_in_the_error(tmp_path: Path) -> None:
    text = VALID_YAML + "api_key: made-up-key\n"
    with pytest.raises(ConfigError, match="api_key") as excinfo:
        load_tracking_config(write(tmp_path, text))
    assert "made-up-key" not in str(excinfo.value)


@pytest.mark.parametrize(
    ("line", "position"),
    [
        ('api_key: "made-up-key', "line 6, column 10"),  # quote never closed
        ("api_key: made-up-key: x", "line 6, column 21"),  # stray colon
        ("api_key: [made-up-key", "line 6, column 10"),  # bracket never closed
        ("api_key: *made-up-key", "line 6, column 10"),  # read as an alias
        ("api_key: !made-up-key x", "line 6, column 10"),  # read as a tag
        ("api_key: !made-up-key!x y", "line 6, column 10"),  # read as a tag handle
    ],
)
def test_yaml_syntax_error_gives_position_not_content(
    tmp_path: Path, line: str, position: str
) -> None:
    with pytest.raises(ConfigError, match=f"not valid YAML: .*{position}") as excinfo:
        load_tracking_config(write(tmp_path, VALID_YAML + line + "\n"))
    # The formatted traceback includes any chained PyYAML error.
    assert "made-up-key" not in "".join(traceback.format_exception(excinfo.value))


def test_bad_region_in_saved_view(tmp_path: Path) -> None:
    text = VALID_YAML + "saved_views:\n  sw:\n    buyer_regions: [SW]\n"
    with pytest.raises(ConfigError, match="pattern"):
        load_tracking_config(write(tmp_path, text))


# --- Environment variables --------------------------------------------------


def test_defaults_without_env(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID_YAML))
    assert settings.runtime.environment is Environment.LOCAL
    assert settings.runtime.companies_house_api_key is None
    assert settings.niche.name == "test-niche"


def test_env_vars_override_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TENDER_RADAR_ENVIRONMENT", "prod")
    monkeypatch.setenv("TENDER_RADAR_BRONZE_ROOT", "/mnt/bronze")
    settings = load_settings(write(tmp_path, VALID_YAML))
    assert settings.runtime.environment is Environment.PROD
    assert settings.runtime.bronze_root == Path("/mnt/bronze")


def test_config_file_chosen_by_env_var(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write(tmp_path, VALID_YAML, name="other.yaml")
    monkeypatch.setenv("TENDER_RADAR_CONFIG_FILE", str(path))
    assert load_settings().niche.name == "test-niche"


def test_dotenv_file_is_read(tmp_path: Path) -> None:
    write(tmp_path, "TENDER_RADAR_LOG_LEVEL=DEBUG\n", name=".env")
    assert load_settings(write(tmp_path, VALID_YAML)).runtime.log_level == "DEBUG"


def test_invalid_env_value_is_a_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TENDER_RADAR_ENVIRONMENT", "staging")
    with pytest.raises(ConfigError, match="environment"):
        load_settings(write(tmp_path, VALID_YAML))


def test_niche_in_env_var_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The niche is reviewed in a PR; an env var must not quietly change it.
    monkeypatch.setenv("TENDER_RADAR_NICHE", '{"name": "sneaky", "cpv_prefixes": ["45"]}')
    assert load_settings(write(tmp_path, VALID_YAML)).niche.name == "test-niche"


def test_niche_in_dotenv_is_rejected(tmp_path: Path) -> None:
    write(tmp_path, "TENDER_RADAR_NICHE=anything\n", name=".env")
    with pytest.raises(ConfigError, match="niche"):
        load_settings(write(tmp_path, VALID_YAML))


def test_api_key_is_masked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TENDER_RADAR_COMPANIES_HOUSE_API_KEY", "super-secret")
    settings = load_settings(write(tmp_path, VALID_YAML))
    key = settings.runtime.companies_house_api_key
    assert key is not None
    assert key.get_secret_value() == "super-secret"
    assert "super-secret" not in repr(settings)
    assert "super-secret" not in settings.model_dump_json()


def test_misnamed_secret_in_dotenv_is_not_in_the_error(tmp_path: Path) -> None:
    # The real name ends in _API_KEY, so SecretStr never sees this value.
    write(tmp_path, "TENDER_RADAR_COMPANIES_HOUSE_KEY=made-up-key\n", name=".env")
    with pytest.raises(ConfigError, match="tender_radar_companies_house_key") as excinfo:
        load_settings(write(tmp_path, VALID_YAML))
    assert "made-up-key" not in str(excinfo.value)
