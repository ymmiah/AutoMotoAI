"""Tests for PR #208 additions:
1. External browser permission dialog & Tauri open_external_url command.
2. Full-authority Mewlith Doctor (scan + 1-click auto-fix + dedicated UI & API).
3. Advanced structured error detection across offline_doctor and router.
4. Zero-trace uninstallers + install-manifest shared-dependency permission safeguard.
"""
from __future__ import annotations
from tests.frontend_src import app_source

import json
import os
import stat
import struct
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import free_router
from mewlith import gguf_runtime as gguf
from mewlith import offline_doctor as doctor
from mewlith import router
from mewlith import server
from mewlith import settings as msettings

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# 1. External links: Tauri capability, validated native opener, and frontend prompt
# ---------------------------------------------------------------------------

def test_tauri_external_links_capability_and_rust_opener():
    cap = json.loads((ROOT / "apps/desktop/src-tauri/capabilities/external-links.json").read_text(encoding="utf-8"))
    assert "allow-open-external-url" in cap["permissions"]
    assert "http://127.0.0.1:8765/*" in cap["remote"]["urls"]
    assert "http://localhost:8765/*" in cap["remote"]["urls"]

    build_rs = (ROOT / "apps/desktop/src-tauri/build.rs").read_text(encoding="utf-8")
    assert '"open_external_url"' in build_rs

    main_rs = (ROOT / "apps/desktop/src-tauri/src/main.rs").read_text(encoding="utf-8")
    assert "fn validate_external_url" in main_rs
    assert "fn open_url_in_default_browser" in main_rs
    assert "fn spawn_open_url" in main_rs
    assert "async fn open_external_url" in main_rs
    # A URL is untrusted input: it must not be reinterpreted by a shell.
    opener = main_rs[main_rs.index("fn open_validated_url"):main_rs.index("fn spawn_open_url")]
    assert "validate_external_url(raw)?" in opener
    assert "opener(parsed.as_str())" in opener
    assert "app.opener().open_url(url, None::<&str>)" in opener
    assert "map_err" in opener
    assert "Command::new" not in opener
    assert 'args(["/C", "start", "", url_str])' not in main_rs


def test_frontend_external_link_permission_prompt_and_doctor_nav():
    html = (ROOT / "mewlith/web/index.html").read_text(encoding="utf-8")
    assert 'href="#/doctor"' in html
    assert 'data-rail="doctor"' in html
    assert 'id="doctorNavLink"' in html

    app_js = app_source()
    assert "function openExternalWithPrompt" in app_js
    assert "mewlith_allowed_external_origins" in app_js
    assert 'invoke("open_external_url"' in app_js
    assert "Open in browser" in app_js
    assert 'id="extAlways"' in app_js and 'type="checkbox" id="extAlways"' in app_js
    assert "PAGES.doctor =" in app_js
    assert "function renderDoctorErrorCard" in app_js


# ---------------------------------------------------------------------------
# 2. Full-authority Mewlith Doctor: scan + 1-click auto-fix + API endpoints
# ---------------------------------------------------------------------------

def _write_valid_gguf(path: Path) -> None:
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 1, 1) + bytes(128))


def test_doctor_detects_and_fixes_vision_model_parts_and_settings(monkeypatch, tmp_path):
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True)
    good_file = models_dir / "qwen2.5-0.5b.gguf"
    _write_valid_gguf(good_file)
    # Create orphaned .part file
    part_file = models_dir / "stalled-model.gguf.part"
    part_file.write_bytes(b"partial-data")

    monkeypatch.setattr(gguf, "models_dir", lambda: models_dir)
    monkeypatch.setattr(gguf, "runtime_status", lambda: {"installed": True, "backend": "cpu"})
    monkeypatch.setattr(gguf, "backend_memory", lambda: {"worked": "cpu", "failed": []})
    monkeypatch.setattr(gguf, "installed_ids", lambda: ["qwen2.5-0.5b"])
    monkeypatch.setattr(gguf, "_installed_path", lambda mid: good_file if mid == "qwen2.5-0.5b" else None)

    # Simulate broken state: vision-only Kimi-VL selected + unknown provider in provider_order
    state = {"gguf_model": "kimi-vl-a3b", "provider_order": ["groq", "nonexistent_ai"]}
    monkeypatch.setattr(gguf, "_selected", lambda: state["gguf_model"])
    monkeypatch.setattr(gguf, "use", lambda mid: state.__setitem__("gguf_model", mid) or {"ok": True})
    monkeypatch.setattr(msettings, "load", lambda: dict(state))
    monkeypatch.setattr(msettings, "update", lambda patch: state.update(patch) or dict(state))

    scan = doctor.full_scan(quick=True)
    codes = {i["code"] for i in scan["issues"]}
    assert "vision_only_model" in codes
    assert "corrupt_part_file" in codes
    assert "invalid_settings" in codes
    assert scan["status"] == "critical"
    assert scan["auto_fixable_count"] >= 3

    # Apply fix_all=True and verify everything is repaired!
    res = doctor.apply_fix(fix_all=True)
    assert res["ok"] is True
    assert state["gguf_model"] == "qwen2.5-0.5b"
    assert state["provider_order"] == ["groq"]
    assert not part_file.exists()

    post_codes = {i["code"] for i in res["scan"]["issues"]}
    assert "vision_only_model" not in post_codes
    assert "corrupt_part_file" not in post_codes
    assert "invalid_settings" not in post_codes


