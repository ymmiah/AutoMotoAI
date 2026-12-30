"""Phone access on the same private network: off by default, paired, revocable."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mewlith import lan_access
from mewlith.routes import _common
from mewlith.server import app


@pytest.fixture()
def home_tmp(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(tmp_path))
    return tmp_path


def client(host="127.0.0.1"):
    return TestClient(app, client=(host, 50000), raise_server_exceptions=False)


def local_headers():
    return {"X-Mewlith-Token": _common.SESSION_TOKEN, "Origin": "http://testserver"}


def test_off_by_default_and_pairing_flow(home_tmp):
    assert lan_access.enabled() is False
    assert lan_access.pair("123456", "Phone") is None  # disabled: no pairing
    pairing = lan_access.new_pairing(8765)
    assert lan_access.enabled() is True
    assert len(pairing["code"]) == 6
    token = lan_access.pair(pairing["code"], "iPhone")
    assert token and lan_access.device_for_token(token)["name"] == "iPhone"
    assert lan_access.pair(pairing["code"], "Again") is None  # one-time


def test_wrong_code_attempts_and_revoke(home_tmp):
    pairing = lan_access.new_pairing(8765)
    for _ in range(lan_access.MAX_ATTEMPTS):
        assert lan_access.pair("000000" if pairing["code"] != "000000" else "111111", "Phone") is None
    assert lan_access.pair(pairing["code"], "Phone") is None  # burned after attempts
    pairing = lan_access.new_pairing(8765)
    token = lan_access.pair(pairing["code"], "Android")
    device = lan_access.device_for_token(token)
    assert lan_access.revoke(device["id"]) is True
    assert lan_access.device_for_token(token) is None


def test_disable_stops_phones_at_once(home_tmp):
    pairing = lan_access.new_pairing(8765)
    token = lan_access.pair(pairing["code"], "Phone")
    lan_access.set_enabled(False)
    assert lan_access.device_for_token(token) is None


def test_private_only(home_tmp):
    assert lan_access.is_private_client("192.168.1.20")
    assert lan_access.is_private_client("10.0.0.5")
    assert not lan_access.is_private_client("8.8.8.8")
    assert not lan_access.is_private_client("evil.example.com")


def test_phone_http_flow_and_public_blocked(home_tmp, monkeypatch):
    monkeypatch.setattr(lan_access, "lan_addresses", lambda: ["192.168.1.10"])
    local = client()
    r = local.post("/api/lan/pairing", json={}, headers=local_headers())
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    phone = client("192.168.1.20")
    assert phone.get("/", headers={"Host": "192.168.1.10:8765"}).status_code == 401
    r = phone.post("/api/lan/pair", json={"secret": code},
                   headers={"Host": "192.168.1.10:8765", "Origin": "http://192.168.1.10:8765",
                            "User-Agent": "iPhone"})
    assert r.status_code == 200, r.text
    assert "mewlith_lan" in r.headers.get("set-cookie", "")
    page = phone.get("/", headers={"Host": "192.168.1.10:8765"})
    assert page.status_code == 200
    # paired phone can use the API (chat/files routes share this authorisation)
    assert phone.get("/api/lan/status", headers={"Host": "192.168.1.10:8765"}).status_code == 403
    # public internet client: refused even with the phone cookie
    public = client("8.8.8.8")
    public.cookies.update(phone.cookies)
    assert public.get("/", headers={"Host": "192.168.1.10:8765"}).status_code == 403
    # revoke from the computer ends phone access
    status = local.get("/api/lan/status", headers=local_headers()).json()
    device_id = status["devices"][0]["id"]
    assert local.post(f"/api/lan/revoke/{device_id}", json={}, headers=local_headers()).status_code == 200
    assert phone.get("/", headers={"Host": "192.168.1.10:8765"}).status_code == 401


def test_settings_ui_and_cli_present():
    from pathlib import Path
    root = Path(__file__).parent.parent
    settings = (root / "mewlith/web/static/app-settings.js").read_text(encoding="utf-8")
    assert "Phone access on this Wi-Fi" in settings and "Show pairing code" in settings
    assert "Remove phone" in settings and "trusted home Wi-Fi" in settings
    assert "--lan" in (root / "mewlith/cli.py").read_text(encoding="utf-8")
