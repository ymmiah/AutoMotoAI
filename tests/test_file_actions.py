"""Output file actions from the chat: Open, Show in folder, Save as - safe on every OS.

The endpoint acts on the computer running Mewlith, so it needs the session token and a loopback
client, only reaches real files inside the workspace (no traversal, no symlink escape) and never
runs a program or script.
"""

import os
import sys

import pytest
from fastapi.testclient import TestClient

from mewlith import file_actions as fa
from mewlith import sandbox, server

H = {"X-Mewlith-Token": server.SESSION_TOKEN}


@pytest.fixture
def ws():
    root = sandbox.default_root()
    (root / "artifacts" / "t").mkdir(parents=True, exist_ok=True)
    (root / "artifacts" / "t" / "Deck one.pptx").write_bytes(b"PK\x03\x04 deck")
    return root


@pytest.fixture
def spawned(monkeypatch):
    calls = []
    monkeypatch.setattr(fa, "_spawn", lambda argv: calls.append(argv))
    # act as a desktop session with no D-Bus file manager, whatever the test machine has
    monkeypatch.setattr(fa, "available", lambda: {"open": True, "reveal": True, "save_dialog": False})
    monkeypatch.setattr(fa.shutil, "which", lambda name: None)
    if os.name == "nt":
        monkeypatch.setattr(os, "startfile", lambda p: calls.append(["startfile", p]), raising=False)
    return calls


def post(c, path, action, headers=H):
    return c.post("/api/files/action", json={"path": path, "action": action}, headers=headers)


def test_actions_capabilities_local_vs_lan(ws):
    local = TestClient(server.app).get("/api/files/actions", headers=H).json()
    assert local["local"] is True and set(local) >= {"open", "reveal", "save_dialog", "desktop", "platform"}
    lan = TestClient(server.app, client=("192.168.1.20", 50000))
    r = lan.get("/api/files/actions", headers=H)
    assert r.status_code in (401, 403, 421) or r.json()["open"] is False  # refused before or after Host checks


def test_open_needs_token_and_this_computer(ws, spawned):
    c = TestClient(server.app)
    assert post(c, "artifacts/t/Deck one.pptx", "open", headers={}).status_code == 403
    lan = TestClient(server.app, client=("192.168.1.20", 50000))
    assert post(lan, "artifacts/t/Deck one.pptx", "open").status_code in (401, 403, 421)
    assert spawned == []


@pytest.mark.parametrize("bad", ["../outside.txt", "../../etc/passwd", "/etc/passwd", "~/secret.txt",
                                 "artifacts/../../x.txt", "C:\\Windows\\win.ini"])
def test_traversal_is_refused(ws, spawned, bad):
    r = post(TestClient(server.app), bad, "open")
    assert r.status_code in (400, 404)
    assert spawned == []


@pytest.mark.skipif(os.name == "nt", reason="symlinks need admin rights on Windows")
def test_symlink_escape_is_refused(ws, spawned, tmp_path):
    secret = tmp_path / "outside.pdf"
    secret.write_bytes(b"%PDF-1.4\n%%EOF")
    (ws / "artifacts" / "t" / "link.pdf").symlink_to(secret)
    r = post(TestClient(server.app), "artifacts/t/link.pdf", "open")
    assert r.status_code == 400
    assert spawned == []


@pytest.mark.parametrize("name,data", [("run.exe", b"MZ\x90\x00"), ("x.bat", b"@echo off"), ("x.ps1", b"Write-Host"),
                                       ("x.sh", b"echo"), ("macro.xlsm", b"PK"), ("x.js", b"alert(1)"),
                                       ("innocent.pdf", b"MZ\x90\x00rest"), ("noext", b"\x7fELF\x02")])
def test_open_never_runs_programs(ws, spawned, name, data):
    (ws / "artifacts" / "t" / name).write_bytes(data)
    r = post(TestClient(server.app), f"artifacts/t/{name}", "open")
    assert r.status_code == 409
    assert r.json()["detail"]["blocked"] is True and "safety" in r.json()["detail"]["message"]
    assert spawned == []
    # showing it in its folder is fine - that runs nothing
    assert post(TestClient(server.app), f"artifacts/t/{name}", "reveal").status_code == 200