def test_doctor_api_scan_and_fix_endpoints(monkeypatch, tmp_path):
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True)
    part_file = models_dir / "orphan.gguf.part"
    part_file.write_bytes(b"12345")
    monkeypatch.setattr(gguf, "models_dir", lambda: models_dir)
    monkeypatch.setattr(gguf, "runtime_status", lambda: {"installed": True, "backend": "cpu"})
    monkeypatch.setattr(gguf, "backend_memory", lambda: {"worked": "cpu", "failed": []})
    monkeypatch.setattr(gguf, "_selected", lambda: None)
    monkeypatch.setattr(gguf, "installed_ids", lambda: [])

    client = TestClient(server.app)
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r = client.get("/api/doctor/scan", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert "checks" in body and len(body["checks"]) == 7
    assert any(i["code"] == "corrupt_part_file" for i in body["issues"])

    r2 = client.post("/api/doctor/fix", json={"fix_id": "clean_corrupt_parts"}, headers=headers)
    assert r2.status_code == 200
    fix_body = r2.json()
    assert fix_body["ok"] is True
    assert not part_file.exists()


# ---------------------------------------------------------------------------
# 3. Advanced structured error detection
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("code", [
    "vision_only_model", "model_missing", "invalid_model", "engine_missing",
    "runtime_library", "graphics_driver", "port_in_use", "stalled_download",
    "corrupt_part_file", "routing_conflict", "online_auth_failed", "online_rate_limited",
])
def test_structured_error_payload_has_all_fields_and_redacts_secrets(code):
    err = doctor.structured_error(
        code,
        detail="simulated detail",
        context={"model": "kimi-vl", "api_key": "sk-secret-must-not-appear"},
    )
    for field in ("code", "category", "title", "cause", "detail", "fix_label", "diagnostics"):
        assert err.get(field), f"missing {field} for {code}"
    assert "sk-secret-must-not-appear" not in err["diagnostics"]


@pytest.mark.parametrize(("tried", "expected_code"), [
    ([{"provider": "groq", "model": "llama", "ok": False, "error": "HTTP 401 unauthorized"}], "online_auth_failed"),
    ([{"provider": "groq", "model": "llama", "ok": False, "error": "HTTP 429 rate limit exceeded"}], "online_rate_limited"),
    ([{"provider": "local", "model": "kimi-vl", "ok": False, "error": "kimi-vl unsupported"}], "vision_only_model"),
    ([{"provider": "nvidia", "model": "m", "ok": False, "error": "request timed out"}], "reply_timeout"),
    ([], "no_online_keys"),
])
def test_router_all_providers_failed_structured_classification(tried, expected_code):
    exc = router.AllProvidersFailed(tried)
    s = exc.structured()
    assert s["code"] == expected_code
    assert s["ok"] is False
    assert s["diagnostics"]


# ---------------------------------------------------------------------------
# 4. Zero-trace uninstaller + install manifest shared-dependency safeguard
# ---------------------------------------------------------------------------

def test_uninstall_sh_zero_trace_and_shared_dependency_safeguard(tmp_path):
    script = ROOT / "scripts/uninstall.sh"
    assert script.is_file()
    # Check the mode git stores, not the local checkout (Windows has no exec bit).
    tracked = subprocess.check_output(["git", "ls-files", "-s", "--", "scripts/uninstall.sh"], cwd=ROOT, text=True)
    assert tracked.startswith("100755 "), "scripts/uninstall.sh must be executable"

    fake_home = tmp_path / "home"
    for rel in (
        ".local/share/mewlith/venv",
        ".cache/mewlith",
        ".config/mewlith",
        ".local/bin",
        ".mewlith",
    ):
        (fake_home / rel).mkdir(parents=True, exist_ok=True)
    (fake_home / ".local/bin/mewlith").write_text("#!/bin/sh\n", encoding="utf-8")
    (fake_home / ".bashrc").write_text(
        'export PATH="$HOME/bin:$PATH"\n# Mewlith\nexport PATH="$HOME/.local/share/mewlith/bin:$PATH"\n',
        encoding="utf-8",
    )
    manifest = {
        "schema_version": 1,
        "mewlith_version": "5.7.1",
        "shared_tools_installed_by_mewlith": [{"id": "poppler", "name": "poppler", "manager": "system"}],
        "shared_tools_preexisting": ["python3"],
    }
    (fake_home / ".mewlith/install-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    env = {**os.environ, "HOME": str(fake_home), "MEWLITH_DATA_DIR": str(fake_home / ".mewlith")}

    # Pass 1: --yes (keep ~/.mewlith and keep shared tools)
    r1 = subprocess.run(["sh", str(script), "--yes"], env=env, capture_output=True, text=True, check=True)
    assert not (fake_home / ".local/share/mewlith").exists()
    assert not (fake_home / ".cache/mewlith").exists()
    assert not (fake_home / ".config/mewlith").exists()
    assert not (fake_home / ".local/bin/mewlith").exists()
    bashrc = (fake_home / ".bashrc").read_text(encoding="utf-8")
    assert "share/mewlith/bin" not in bashrc
    assert "$HOME/bin" in bashrc
    # Personal data & shared tools MUST be preserved when --all / --remove-shared are not passed
    assert (fake_home / ".mewlith").exists()
    assert "Kept shared tool poppler" in r1.stdout

    # Pass 2: --all --remove-shared --yes --dry-run -> targets only shared_tools_installed_by_mewlith, never preexisting
    r2 = subprocess.run(
        ["sh", str(script), "--all", "--remove-shared", "--yes", "--dry-run"],
        env=env, capture_output=True, text=True, check=True,
    )
    assert "[DryRun] remove shared tool poppler" in r2.stdout
    assert "python3" not in r2.stdout

    # Pass 3: --all --yes (without --remove-shared) removes ~/.mewlith cleanly
    subprocess.run(["sh", str(script), "--all", "--yes"], env=env, capture_output=True, text=True, check=True)
    assert not (fake_home / ".mewlith").exists()


def test_windows_uninstaller_and_nsis_postuninstall_manifest_safeguard():
    uninst_ps1 = (ROOT / "scripts/uninstall.ps1").read_text(encoding="utf-8")
    for required in (
        "install-manifest.json",
        "shared_tools_installed_by_mewlith",
        "HKCU:\\Software\\Mewlith",
        "HKCU:\\Software\\AutoMotoAI",
        "HKCU:\\Software\\Classes\\mewlith",
        "-RemoveShared",
        "llama-server",
    ):
        assert required in uninst_ps1

    inst_ps1 = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8")
    assert "install-manifest.json" in inst_ps1
    assert "shared_tools_installed_by_mewlith" in inst_ps1
    assert "shared_tools_preexisting" in inst_ps1

    inst_sh = (ROOT / "scripts/install.sh").read_text(encoding="utf-8")
    assert "install-manifest.json" in inst_sh
    assert "shared_tools_installed_by_mewlith" in inst_sh

    hooks = (ROOT / "packaging/branding/out/installer-hooks.nsh").read_text(encoding="utf-8")
    assert "!macro NSIS_HOOK_POSTUNINSTALL" in hooks
    post = hooks.split("!macro NSIS_HOOK_POSTUNINSTALL", 1)[1]
    assert 'DeleteRegKey HKCU "Software\\Mewlith"' in post
    assert 'DeleteRegKey HKCU "Software\\AutoMotoAI"' in post
    assert 'DeleteRegKey HKCU "Software\\Classes\\mewlith"' in post
    assert "install-manifest.json" in post
    assert "MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2" in post


def test_uninstall_sh_survives_path_containing_mewlith(tmp_path):
    script_src = ROOT / "scripts/uninstall.sh"
    mewlith_dir = tmp_path / "mewlith-checkout"
    mewlith_dir.mkdir(parents=True)
    script_copy = mewlith_dir / "uninstall.sh"
    script_copy.write_text(script_src.read_text(encoding="utf-8"), encoding="utf-8")
    fake_home = tmp_path / "home"
    (fake_home / ".cache/mewlith").mkdir(parents=True)
    env = {**os.environ, "HOME": str(fake_home), "MEWLITH_DATA_DIR": str(fake_home / ".mewlith")}
    r = subprocess.run(["sh", str(script_copy), "--yes"], env=env, capture_output=True, text=True, check=True)
    assert r.returncode == 0
    assert not (fake_home / ".cache/mewlith").exists()
