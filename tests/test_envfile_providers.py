""".env parsing and provider factory tests (no secrets, no network)."""

import pytest

from app.envfile import env_value, parse_env_file, set_env_value
from app.providers import (
    DEFAULT_PROVIDER,
    VALID_PROVIDERS,
    active_provider_name,
    get_provider,
    provider_catalog,
)
from app.providers.waapi import WaAPIProvider


def test_parse_env_file_handles_quotes_and_comments(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment line\n"
        "\n"
        "SEND_PROVIDER=waapi\n"
        "WAAPI_TOKEN='quoted value'\n"
        'WAAPI_BASE_URL="https://waapi.app/api/v1"\n'
        "WAAPI_INSTANCE_ID = 42 \n"
        "NOT_AN_ASSIGNMENT\n"
    )
    values = parse_env_file(env_file)
    assert values["SEND_PROVIDER"] == "waapi"
    assert values["WAAPI_TOKEN"] == "quoted value"
    assert values["WAAPI_BASE_URL"] == "https://waapi.app/api/v1"
    assert values["WAAPI_INSTANCE_ID"] == "42"
    assert "NOT_AN_ASSIGNMENT" not in values


def test_env_value_defaults_when_file_missing(tmp_path):
    assert env_value("WAAPI_TOKEN", "", tmp_path / ".env") == ""


def test_set_env_value_creates_and_updates_file(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("SEND_PROVIDER=playwright\nWAAPI_INSTANCE_ID=7\n")

    set_env_value("SEND_PROVIDER", "waapi", env_file)
    set_env_value("WAAPI_TOKEN", "abc123", env_file)
    set_env_value("SEND_PROVIDER", "playwright", env_file)

    values = parse_env_file(env_file)
    assert values["SEND_PROVIDER"] == "playwright"  # updated in place, once
    assert values["WAAPI_INSTANCE_ID"] == "7"  # untouched
    assert values["WAAPI_TOKEN"] == "abc123"  # appended
    assert env_file.read_text().count("SEND_PROVIDER=") == 1


def test_active_provider_reads_env(monkeypatch):
    monkeypatch.setattr("app.providers.env_value", lambda key, default="", path=None: "waapi")
    assert active_provider_name() == "waapi"

    monkeypatch.setattr("app.providers.env_value", lambda key, default="", path=None: "carrier-pigeon")
    assert active_provider_name() == DEFAULT_PROVIDER  # invalid values fall back

    monkeypatch.setattr("app.providers.env_value", lambda key, default="", path=None: "")
    assert active_provider_name() == DEFAULT_PROVIDER

    assert set(VALID_PROVIDERS) == {"playwright", "waapi"}


def test_get_provider_waapi():
    provider = get_provider("waapi")
    assert isinstance(provider, WaAPIProvider)
    assert provider.name == "waapi"


def test_get_provider_playwright_requires_worker():
    with pytest.raises(ValueError):
        get_provider("playwright")

    class DummyWorker:
        state = "idle"

    provider = get_provider("playwright", worker=DummyWorker())
    assert provider.name == "playwright"
    assert provider.worker.state == "idle"


def test_provider_catalog_has_no_secrets(monkeypatch):
    values = {"WAAPI_TOKEN": "super-secret", "WAAPI_INSTANCE_ID": "42"}
    monkeypatch.setattr(
        "app.providers.env_value",
        lambda key, default="", path=None: values.get(key, ""),
    )
    catalog = provider_catalog()
    names = {entry["name"] for entry in catalog}
    assert names == {"playwright", "waapi"}
    waapi_entry = next(e for e in catalog if e["name"] == "waapi")
    assert waapi_entry["configured"] is True
    assert "super-secret" not in str(catalog)