def test_open_and_reveal_use_the_os_without_a_shell(ws, spawned, monkeypatch):
    c = TestClient(server.app)
    real = str(ws.resolve() / "artifacts" / "t" / "Deck one.pptx")
    for plat, want_open, want_reveal in (
        ("macos", ["open", real], ["open", "-R", real]),
        ("linux", ["xdg-open", real], None),
    ):
        spawned.clear()
        monkeypatch.setattr(fa, "platform", lambda plat=plat: plat)
        assert post(c, "artifacts/t/Deck one.pptx", "open").status_code == 200
        assert post(c, "artifacts/t/Deck one.pptx", "reveal").status_code == 200
        assert spawned[0] == want_open
        assert spawned[1] == (want_reveal or ["xdg-open", str(ws.resolve() / "artifacts" / "t")])
    spawned.clear()
    monkeypatch.setattr(fa, "platform", lambda: "windows")
    assert post(c, "artifacts/t/Deck one.pptx", "reveal").status_code == 200
    assert spawned == [f'explorer.exe /select,"{real}"']


def test_save_as_copies_to_the_dialog_choice(ws, monkeypatch, tmp_path):
    dest = tmp_path / "chosen" / "Copy.pptx"
    dest.parent.mkdir()
    monkeypatch.setattr(fa, "ask_save_path", lambda name: str(dest))
    r = post(TestClient(server.app), "artifacts/t/Deck one.pptx", "save")
    assert r.status_code == 200 and r.json()["saved"] == str(dest)
    assert dest.read_bytes() == b"PK\x03\x04 deck"
    monkeypatch.setattr(fa, "ask_save_path", lambda name: None)
    assert post(TestClient(server.app), "artifacts/t/Deck one.pptx", "save").json() == {"ok": False, "cancelled": True}


def test_save_without_a_dialog_falls_back_to_downloads(ws, monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "Deck one.pptx").write_text("older")
    monkeypatch.setattr(fa.Path, "home", classmethod(lambda cls: home))

    def no_dialog(name):
        raise fa.ActionError("no save dialog on this computer")

    monkeypatch.setattr(fa, "ask_save_path", no_dialog)
    r = post(TestClient(server.app), "artifacts/t/Deck one.pptx", "save").json()
    assert r["fallback"] is True and r["saved"].endswith("Deck one (2).pptx")
    assert (home / "Downloads" / "Deck one.pptx").read_text() == "older"  # never overwritten


def test_save_dialog_gets_the_name_through_the_environment(monkeypatch):
    seen = {}

    class R:
        stdout = "/tmp/x.pptx\n"
        returncode = 0

    def fake_run(argv, **kw):
        seen["argv"], seen["env"] = argv, kw["env"]
        return R()

    monkeypatch.setattr(fa.subprocess, "run", fake_run)
    monkeypatch.setattr(fa, "platform", lambda: "windows")
    name = "evil'; Remove-Item C:\\ -Recurse; '.pptx"
    assert fa.ask_save_path(name) == "/tmp/x.pptx"
    assert name not in " ".join(seen["argv"]) and seen["env"]["MEWLITH_SAVE_NAME"] == name
    monkeypatch.setattr(fa, "platform", lambda: "macos")
    fa.ask_save_path(name)
    assert name not in " ".join(seen["argv"])
    monkeypatch.setattr(fa, "platform", lambda: "linux")
    monkeypatch.setattr(fa, "available", lambda: {"open": False, "reveal": False, "save_dialog": False})
    with pytest.raises(fa.ActionError):  # no desktop session: Save falls back to Downloads instead
        fa.ask_save_path(name)


def test_missing_file_is_404(ws, spawned):
    assert post(TestClient(server.app), "artifacts/t/nope.pptx", "open").status_code == 404
