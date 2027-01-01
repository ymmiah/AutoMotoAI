"""D3: Offline mode is the first-run default. A fresh install (no settings file yet) starts
offline; an existing install keeps what it already has stored; MEWLITH_OFFLINE (and the
AUTOMOTO_OFFLINE alias) still overrides everything.

The conftest ``isolated_home`` fixture already points MEWLITH_DATA_DIR at a fresh empty
folder and clears MEWLITH_OFFLINE, so "no settings file" here is a real fresh install.
Nothing here touches the real ~/.mewlith.
"""

import json

import pytest

from mewlith import legacy, local_llm, settings, tenancy


@pytest.fixture(autouse=True)
def fresh_install():
    """Opt out of conftest's existing-install baseline: this file tests the fresh-install
    default, so start with no settings file at all."""
    p = settings.path()
    if p.exists():
        p.unlink()
    yield
    if p.exists():
        p.unlink()


@pytest.fixture(autouse=True)
def no_offline_env(monkeypatch):
    monkeypatch.delenv("AUTOMOTO_OFFLINE", raising=False)


def test_fresh_install_defaults_to_online_with_keyless_enabled():
    assert not settings.path().exists()
    loaded = settings.load()
    assert loaded["offline"] is False
    assert loaded["free_public_ai"] is True
    assert settings.get("offline") is False
    assert local_llm.offline() is False


def test_existing_settings_file_with_offline_false_stays_online():
    settings.path().write_text(json.dumps({"offline": False}), encoding="utf-8")
    assert settings.load()["offline"] is False
    assert local_llm.offline() is False


def test_existing_settings_file_with_offline_true_stays_offline():
    settings.path().write_text(json.dumps({"offline": True}), encoding="utf-8")
    assert settings.load()["offline"] is True
    assert local_llm.offline() is True


def test_existing_settings_file_without_the_key_keeps_the_old_default():
    settings.path().write_text(json.dumps({"theme": "cloud"}), encoding="utf-8")
    assert settings.load()["offline"] is False
    assert local_llm.offline() is False


def test_existing_corrupt_settings_file_keeps_the_old_default():
    settings.path().write_text("not json", encoding="utf-8")
    assert settings.load()["offline"] is False


def test_turning_offline_off_on_a_fresh_install_persists():
    assert settings.update({"offline": False})["offline"] is False
    assert settings.load()["offline"] is False
    assert local_llm.offline() is False


def test_first_save_on_a_fresh_install_keeps_the_online_default():
    assert settings.update({"theme": "cloud"})["offline"] is False
    assert settings.load()["offline"] is False


@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_env_forces_offline_over_stored_false(monkeypatch, value):
    settings.path().write_text(json.dumps({"offline": False}), encoding="utf-8")
    monkeypatch.setenv("MEWLITH_OFFLINE", value)
    assert local_llm.offline() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off"])
def test_env_forces_online_over_fresh_default_and_stored_true(monkeypatch, value):
    settings.path().write_text(json.dumps({"offline": True}), encoding="utf-8")
    assert local_llm.offline() is True
    monkeypatch.setenv("MEWLITH_OFFLINE", value)
    assert local_llm.offline() is False


def test_legacy_alias_env_forces_offline_and_online(monkeypatch):
    monkeypatch.setenv("AUTOMOTO_OFFLINE", "1")
    legacy.alias_env()
    assert local_llm.offline() is True
    monkeypatch.setenv("AUTOMOTO_OFFLINE", "0")
    monkeypatch.delenv("MEWLITH_OFFLINE", raising=False)
    legacy.alias_env()
    assert local_llm.offline() is False


def test_new_env_name_wins_over_the_legacy_alias(monkeypatch):
    monkeypatch.setenv("AUTOMOTO_OFFLINE", "1")
    monkeypatch.setenv("MEWLITH_OFFLINE", "0")
    legacy.alias_env()
    assert local_llm.offline() is False


def test_hosted_account_without_a_settings_file_stays_online(tmp_path):
    """A hosted account is not an install: no settings file of its own, and no way to flip
    the switch (PUT /api/settings is local-only), so the fresh-install default must not
    strand a new hosted user offline."""
    tenant = tenancy.Tenant(id="u1", username="noor", role="user", home=tmp_path / "users" / "u1")
    with tenancy.use(tenant):
        assert not settings.path().exists()
        assert settings.load()["offline"] is False
        assert local_llm.offline() is False
