"""AutoMoto -> Mewlith rename: existing installs keep their settings, data, sign-ins and scripts."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from mewlith import brand, git_auth, legacy

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- environment variables
def test_old_env_var_counts_under_its_new_name():
    env = {"AUTOMOTO_MODE": "multiuser", "AUTOMOTO_PORT": "9000", "MEWLITH_PORT": "8765", "OTHER": "x"}
    filled = legacy.alias_env(env)
    assert env["MEWLITH_MODE"] == "multiuser"
    assert env["MEWLITH_PORT"] == "8765", "the new name wins when both are set"
    assert filled == ["MEWLITH_MODE"]
    assert "MEWLITH_OTHER" not in env


def test_alias_keeps_the_env_file_source_so_project_env_files_stay_untrusted():
    env = {"AUTOMOTO_GITLAB_CLIENT_ID": "abc"}
    sources = {"AUTOMOTO_GITLAB_CLIENT_ID": ("/repo/.env", "abc")}
    legacy.alias_env(env, sources)
    assert sources["MEWLITH_GITLAB_CLIENT_ID"] == ("/repo/.env", "abc")


def test_old_brand_env_var_still_renames_the_product(monkeypatch):
    monkeypatch.delenv("MEWLITH_BRAND_NAME", raising=False)
    monkeypatch.setenv("AUTOMOTO_BRAND_NAME", "Nova")
    legacy.alias_env()
    assert brand.name() == "Nova"
    monkeypatch.delenv("MEWLITH_BRAND_NAME")


def test_agent_keeps_its_name_and_the_product_is_mewlith(monkeypatch):
    for k in ("MEWLITH_BRAND_NAME", "MEWLITH_BRAND_SHORT"):
        monkeypatch.delenv(k, raising=False)
    assert brand.name() == "Mewlith"
    assert brand.AGENT_NAME == "AutoMoto"
    assert brand.agent() == brand.short() == "AutoMoto"


# ---------------------------------------------------------------- data folder
def _old_tree(tmp_path: Path) -> Path:
    old = tmp_path / ".automoto"
    (old / "workspace" / "artifacts").mkdir(parents=True)
    (old / ".env").write_text("NVIDIA_API_KEY=nvapi-test\n", "utf-8")
    (old / "memory.db").write_bytes(b"SQLite format 3\0")
    (old / "workspace" / "artifacts" / "report.docx").write_bytes(b"PK")
    return old


def test_data_folder_is_copied_once_and_the_old_one_is_kept(tmp_path):
    old, new = _old_tree(tmp_path), tmp_path / ".mewlith"
    assert legacy.migrate_data_dir(old, new) == new
    assert (new / ".env").read_text("utf-8").startswith("NVIDIA_API_KEY=")
    assert (new / "memory.db").read_bytes().startswith(b"SQLite")
    assert (new / "workspace" / "artifacts" / "report.docx").is_file()
    assert (old / "memory.db").is_file(), "copied, not moved"
    assert (old / legacy.MIGRATED_NOTE).is_file()
    assert not list(tmp_path.glob(".mewlith.migrating-*")), "no staging folder left behind"
    # second start: nothing is copied over the (now newer) data
    (new / "memory.db").write_bytes(b"SQLite format 3\0newer")
    (old / "memory.db").write_bytes(b"SQLite format 3\0older")
    assert legacy.migrate_data_dir(old, new) == new
    assert (new / "memory.db").read_bytes().endswith(b"newer")


def test_no_old_folder_means_a_fresh_mewlith_folder(tmp_path):
    assert legacy.migrate_data_dir(tmp_path / ".automoto", tmp_path / ".mewlith") == tmp_path / ".mewlith"
    assert not (tmp_path / ".mewlith").exists()  # home.base() creates it


def test_a_failed_copy_keeps_using_the_old_folder(tmp_path, monkeypatch):
    old, new = _old_tree(tmp_path), tmp_path / ".mewlith"

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(legacy.shutil, "copytree", boom)
    assert legacy.migrate_data_dir(old, new) == old
    assert not new.exists()
    assert not list(tmp_path.glob(".mewlith.migrating-*"))


def test_home_base_migrates_the_default_folder(tmp_path, monkeypatch):
    from mewlith import home

    _old_tree(tmp_path)
    monkeypatch.delenv("MEWLITH_DATA_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert home.base() == tmp_path / ".mewlith"
    assert (tmp_path / ".mewlith" / "memory.db").is_file()


def test_old_env_file_is_still_read_before_the_folder_is_copied(tmp_path, monkeypatch):
    from mewlith import config

    _old_tree(tmp_path)
    monkeypatch.delenv("MEWLITH_DATA_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert config._data_env_file() == str((tmp_path / ".automoto" / ".env").resolve())
    (tmp_path / ".mewlith").mkdir()
    assert config._data_env_file() == str((tmp_path / ".mewlith" / ".env").resolve())


def test_the_old_data_folder_stays_protected_from_the_agent():
    from mewlith import policy

    for cmd in ("cat ~/.automoto/.env", "cat ~/.mewlith/.env"):
        assert policy.classify("run_shell", "risky", {"command": cmd})[0] == "blocked", cmd


# ---------------------------------------------------------------- OS keychain
class FakeKeychain:
    label = "test keychain"

    def __init__(self, fail_set: bool = False):
        self.items: dict[tuple[str, str], str] = {}
        self.fail_set = fail_set

    def get_password(self, service, key):
        return self.items.get((service, key))

    def set_password(self, service, key, value):
        if self.fail_set:
            raise RuntimeError("locked")
        self.items[(service, key)] = value

    def delete_password(self, service, key):
        self.items.pop((service, key), None)


def _old_token(kr: FakeKeychain) -> str:
    key = git_auth._entry("github", "github.com")
    kr.items[("AutoMoto AI Git", key)] = json.dumps({"token": "github_pat_old"})
    return key


def test_keychain_token_saved_before_the_rename_is_migrated(monkeypatch):
    kr = FakeKeychain()
    monkeypatch.setattr(git_auth, "_backend_override", kr)
    key = _old_token(kr)
    rec = git_auth._vault_get("github", "github.com")
    assert rec and rec["token"] == "github_pat_old"
    assert kr.items[(git_auth.KEYRING_SERVICE, key)] == json.dumps({"token": "github_pat_old"})
    assert ("AutoMoto AI Git", key) not in kr.items, "old entry removed only after the new one reads back"


def test_keychain_old_entry_is_kept_if_the_new_write_fails(monkeypatch):
    kr = FakeKeychain(fail_set=True)
    monkeypatch.setattr(git_auth, "_backend_override", kr)
    key = _old_token(kr)
    rec = git_auth._vault_get("github", "github.com")
    assert rec and rec["token"] == "github_pat_old", "still signed in"
    assert ("AutoMoto AI Git", key) in kr.items
    assert (git_auth.KEYRING_SERVICE, key) not in kr.items


def test_signing_out_removes_the_old_keychain_entry_too(monkeypatch):
    kr = FakeKeychain()
    monkeypatch.setattr(git_auth, "_backend_override", kr)
    key = _old_token(kr)
    git_auth._vault_delete("github", "github.com")
    assert ("AutoMoto AI Git", key) not in kr.items


# ---------------------------------------------------------------- local API: old header and cookies
def test_server_accepts_the_old_token_header():
    from fastapi.testclient import TestClient

    from mewlith import server

    c = TestClient(server.app)
    assert c.get("/api/status", headers={"X-AutoMoto-Token": "wrong"}).status_code in (401, 403)
    ok = c.get("/api/status", headers={"X-AutoMoto-Token": server.SESSION_TOKEN})
    assert ok.status_code == 200
    assert c.get("/api/status", headers={"X-Mewlith-Token": server.SESSION_TOKEN}).status_code == 200


def test_hosted_reads_the_old_sign_in_cookie():
    from starlette.requests import Request

    from mewlith import hosted

    scope = {"type": "http", "headers": [(b"cookie", b"automoto_user=abc")], "method": "GET", "path": "/"}
    assert hosted._session_cookie(Request(scope)) == "abc"
    scope["headers"] = [(b"cookie", b"automoto_user=old; mewlith_user=new")]
    assert hosted._session_cookie(Request(scope)) == "new"


def test_old_token_header_is_redacted_in_network_logs():
    from mewlith import netguard

    assert "x-automoto-token" in netguard.SENSITIVE_HEADERS


# ---------------------------------------------------------------- `import automoto` and the old command
def test_compat_shim_aliases_old_imports_to_the_same_modules():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        sys.modules.pop("automoto", None)
        old = importlib.import_module("automoto")
    assert any(issubclass(x.category, DeprecationWarning) for x in w)
    import mewlith
    import mewlith.brand
    from automoto import brand as old_brand
    from automoto.config import env as old_env

    assert old.__version__ == mewlith.__version__
    assert old_brand is mewlith.brand, "same module object, so state is shared"
    from mewlith.config import env

    assert old_env is env
    assert importlib.import_module("automoto.git_auth") is git_auth
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("automoto.no_such_module")


def test_python_dash_m_automoto_still_runs():
    r = subprocess.run([sys.executable, "-W", "ignore", "-m", "automoto", "--version"], cwd=ROOT,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert "is now 'mewlith'" in r.stderr


def test_pyproject_keeps_the_old_command_and_ships_the_shim():
    text = (ROOT / "pyproject.toml").read_text("utf-8")
    assert 'name = "mewlith"' in text
    assert 'mewlith = "mewlith.cli:main"' in text
    assert 'automoto = "automoto.__main__:legacy_main"' in text
    assert '"automoto"' in text.split("[tool.setuptools.packages.find]")[1].split("\n")[1]


# ---------------------------------------------------------------- desktop / VS Code / web
def test_desktop_app_migrates_its_folders_and_saved_sign_in():
    src = ROOT / "apps" / "desktop" / "src-tauri" / "src"
    conf = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text("utf-8"))
    assert conf["identifier"] == "com.ymmiah.mewlith"
    mig = (src / "migrate.rs").read_text("utf-8")
    assert 'OLD_IDENTIFIER: &str = "com.ymmiah.automoto"' in mig
    assert "migrate::migrate_app_dirs(app.handle())" in (src / "main.rs").read_text("utf-8")
    acct = (src / "account.rs").read_text("utf-8")
    assert 'LEGACY_KEYRING_SERVICE: &str = "AutoMoto AI"' in acct and "migrate_token" in acct


def test_vscode_extension_keeps_old_settings_and_commands():
    vs = ROOT / "apps" / "vscode"
    pkg = json.loads((vs / "package.json").read_text("utf-8"))
    assert pkg["name"] == "mewlith"
    assert all(c["command"].startswith("mewlith.") for c in pkg["contributes"]["commands"])
    ext = (vs / "src" / "extension.ts").read_text("utf-8")
    assert "LEGACY_SETTINGS_SECTION" in ext and "pickSetting" in ext
    assert 'LEGACY_SETTINGS_SECTION = "automoto"' in (vs / "src" / "brand.ts").read_text("utf-8")


def test_web_ui_copies_old_saved_preferences():
    boot = (ROOT / "mewlith" / "web" / "static" / "theme-boot.js").read_text("utf-8")
    assert "/^automoto[._]/" in boot and '"mewlith" + k.slice(8)' in boot


def test_msix_store_identity_is_unchanged():
    msix = (ROOT / "packaging" / "msstore" / "msix.py").read_text("utf-8")
    assert '"ymmiah.AutoMotoAIBeta-placeholder"' in msix
    assert 'APP_ID = "AutoMotoAI"' in msix
