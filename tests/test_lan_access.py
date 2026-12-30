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
    assert not lan_access.is_private_client("192.0.2.1")  # documentation, not a LAN range
    assert not lan_access.is_private_client("224.0.0.1")  # multicast
    assert not lan_access.is_private_client("240.0.0.1")  # reserved
    assert not lan_access.is_private_client("0.0.0.0")
    assert lan_access.is_private_client("fd00::1")
    assert lan_access.is_private_client("::ffff:192.168.1.5")


def test_phone_http_flow_and_public_blocked(home_tmp, monkeypatch):
    monkeypatch.setattr(lan_access, "lan_addresses", lambda: ["192.168.1.10"])
    local = client()
    r = local.post("/api/lan/pairing", json={}, headers=local_headers())
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    phone = client("192.168.1.20")
    assert phone.get("/", headers={"Host": "192.168.1.10:8765"}).status_code == 401
    headers = {"Host": "192.168.1.10:8765"}
    pair_page = phone.get("/pair", headers=headers)
    assert pair_page.status_code == 200
    assert "script-src 'self'" in pair_page.headers["content-security-policy"]
    assert '<script src="/static/lan-pair.js" defer>' in pair_page.text
    assert phone.get("/static/lan-pair.js", headers=headers).status_code == 200
    assert phone.get("/static/app.js", headers=headers).status_code == 401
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
    assert public.get("/static/lan-pair.js", headers=headers).status_code == 403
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


def test_pairing_url_preserves_hyphen_and_code_normalisation(home_tmp, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    monkeypatch.setattr(lan_access, "lan_addresses", lambda: ["192.168.1.10"])
    monkeypatch.setattr(lan_access.secrets, "token_urlsafe", lambda n: "example-token" if n == 24 else "example-device")
    pairing = lan_access.new_pairing(8765)
    assert pairing["qr_svg"] and "<svg" in pairing["qr_svg"]
    sent = parse_qs(urlparse(pairing["urls"][0]).query)["t"][0]
    assert sent == "example-token"
    assert lan_access.pair(sent, "Phone")
    assert lan_access.pair(sent, "Phone") is None
    pairing = lan_access.new_pairing(8765)
    code = pairing["code"]
    assert lan_access.pair(code[:3] + "-" + code[3:], "Phone")


def test_phone_mode_rejects_hosted_cli(home_tmp, monkeypatch, capsys):
    from mewlith import cli, server

    monkeypatch.setattr(server, "run", lambda **kwargs: pytest.fail("must not start hosted LAN"))
    assert cli.main(["serve", "--hosted", "--lan", "--no-browser"]) == 2
    assert "only for the local desktop server" in capsys.readouterr().out
    assert not lan_access.enabled()
    monkeypatch.setenv("MEWLITH_MODE", "multiuser")
    assert cli.main(["serve", "--lan", "--no-browser"]) == 2
    assert not lan_access.enabled()


def test_local_serve_does_not_trust_forwarded_client_addresses(home_tmp, monkeypatch):
    from mewlith import server
    import uvicorn

    monkeypatch.setattr(server, "check_port", lambda *_: None)
    monkeypatch.setattr(server, "write_session_file", lambda *_: None)
    monkeypatch.setattr(server, "remove_session_file", lambda: None)
    monkeypatch.setattr(server.mcp_mod, "connect_all", lambda: ([], []))
    monkeypatch.setattr(server.routines_mod.Scheduler, "start", lambda self: None)
    called = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: called.update(kwargs))
    server.run(open_browser=False)
    assert called["host"] == "127.0.0.1"
    assert called["proxy_headers"] is False
