"""Installing over an older version: the installers must find and remove what the old name left behind, and must
never touch the user's data (chats, memory, keys, settings).

The real NSIS / MSI run happens in the Windows desktop CI job (it builds both installers from these files); these
tests pin the pieces that make the cleanup work.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONF = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
HOOKS = (ROOT / "packaging/branding/out/installer-hooks.nsh").read_text(encoding="utf-8")
WXS = (ROOT / "apps/desktop/src-tauri/wix/main.wxs").read_text(encoding="utf-8")


def _upgrade_code(binary: str) -> str:
    """How Tauri derives a Windows Installer UpgradeCode (checked against the real 5.6.0 and 5.6.2 MSIs)."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{binary}.exe.app.x64")).upper()


def test_nsis_installer_removes_an_older_automoto_ai_install_silently():
    pre = HOOKS.split("!macro NSIS_HOOK_PREINSTALL", 1)[1]
    assert "MEWLITH_REMOVE_OLD_INSTALLS" in pre
    # finds the per-user uninstall entry by its old display name and runs the uninstaller silently, and waits for it
    assert 'StrCpy $R3 $R3 11' in HOOKS and '$R3 == "AutoMoto AI"' in HOOKS
    assert "ExecWait '$R4 /S _?=$R5'" in HOOKS
    # the old app, its engine (started from the old venv), and the old log-on task are stopped first
    assert 'taskkill /F /IM "AutoMoto AI.exe"' in HOOKS
    assert r"*\automoto-ai\venv\*" in HOOKS
    assert 'schtasks /Delete /TN "AutoMoto AI" /F' in HOOKS
    # the stale engine copy and the WebView caches go
    assert r'RMDir /r "$LOCALAPPDATA\automoto-ai"' in HOOKS
    for cache in ("Cache", "Code Cache", "GPUCache", "Service Worker"):
        assert rf'EBWebView\Default\{cache}"' in HOOKS
    assert "com.ymmiah.automoto" in HOOKS and "com.ymmiah.mewlith" in HOOKS


def test_the_cleanup_never_deletes_user_data():
    pre_hooks = HOOKS.split("!macro NSIS_HOOK_POSTUNINSTALL", 1)[0]
    for line in pre_hooks.splitlines():
        if re.match(r"\s*(RMDir|Delete|DeleteRegKey)\b", line):
            for data in ("\\.automoto", "\\.mewlith", "settings.json", ".env", "Local Storage", "Cookies", "chats", "memory"):
                assert data not in line, line
            # only these folders may be removed recursively
            if "/r" in line:
                assert re.search(r'automoto-ai"|EBWebView\\Default\\(Cache|Code Cache|GPUCache|Service Worker)"', line), line
    assert "DeleteAppData" not in pre_hooks.split("MEWLITH_UNINSTALL_OLD_ENTRY", 1)[1]


def test_nsis_hook_compiles_when_makensis_is_available(tmp_path):
    makensis = shutil.which("makensis")
    if not makensis:
        pytest.skip("makensis not installed here; the Windows desktop job builds the real installer")
    body = HOOKS[HOOKS.index("!macro MEWLITH_UNINSTALL_OLD_ENTRY"):]
    (tmp_path / "hook.nsh").write_text(body, encoding="utf-8")
    (tmp_path / "t.nsi").write_text(
        'Unicode true\n!include "LogicLib.nsh"\nName "t"\nOutFile "t.exe"\nRequestExecutionLevel user\n'
        'InstallDir "$TEMP\\t"\n!include "hook.nsh"\nSection\n!insertmacro NSIS_HOOK_PREINSTALL\nSectionEnd\n', encoding="utf-8")
    r = subprocess.run([makensis, "-V2", "t.nsi"], cwd=tmp_path, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_msi_uses_a_major_upgrade_and_also_removes_the_pre_rename_msi():
    assert CONF["bundle"]["windows"]["wix"]["template"] == "wix/main.wxs"
    assert "<MajorUpgrade" in WXS and 'UpgradeCode="{{upgrade_code}}"' in WXS
    old = _upgrade_code("AutoMoto AI")
    assert old == "41549D21-75A1-5084-8492-9941529DB1D4"
    assert re.search(rf'<Upgrade Id="{old}">\s*<UpgradeVersion Minimum="0\.0\.0" IncludeMinimum="yes" OnlyDetect="no"', WXS)
    # the current product keeps one stable UpgradeCode: a new MSI replaces the previous Mewlith MSI
    assert _upgrade_code(CONF["mainBinaryName"]) == "47628C8D-EC91-5817-A892-6AFF9E975FA1"


def test_linux_packages_replace_the_old_package_name():
    deb, rpm = CONF["bundle"]["linux"]["deb"], CONF["bundle"]["linux"]["rpm"]
    assert "automoto-ai" in deb["replaces"] and "automoto-ai" in deb["conflicts"]
    assert "automoto-ai" in rpm["obsoletes"] and "automoto-ai" in rpm["conflicts"]


def test_scripts_stop_and_report_a_leftover_old_engine_and_app():
    ps1 = (ROOT / "scripts/install.ps1").read_text(encoding="utf-8")
    assert 'Stop-ScheduledTask -TaskName "AutoMoto AI"' in ps1
    sh = (ROOT / "scripts/install.sh").read_text(encoding="utf-8")
    assert "AutoMoto AI.app" in sh and "automoto-ai" in sh and "127.0.0.1:8765/api/health" in sh


def test_web_view_cache_folders_are_not_migrated_from_the_old_app():
    src = (ROOT / "apps/desktop/src-tauri/src/migrate.rs").read_text(encoding="utf-8")
    assert "CACHE_DIRS" in src and "Service Worker" in src and "stale_web_caches_are_not_carried_over" in src
