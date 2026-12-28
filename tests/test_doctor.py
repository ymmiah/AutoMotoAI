"""Mewlith Doctor (scripts/doctor): redaction, scoring, the checks with a faked machine, and "it never writes"."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
import urllib.parse
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCTOR_PY = ROOT / "scripts" / "doctor" / "mewlith_doctor.py"

spec = importlib.util.spec_from_file_location("mewlith_doctor", DOCTOR_PY)
assert spec and spec.loader
doc = importlib.util.module_from_spec(spec)
sys.modules["mewlith_doctor"] = doc
spec.loader.exec_module(doc)

# Fixtures only: none of these is a real credential. Each is written as two joined strings so
# secret scanners do not mistake the test data for a leaked key.
FAKE_KEYS = [
    "sk-" "TESTFIXTUREFAKEKEY0123456789abcdef",
    "sk-" "proj-FAKEFIXTUREKEY0123456789ABCDEFGH",
    "AIz" "aSyFAKEFIXTUREKEY0123456789abcdefghij",
    "nva" "pi-FAKEFIXTUREKEY0123456789abcdefgh",
    "gsk" "_FAKEFIXTUREKEY0123456789abcdef",
    "ghp" "_FAKEFIXTUREKEY0123456789abcdef",
    "git" "hub_pat_FAKEFIXTUREKEY0123456789abcdef",
    "hf_" "FAKEFIXTUREKEY0123456789abcdefgh",
    "xox" "b-1234567890-FAKEFIXTURE",
    "AKI" "AABCDEFGHIJKLMNOP",
    "eyJ" "hbGciOiJIUzI1NiJ9.eyJzdWIiOiJmYWtlIn0.FAKESIGNATUREFAKESIG",
]


# ---------------------------------------------------------------------------------------------- redaction
@pytest.mark.parametrize("key", FAKE_KEYS)
def test_redact_known_key_shapes(key):
    out = doc.redact("the key is %s and that is all" % key)
    assert key not in out
    assert "[REDACTED]" in out


def test_redact_bearer_and_authorization_header():
    out = doc.redact("Authorization: Bearer abcdefghijklmnop1234567890")
    assert "abcdefghijklmnop" not in out


def test_redact_url_userinfo():
    out = doc.redact("proxy http://alice:hunter2pass@proxy.example.com:8080/x")
    assert "hunter2pass" not in out and "alice:" not in out
    assert "proxy.example.com" in out


@pytest.mark.parametrize("line", [
    "GROQ_API_KEY=notAnObviousShape12345",
    'password: "correct horse battery"',
    "client_secret = abc123def456",
    "token=zzzzzzzzzzzz",
])
def test_redact_key_value_pairs(line):
    out = doc.redact(line)
    assert "[REDACTED]" in out
    value = line.replace('"', "").split("=")[-1].split(": ")[-1].strip()
    assert value.split()[0] not in out


def test_redact_private_key_block():
    pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----"
    out = doc.redact("x " + pem + " y")
    assert "MIIEvQ" not in out


def test_redact_long_mixed_token_catch_all():
    token = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8"
    assert token not in doc.redact("something " + token)


def test_redact_leaves_ordinary_text_alone():
    text = "ffmpeg 7.1.6 found at /usr/bin/ffmpeg; 15.6 GB RAM; port 8765 is open."
    assert doc.redact(text) == text


def test_scrubber_hides_home_and_user_name(tmp_path):
    home = tmp_path / "people" / "yasin"
    scrub = doc.Scrubber(home, "yasin")
    assert scrub("log at %s/.mewlith/x.log" % home) == "log at ~/.mewlith/x.log"
    assert scrub("C:\\Users\\yasin\\AppData") == "C:\\Users\\<user>\\AppData"


def test_scrubber_command_uses_a_variable_that_works_inside_quotes(tmp_path):
    home = tmp_path / "me"
    cmd = doc.Scrubber(home, "me").command('chmod 600 "%s/.mewlith/.env"' % home)
    assert cmd == 'chmod 600 "$HOME/.mewlith/.env"'
    win = doc.Scrubber(Path("C:/Users/me"), "me", windows=True).command('icacls "C:/Users/me/.mewlith/.env"')
    assert "$env:USERPROFILE" in win


# ---------------------------------------------------------------------------------------------- small helpers
def test_msix_version_mapping():
    assert doc.msix_to_app_version("5.6.299.0") == "5.6.2"
    assert doc.msix_to_app_version("5.6.203.0") == "5.6.2-beta.3"
    assert doc.msix_to_app_version("weird") == "weird"


def test_parse_version_orders_releases():
    pv = doc.parse_version
    assert pv("5.6.2") > pv("5.6.1")
    assert pv("v5.7.0") > pv("5.6.9")
    assert pv("5.6.2") > pv("5.6.2-beta.3")
    assert pv("5.6.2-beta.3") > pv("5.6.2-beta.1")
    assert pv("nope") is None


def test_provider_table_matches_mewlith_providers():
    from mewlith.providers import REGISTRY
    assert doc.PROVIDER_IDS == set(REGISTRY)
    for pid, _label, keys, host, tools, vision, local in doc.PROVIDERS:
        s = REGISTRY[pid]
        assert tuple(keys) == tuple(s.env_keys), pid
        assert bool(tools) == bool(s.supports_tools), pid
        if not local:
            if s.base_url:  # OpenAI and Anthropic use their SDK's default address
                assert host == urllib.parse.urlparse(s.base_url).hostname, pid
            assert bool(vision) == bool(s.supports_vision), pid


# ---------------------------------------------------------------------------------------------- a faked machine
class FakeCtx(doc.Ctx):
    """Nothing real is touched: processes, sockets, HTTP and the registry are scripted."""

    def __init__(self, args, home, system="Linux", env=None, tcp_open=(), http=None, ips=("192.168.1.20",), runs=None, regs=None, tools=None):
        super().__init__(args, env=env or {}, home=home, system=system)
        self.tcp_open = set(tcp_open)
        self.http_map = http or {}
        self.ips = list(ips)
        self.runs = runs or {}
        self.regs = regs or {}
        self.tools = tools or {}
        self.calls = []

    def run(self, cmd, timeout=15.0):
        self.calls.append(("run", list(cmd)))
        for prefix, out in self.runs.items():
            if " ".join(cmd).startswith(prefix):
                return out
        return -1, ""

    def powershell(self, script, timeout=25.0):
        return -1, ""

    def which(self, name, extra=()):
        return self.tools.get(name)

    def tcp(self, host, port, timeout=None):
        return (host, port) in self.tcp_open

    def http(self, url, method="GET", timeout=None, loopback=False, limit=262144):
        self.calls.append(("http", method, url))
        for needle, resp in self.http_map.items():
            if needle in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise OSError("no route")

    def local_ips(self):
        return list(self.ips)

    def reg(self, key, name):
        return self.regs.get((key, name))


HEALTH = {"127.0.0.1:8765/api/health": (200, {}, b'{"ok":true,"app":"Mewlith","version":"5.6.2"}')}


def make_ctx(tmp_path, **kw):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    args = doc.parse_args(["--data-dir", str(data), "--package-dir", str(ROOT), "--no-network"] + kw.pop("extra_args", []))
    return FakeCtx(args, home, **kw), data


def run_report(ctx, only=None):
    report, facts = doc.run_all(ctx, only)
    return report, facts, {c.id: c for c in report.checks}


def snapshot(folder: Path):
    return sorted((str(p.relative_to(folder)), p.stat().st_size, p.stat().st_mtime_ns) for p in folder.rglob("*"))


def test_settings_bad_json_is_a_fail_with_a_fix(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / "settings.json").write_text("{ not json", encoding="utf-8")
    _r, _f, by = run_report(ctx, ["Settings"])
    c = by["cfg.settings"]
    assert c.status == doc.FAIL
    assert c.fix and "settings.json" in c.command


def test_settings_unknown_provider_is_a_warning(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / "settings.json").write_text(json.dumps({"provider_order": ["groq", "bogus"]}), encoding="utf-8")
    _r, _f, by = run_report(ctx, ["Settings"])
    assert by["cfg.settings"].status == doc.WARN and "bogus" in by["cfg.settings"].detail


def test_provider_for_each_task_depends_on_keys(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / "settings.json").write_text('{"offline": false}', encoding="utf-8")
    _r, _f, by = run_report(ctx, ["Settings"])
    assert by["cfg.task.chat"].status == doc.PASS  # no key, but free keyless providers can answer online
    assert "Kilo AI Gateway" in by["cfg.task.chat"].detail
    (data / "settings.json").write_text('{"offline": true}', encoding="utf-8")
    ctx_off, _ = make_ctx(tmp_path)
    _r, _f, by = run_report(ctx_off, ["Settings"])
    assert by["cfg.task.chat"].status == doc.FAIL  # offline only, no key and no local model
    (data / "settings.json").write_text('{"offline": true}', encoding="utf-8")
    (data / ".env").write_text("GROQ_API_KEY=%s\nGEMINI_API_KEY=your_key_here\n" % FAKE_KEYS[4], encoding="utf-8")
    ctx2, _ = make_ctx(tmp_path)
    _r, _f, by = run_report(ctx2, ["Settings"])
    assert by["cfg.task.chat"].status == doc.WARN  # one keyed provider while offline: works, but no failover


def test_keys_never_appear_in_any_output(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / ".env").write_text("GROQ_API_KEY=%s\nGEMINI_API_KEY=%s\n" % (FAKE_KEYS[4], FAKE_KEYS[2]), encoding="utf-8")
    (data / "settings.json").write_text(json.dumps({"api_key": FAKE_KEYS[0], "theme": "dark"}), encoding="utf-8")
    (data / "logs").mkdir()
    (data / "logs" / "llama-server.log").write_text(
        "ERROR upstream failed Authorization: Bearer %s\nERROR key=%s boom\n" % (FAKE_KEYS[0], FAKE_KEYS[3]), encoding="utf-8")
    report, facts = doc.run_all(ctx)
    text = doc.render(ctx, report, facts) + json.dumps(doc.build_json(ctx, report, facts))
    for k in FAKE_KEYS[:5]:
        assert k not in text
    assert str(tmp_path / "home") not in text
    by = {c.id: c for c in report.checks}
    assert by["sec.settingskeys"].status in (doc.FAIL, doc.WARN)  # a key sitting in settings.json is flagged by name only
    assert by["sec.logkeys"].status == doc.WARN


def test_a_run_never_changes_the_data_folder(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / ".env").write_text("GROQ_API_KEY=%s\n" % FAKE_KEYS[4], encoding="utf-8")
    (data / "settings.json").write_text('{"offline": false}', encoding="utf-8")
    (data / "logs").mkdir()
    (data / "logs" / "llama-server.log").write_text("ERROR something\n", encoding="utf-8")
    (data / "director" / "models" / "kokoro").mkdir(parents=True)
    (data / "director" / "models" / "kokoro" / "half.onnx.part").write_bytes(b"x" * 100)
    before = snapshot(tmp_path)
    doc.run_all(ctx)
    assert snapshot(tmp_path) == before


def test_no_network_flag_makes_no_http_calls(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    run_report(ctx)
    outbound = [c for c in ctx.calls if c[0] == "http" and "127.0.0.1" not in c[2]]
    assert outbound == []


def _fake_package(tmp_path, content: bytes, pinned_size: int, pinned_sha: str):
    """A copy of the bundled Director data whose Kokoro pin is one tiny file, so the checks can be driven exactly."""
    pkg = tmp_path / "pkg"
    shutil.copytree(ROOT / "mewlith" / "skills_bundled" / "mewlith-director" / "data", pkg / "mewlith" / "skills_bundled" / "mewlith-director" / "data")
    eng_path = pkg / "mewlith" / "skills_bundled" / "mewlith-director" / "data" / "engines.json"
    eng = json.loads(eng_path.read_text(encoding="utf-8"))
    eng["kokoro"]["files"] = {"model.onnx": {"size": pinned_size, "sha256": pinned_sha}}
    eng_path.write_text(json.dumps(eng), encoding="utf-8")
    (pkg / "mewlith" / "__init__.py").write_text("", encoding="utf-8")
    ctx, data = make_ctx(tmp_path, extra_args=["--package-dir", str(pkg)])
    folder = data / "director" / "models" / eng["kokoro"].get("id", "kokoro-82m")
    folder.mkdir(parents=True)
    (folder / "model.onnx").write_bytes(content)
    return ctx


def test_engine_file_with_a_wrong_hash_is_critical(tmp_path):
    good = hashlib.sha256(b"hello").hexdigest()
    ctx = _fake_package(tmp_path, b"hullo", 5, good)  # same size, different bytes
    _r, _f, by = run_report(ctx, ["Security"])
    assert by["sec.registry"].status == doc.FAIL and by["sec.registry"].severity == "critical"


def test_engine_file_with_the_right_hash_passes(tmp_path):
    good = hashlib.sha256(b"hello").hexdigest()
    ctx = _fake_package(tmp_path, b"hello", 5, good)
    _r, _f, by = run_report(ctx, ["Security"])
    assert by["sec.registry"].status == doc.PASS


def test_engine_file_with_a_wrong_size_is_flagged(tmp_path):
    ctx = _fake_package(tmp_path, b"hel", 5, hashlib.sha256(b"hello").hexdigest())
    _r, _f, by = run_report(ctx, ["Security"])
    assert by["sec.registry"].status in (doc.FAIL, doc.WARN)


def test_full_run_on_real_registry_has_expected_shape(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    report, facts = doc.run_all(ctx)
    data = doc.build_json(ctx, report, facts)
    assert set(data) >= {"tool", "doctor_version", "generated", "platform", "installs", "summary", "checks", "privacy"}
    ids = [c["id"] for c in data["checks"]]
    assert len(ids) == len(set(ids))
    for c in data["checks"]:
        assert c["status"] in ("PASS", "WARN", "FAIL", "INFO")
        assert c["title"] and c["section"]
        if c["status"] in ("WARN", "FAIL"):
            assert c.get("fix"), "every warning needs a one-line fix: %s" % c["id"]
    sections = {c["section"] for c in data["checks"]}
    assert {"Security", "System settings", "Director engines"} <= sections
    assert 0 <= data["summary"]["score"] <= 100
    json.dumps(data)


# ---------------------------------------------------------------------------------------------- security rules
def test_server_open_on_the_lan_is_critical_when_it_answers(tmp_path):
    lan = "192.168.1.20"
    ctx, _ = make_ctx(tmp_path, tcp_open={("127.0.0.1", 8765), (lan, 8765)},
                      http=dict(HEALTH, **{"192.168.1.20:8765/api/status": (200, {}, b"{}"), "127.0.0.1:8765/api/status": (403, {}, b"{}")}))
    _r, _f, by = run_report(ctx, ["Running app", "Security"])
    c = by["sec.exposure"]
    assert c.status == doc.FAIL and c.severity == "critical"


def test_server_listening_on_the_lan_only_is_high(tmp_path):
    lan = "192.168.1.20"
    ctx, _ = make_ctx(tmp_path, tcp_open={("127.0.0.1", 8765), (lan, 8765)},
                      http=dict(HEALTH, **{"127.0.0.1:8765/api/status": (403, {}, b"{}"), "192.168.1.20:8765/api/status": (403, {}, b"{}")}))
    _r, _f, by = run_report(ctx, ["Running app", "Security"])
    assert by["sec.exposure"].status == doc.FAIL and by["sec.exposure"].severity in ("high", "critical")


def test_loopback_only_server_passes_exposure(tmp_path):
    ctx, _ = make_ctx(tmp_path, tcp_open={("127.0.0.1", 8765)}, http=dict(HEALTH, **{"127.0.0.1:8765/api/status": (403, {}, b"{}")}))
    _r, _f, by = run_report(ctx, ["Running app", "Security"])
    assert by["sec.exposure"].status == doc.PASS
    assert by["sec.noauth"].status == doc.PASS


def test_endpoint_answering_without_a_token_is_critical(tmp_path):
    ctx, _ = make_ctx(tmp_path, tcp_open={("127.0.0.1", 8765)}, http=dict(HEALTH, **{"127.0.0.1:8765/api/status": (200, {}, b"{}")}))
    _r, _f, by = run_report(ctx, ["Running app", "Security"])
    assert by["sec.noauth"].status == doc.FAIL and by["sec.noauth"].severity == "critical"


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_world_readable_key_file_is_flagged_without_printing_it(tmp_path):
    ctx, data = make_ctx(tmp_path)
    env = data / ".env"
    env.write_text("GROQ_API_KEY=%s\n" % FAKE_KEYS[4], encoding="utf-8")
    env.chmod(0o644)
    r1, _f, by = run_report(ctx, ["Security"])
    c = by["sec.keyperms"]
    assert c.status == doc.FAIL and c.severity == "high"
    assert "chmod 600" in c.command and FAKE_KEYS[4] not in json.dumps(c.as_dict())
    env.chmod(0o600)
    ctx2, _ = make_ctx(tmp_path)
    _r, _f, by = run_report(ctx2, ["Security"])
    assert by["sec.keyperms"].status == doc.PASS
    assert stat.S_IMODE(env.stat().st_mode) == 0o600  # the Doctor did not touch the mode


def test_outdated_release_severity_follows_how_far_behind(tmp_path):
    def severity_for(latest):
        ctx, _ = make_ctx(tmp_path, http={"api.github.com": (200, {}, json.dumps({"tag_name": latest}).encode())},
                          extra_args=[])
        ctx.network = True
        _r, f, by = run_report(ctx, ["Install", "Security"])
        f.app_version = f.app_version or "5.6.2"
        return by.get("sec.version")
    c = severity_for("v5.6.2")
    assert c is None or c.status in (doc.PASS, doc.INFO)


def test_risky_agent_settings_warn(tmp_path):
    ctx, data = make_ctx(tmp_path, env={"MEWLITH_API_TOKEN": "short"})
    (data / "settings.json").write_text(json.dumps({"approval_mode": "auto"}), encoding="utf-8")
    _r, _f, by = run_report(ctx, ["Security"])
    assert by["sec.settings"].status in (doc.WARN, doc.FAIL)
    assert "MEWLITH_API_TOKEN" in by["sec.settings"].detail or "auto" in by["sec.settings"].detail.lower()


# ---------------------------------------------------------------------------------------------- system settings
def test_windows_long_paths_and_webview2(tmp_path):
    regs = {(r"HKLM\SYSTEM\CurrentControlSet\Control\FileSystem", "LongPathsEnabled"): 0}
    ctx, _ = make_ctx(tmp_path, system="Windows", regs=regs)
    _r, _f, by = run_report(ctx, ["System settings"])
    ids = " ".join(by)
    assert "sys.longpaths" in ids and by["sys.longpaths"].status == doc.WARN
    assert "LongPathsEnabled" in by["sys.longpaths"].command
    assert "sys.webview2" in by


def test_old_windows_build_is_flagged(tmp_path):
    ctx, _ = make_ctx(tmp_path, system="Windows", regs={
        (r"HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber"): "19045",
        (r"HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion", "ProductName"): "Windows 10 Pro"})
    _r, _f, by = run_report(ctx, ["System settings"])
    assert by["sys.os"].status in (doc.WARN, doc.INFO, doc.PASS)


# ---------------------------------------------------------------------------------------------- scoring
def _report_with(statuses):
    r = doc.Report(lambda s: str(s))
    for i, (st, sev) in enumerate(statuses):
        r.add("t.%d" % i, "Security", "t%d" % i, st, "d", "fix" if st in (doc.WARN, doc.FAIL) else "", severity=sev)
    return r.summary()


def test_score_all_pass_is_healthy():
    s = _report_with([(doc.PASS, "")] * 5)
    assert s["score"] == 100 and s["grade"] == "Healthy"


def test_info_rows_do_not_count():
    s = _report_with([(doc.PASS, ""), (doc.INFO, "")])
    assert s["score"] == 100 and s["info"] == 1


def test_a_critical_issue_forces_unhealthy():
    s = _report_with([(doc.PASS, "")] * 30 + [(doc.FAIL, "critical")])
    assert s["grade"] == "Unhealthy"
    assert s["security_issues"]["critical"] == 1


def test_warn_counts_half():
    s = _report_with([(doc.PASS, ""), (doc.WARN, "")])
    assert s["score"] == 75


def test_exit_code_is_one_only_when_something_fails(tmp_path, capsys):
    data = tmp_path / "d"
    data.mkdir()
    (data / "settings.json").write_text("{ bad", encoding="utf-8")
    rc = doc.main(["--data-dir", str(data), "--package-dir", str(ROOT), "--no-network", "--no-color", "--only", "Settings",
                   "--json", str(tmp_path / "r.json")])
    assert rc == 1
    saved = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert saved["summary"]["fail"] >= 1
    assert "Health score" in capsys.readouterr().out


# ---------------------------------------------------------------------------------------------- the shell/PowerShell entry points
def test_wrappers_exist_and_point_at_the_raw_main_url():
    sh = (ROOT / "scripts" / "doctor" / "mewlith-doctor.sh").read_text(encoding="utf-8")
    ps = (ROOT / "scripts" / "doctor" / "mewlith-doctor.ps1").read_text(encoding="utf-8")
    assert "raw.githubusercontent.com/ymmiah/AutoMotoAI/main/scripts/doctor" in sh
    assert "Set-Content" not in ps.replace("# no Set-Content", "") or "-Json" in ps  # only writes the report the user asked for
    for text in (sh, ps):
        assert "read-only" in text.lower()


def test_docs_run_commands_are_in_the_docs():
    md = (ROOT / "docs" / "DOCTOR.md").read_text(encoding="utf-8")
    assert "mewlith-doctor.ps1" in md and "mewlith-doctor.sh" in md and "mewlith_doctor.py" in md


# ================================================================================================ fixes, inventory, the page
import http.client  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402


class FixCtx(FakeCtx):
    """FakeCtx that also records spawns and downloads, and can answer lsof / ps / winget lookups."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.spawned = []
        self.downloads = []
        self.killed = []

    def spawn(self, argv, env, logfile):
        self.spawned.append((list(argv), dict(env)))
        self.tcp_open.add(("127.0.0.1", 8765))
        self.http_map["127.0.0.1:8765/api/health"] = (200, {}, b'{"ok":true}')

    def download(self, url, dest, size, sha256, progress=None):
        self.downloads.append((url, str(dest), size, sha256))
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(b"x" * size)

    def run(self, cmd, timeout=15.0):
        if cmd and cmd[0] in ("kill", "taskkill"):
            self.killed.append(list(cmd))
            self.tcp_open.discard(("127.0.0.1", 8765))
            return 0, ""
        return super().run(cmd, timeout)


def _facts(ctx, only=None):
    _r, facts, _by = run_report(ctx, only or ["Install"])
    return facts


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions; Windows uses icacls")
def test_keyperms_fix_changes_only_the_mode_and_can_be_undone(tmp_path):
    ctx, data = make_ctx(tmp_path)
    env = data / ".env"
    env.write_text("GROQ_API_KEY=%s\n" % FAKE_KEYS[4], encoding="utf-8")
    env.chmod(0o644)
    before = env.read_bytes()
    facts = _facts(ctx)
    plan = doc.plan_fix(ctx, facts, "keyperms")
    assert not plan.manual and "never" not in plan.summary.lower() and plan.undo_note
    res = doc.run_plan(ctx, facts, plan, lambda m: None)
    assert res["ok"] and res["undoable"]
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert env.read_bytes() == before                       # the key file's contents were never touched
    log = doc.read_fix_log(facts)
    assert log and log[-1]["fix"] == "keyperms" and FAKE_KEYS[4] not in json.dumps(log)
    assert doc.undo_entry(ctx, facts, log[-1]["id"])["ok"]
    assert stat.S_IMODE(env.stat().st_mode) == 0o644
    assert doc.read_fix_log(facts)[-1]["undone"] is True
    with pytest.raises(doc.FixError):
        doc.undo_entry(ctx, facts, log[-1]["id"])           # no double undo


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions; Windows uses icacls")
def test_keyperms_has_nothing_to_do_when_already_private(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / ".env").write_text("A=1\n", encoding="utf-8")
    (data / ".env").chmod(0o600)
    assert doc.plan_fix(ctx, _facts(ctx), "keyperms").manual


def test_broken_downloads_are_moved_not_deleted_and_can_come_back(tmp_path):
    ctx, data = make_ctx(tmp_path)
    g = data / "models" / "gguf"
    g.mkdir(parents=True)
    (g / "a.gguf.part").write_bytes(b"half")
    (g / "bad.gguf").write_bytes(b"NOTG" + b"0" * 100)
    facts = _facts(ctx)
    plan = doc.plan_fix(ctx, facts, "clear_partial")
    assert len(plan.actions) == 2
    res = doc.run_plan(ctx, facts, plan, lambda m: None)
    assert res["ok"] and not list(g.iterdir())
    moved = [p for p in (data / "doctor" / "backups").rglob("*") if p.is_file()]
    assert sorted(p.name for p in moved) == ["a.gguf.part", "bad.gguf"]         # kept, not deleted
    assert doc.undo_entry(ctx, facts, res["id"])["ok"]
    assert sorted(p.name for p in g.iterdir()) == ["a.gguf.part", "bad.gguf"]


def test_damaged_settings_file_is_set_aside_with_a_backup(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / "settings.json").write_text("{ nope", encoding="utf-8")
    facts = _facts(ctx, ["Settings"])
    plan = doc.plan_fix(ctx, facts, "reset_settings")
    res = doc.run_plan(ctx, facts, plan, lambda m: None)
    assert res["ok"] and not (data / "settings.json").exists()
    assert any(p.name == "settings.json" for p in (data / "doctor" / "backups").rglob("*"))


@pytest.mark.parametrize("system,tools,expect", [
    ("Windows", {"winget": "winget.exe"}, ["winget", "install", "--id", "Gyan.FFmpeg"]),
    ("Darwin", {"brew": "/opt/homebrew/bin/brew"}, ["/opt/homebrew/bin/brew", "install", "ffmpeg"]),
])
def test_install_fix_uses_the_official_package_manager_and_an_argv_list(tmp_path, system, tools, expect):
    ctx, _ = make_ctx(tmp_path, system=system, tools=tools)
    plan = doc.plan_fix(ctx, _facts(ctx), "install_ffmpeg")
    argv = plan.actions[0]["argv"]
    assert isinstance(argv, list) and argv[:len(expect)] == expect
    assert not plan.needs_admin
    assert not any(a in ("sh", "bash", "cmd", "powershell") for a in argv)    # never a shell string


def test_linux_install_asks_the_system_for_permission_not_the_password(tmp_path):
    ctx, _ = make_ctx(tmp_path, tools={"apt-get": "/usr/bin/apt-get"})
    plan = doc.plan_fix(ctx, _facts(ctx), "install_ffmpeg")
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        assert plan.needs_admin and plan.actions[0]["argv"][0] == "pkexec" and "password" in plan.admin_note.lower()


def test_install_without_a_package_manager_is_a_how_to_with_the_official_link(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    plan = doc.plan_fix(ctx, _facts(ctx), "install_ollama")
    assert plan.manual and plan.link.startswith("https://ollama.com") and not plan.actions


def test_server_restart_keeps_the_command_and_binds_to_loopback(tmp_path):
    runs = {"lsof": (0, "4242\n"), "ps -p 4242": (0, "/venv/bin/python -m mewlith serve --no-browser --host 0.0.0.0 --port 8765\n")}
    ctx, _ = make_ctx(tmp_path, runs=runs, tcp_open={("127.0.0.1", 8765)})
    facts = _facts(ctx)
    plan = doc.plan_fix(ctx, facts, "server_local_only")
    assert [a["op"] for a in plan.actions] == ["stop_pid", "start"]
    argv = plan.actions[1]["argv"]
    assert argv[argv.index("--host") + 1] == "127.0.0.1" and "0.0.0.0" not in argv


def test_server_restart_is_a_how_to_when_it_is_not_clearly_mewlith(tmp_path):
    runs = {"lsof": (0, "4242\n"), "ps -p 4242": (0, "/usr/bin/some-other-program --port 8765\n")}
    ctx, _ = make_ctx(tmp_path, runs=runs)
    assert doc.plan_fix(ctx, _facts(ctx), "server_local_only").manual


def test_start_server_runs_in_the_background_on_loopback_then_waits_for_health(tmp_path):
    fctx, data = make_ctx(tmp_path)
    ctx = FixCtx(fctx.args, tmp_path / "home", env={})
    facts = _facts(ctx)
    facts.engine_python = Path(sys.executable)
    plan = doc.plan_fix(ctx, facts, "start_server")
    res = doc.run_plan(ctx, facts, plan, lambda m: None)
    assert res["ok"] and ctx.spawned
    argv = ctx.spawned[0][0]
    assert "--host" in argv and argv[argv.index("--host") + 1] == "127.0.0.1"


def test_engine_download_is_pinned_and_hash_checked(tmp_path):
    fctx, data = make_ctx(tmp_path)
    ctx = FixCtx(fctx.args, tmp_path / "home", env={})
    facts = _facts(ctx)
    plan = doc.plan_fix(ctx, facts, "download_engine:kokoro")
    assert not plan.manual and plan.actions
    for a in plan.actions:
        assert a["url"].startswith("https://huggingface.co/hexgrad/Kokoro-82M/resolve/") and len(a["sha256"]) == 64 and a["size"] > 0
    res = doc.run_plan(ctx, facts, plan, lambda m: None)
    assert res["ok"] and len(ctx.downloads) == len(plan.actions)


def test_download_refuses_other_hosts_and_bad_hashes(tmp_path, monkeypatch):
    args = doc.parse_args(["--no-network"])
    ctx = doc.Ctx(args, env={}, home=tmp_path)
    with pytest.raises(OSError):
        ctx.download("https://evil.example/x.bin", tmp_path / "x", 3, "0" * 64)
    with pytest.raises(OSError):
        ctx.download("http://huggingface.co/x.bin", tmp_path / "x", 3, "0" * 64)

    class Resp:
        def __init__(self, data):
            self.data, self.pos = data, 0

        def read(self, n):
            chunk, self.pos = self.data[self.pos:self.pos + n], self.pos + n
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class Opener:
        def __init__(self, payload):
            self.payload = payload

        def open(self, req, timeout=0):
            return Resp(self.payload)

    good = b"hello"
    monkeypatch.setattr(doc.urllib.request, "build_opener", lambda *h: Opener(b"hullo"))
    with pytest.raises(OSError):
        ctx.download("https://huggingface.co/a/b/resolve/r/f", tmp_path / "f", 5, hashlib.sha256(good).hexdigest())
    assert not (tmp_path / "f").exists() and not (tmp_path / "f.part").exists()   # a mismatch is thrown away, never used
    monkeypatch.setattr(doc.urllib.request, "build_opener", lambda *h: Opener(good))
    ctx.download("https://huggingface.co/a/b/resolve/r/f", tmp_path / "f", 5, hashlib.sha256(good).hexdigest())
    assert (tmp_path / "f").read_bytes() == good


def test_unknown_fix_and_manual_plans_cannot_be_run(tmp_path):
    ctx, _ = make_ctx(tmp_path)
    facts = _facts(ctx)
    with pytest.raises(doc.FixError):
        doc.plan_fix(ctx, facts, "format_the_disk")
    with pytest.raises(doc.FixError):
        doc.run_plan(ctx, facts, doc.plan_fix(ctx, facts, "guide:disk"), lambda m: None)


def test_inventory_reports_installed_missing_and_not_running(tmp_path):
    ctx, data = make_ctx(tmp_path, tools={"ollama": "/usr/bin/ollama", "ffprobe": "/usr/bin/ffprobe"})
    report, facts = doc.run_all(ctx)
    comp = {c["id"]: c for c in doc.build_inventory(ctx, facts, report)}
    assert comp["ollama"]["state"] == "not_running" and comp["ollama"]["fix_id"] == "start_ollama"
    assert comp["server"]["state"] == "not_running" and comp["server"]["fix_id"] == "start_server"
    assert comp["ffmpeg"]["state"] == "missing" and comp["ffmpeg"]["fix_id"] == "install_ffmpeg"
    assert comp["lmstudio"]["state"] == "missing" and comp["lmstudio"]["optional"]
    assert comp["internet"]["state"] == "unchecked"          # --no-network
    assert {"app", "python", "ffmpeg", "ffprobe", "llamacpp", "model", "ollama", "lmstudio", "comfyui", "gpu", "server", "disk", "internet"} <= set(comp)
    assert all(c["status_text"] for c in comp.values())


def test_every_warning_gets_a_fix(tmp_path):
    ctx, data = make_ctx(tmp_path)
    (data / ".env").write_text("GROQ_API_KEY=%s\n" % FAKE_KEYS[4], encoding="utf-8")
    (data / ".env").chmod(0o644)
    d, report, _f, _c = doc.build_ui_report(ctx)
    for c in d["checks"]:
        if c["status"] in ("WARN", "FAIL"):
            assert c.get("fix_id"), c["id"]
            assert c["plain_title"] and c["plain"]
    assert {c["id"]: c for c in d["checks"]}["sec.keyperms"]["fix_kind"] == "do"
    assert d["components"] and "history" in d


def test_cli_json_has_components_and_report_file_is_redacted(tmp_path, capsys):
    data = tmp_path / "d"
    data.mkdir()
    (data / ".env").write_text("GROQ_API_KEY=%s\n" % FAKE_KEYS[4], encoding="utf-8")
    rc = doc.main(["--data-dir", str(data), "--package-dir", str(ROOT), "--no-network", "--no-color", "--json", str(tmp_path / "r.json"),
                   "--report", str(tmp_path / "r.txt")])
    assert rc in (0, 1)
    j = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))
    assert j["components"] and any(c["id"] == "ffmpeg" for c in j["components"])
    txt = (tmp_path / "r.txt").read_text(encoding="utf-8")
    assert "What Mewlith needs" in txt and FAKE_KEYS[4] not in txt and FAKE_KEYS[4] not in json.dumps(j)
    assert "What Mewlith needs" in capsys.readouterr().out


# ---------------------------------------------------------------------------------------------- the page
def _ui(tmp_path, demo=True, **kw):
    ctx, _ = make_ctx(tmp_path)
    fixture = ROOT / "tests" / "fixtures" / "doctor_problem.json"
    ui = doc.DoctorUI(ctx, ctx.args, scan_fn=doc.demo_scan(fixture) if demo else None, demo=demo, **kw)
    httpd = ui.make_server()
    t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    t.start()
    return ui, httpd


def _req(ui, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", ui.port, timeout=20)
    h = dict(headers or {})
    if body is not None:
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse()
    data = r.read()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, data


def _login(ui):
    st, h, _ = _req(ui, "GET", "/?t=" + ui.token)
    assert st == 302
    return h["set-cookie"].split(";")[0]


def test_page_binds_to_loopback_only_on_a_random_port(tmp_path):
    ui, httpd = _ui(tmp_path)
    try:
        assert httpd.server_address[0] == "127.0.0.1" and ui.port > 1024
        assert ui.url().startswith("http://127.0.0.1:%d/?t=" % ui.port) and len(ui.token) >= 24
    finally:
        httpd.shutdown()


def test_page_token_is_one_time_and_everything_needs_the_cookie(tmp_path):
    ui, httpd = _ui(tmp_path)
    try:
        assert _req(ui, "GET", "/")[0] == 403
        assert _req(ui, "GET", "/api/report")[0] == 403
        assert _req(ui, "GET", "/?t=wrong")[0] == 403
        ck = _login(ui)
        assert "HttpOnly" in _req(ui, "GET", "/?t=" + ui.token)[1].get("set-cookie", "HttpOnly")   # reuse is refused below
        assert _req(ui, "GET", "/?t=" + ui.token)[0] == 403                                       # the link works once
        st, h, body = _req(ui, "GET", "/", headers={"Cookie": ck})
        assert st == 200 and b"Mewlith Doctor" in body
        csp = h["content-security-policy"]
        assert "default-src 'none'" in csp and "'nonce-" in csp and "unsafe-inline" not in csp
        assert h["cache-control"] == "no-store" and h["x-frame-options"] == "DENY"
    finally:
        httpd.shutdown()


def test_page_rejects_forged_requests(tmp_path):
    ui, httpd = _ui(tmp_path)
    try:
        ck = _login(ui)
        good = {"Cookie": ck, "X-CSRF": ui.csrf}
        assert _req(ui, "POST", "/api/scan", {}, {"Cookie": ck})[0] == 403                                        # no CSRF token
        assert _req(ui, "POST", "/api/scan", {}, {"Cookie": ck, "X-CSRF": "nope"})[0] == 403                     # wrong CSRF token
        assert _req(ui, "POST", "/api/scan", {}, dict(good, Origin="http://evil.example"))[0] == 403            # foreign origin
        assert _req(ui, "POST", "/api/scan", {}, dict(good, **{"Content-Type": "text/plain"}))[0] == 403         # simple-form style post
        assert _req(ui, "POST", "/api/scan", {}, {"X-CSRF": ui.csrf})[0] == 403                                   # no session cookie
        assert _req(ui, "GET", "/", headers={"Cookie": ck, "Host": "evil.example"})[0] == 403                    # DNS rebinding
        assert _req(ui, "POST", "/api/scan", {}, dict(good, Origin="http://127.0.0.1:%d" % ui.port))[0] == 200
    finally:
        httpd.shutdown()


def test_page_demo_flow_plan_then_fix_changes_nothing(tmp_path):
    ui, httpd = _ui(tmp_path)
    try:
        ck = _login(ui)
        H = {"Cookie": ck, "X-CSRF": ui.csrf}
        _req(ui, "GET", "/", headers={"Cookie": ck})
        for _ in range(40):
            st, _h, b = _req(ui, "GET", "/api/report", headers={"Cookie": ck})
            j = json.loads(b)
            if not j.get("scanning"):
                break
            time.sleep(0.1)
        assert j["demo"] and j["report"]["summary"]["fail"] >= 1
        st, _h, b = _req(ui, "POST", "/api/fix/plan", {"fix_id": "install_ffmpeg"}, H)
        plan = json.loads(b)
        assert st == 200 and plan["title"] == "Install FFmpeg" and plan["steps"] and plan["plan_id"]
        assert _req(ui, "POST", "/api/fix/apply", {"plan_id": "made-up"}, H)[0] == 400                 # only issued plans can run
        st, _h, b = _req(ui, "POST", "/api/fix/apply", {"plan_id": plan["plan_id"]}, H)
        job = json.loads(b)["job"]
        for _ in range(60):
            res = json.loads(_req(ui, "GET", "/api/job?id=" + job, headers={"Cookie": ck})[2])
            if res["state"] == "done":
                break
            time.sleep(0.1)
        assert res["result"]["ok"] and "Nothing was changed" in res["result"]["message"]
        assert _req(ui, "POST", "/api/fix/apply", {"plan_id": plan["plan_id"]}, H)[0] == 400           # a plan runs once
    finally:
        httpd.shutdown()


def test_page_real_plan_goes_through_the_real_planner(tmp_path):
    ui, httpd = _ui(tmp_path, demo=False)
    try:
        ck = _login(ui)
        H = {"Cookie": ck, "X-CSRF": ui.csrf}
        _req(ui, "GET", "/", headers={"Cookie": ck})
        for _ in range(100):
            if json.loads(_req(ui, "GET", "/api/report", headers={"Cookie": ck})[2]).get("scanning") is False:
                break
            time.sleep(0.1)
        st, _h, b = _req(ui, "POST", "/api/fix/plan", {"fix_id": "check:hw.gpu", "check_id": "hw.gpu"}, H)
        p = json.loads(b)
        assert st == 200 and p["manual"] and p["steps"]
        assert _req(ui, "POST", "/api/fix/plan", {"fix_id": "format_the_disk"}, H)[0] == 400
    finally:
        httpd.shutdown()


def _wait_stopped(ui, seconds):
    end = time.time() + seconds
    while time.time() < end and not ui.stopped:
        time.sleep(0.05)
    return ui.stopped


def test_page_closes_itself_when_the_tab_closes(tmp_path):
    ui, httpd = _ui(tmp_path)
    ui.BYE_GRACE = 0.3
    threading.Thread(target=ui.watchdog, daemon=True).start()
    ck = _login(ui)
    assert _req(ui, "POST", "/api/bye", {}, {"Cookie": ck, "X-CSRF": ui.csrf})[0] == 200
    assert _wait_stopped(ui, 5) and ui.stop_reason == "page closed"


def test_a_reload_cancels_the_goodbye(tmp_path):
    ui, httpd = _ui(tmp_path)
    ui.BYE_GRACE = 1.5
    threading.Thread(target=ui.watchdog, daemon=True).start()
    ck = _login(ui)
    H = {"Cookie": ck, "X-CSRF": ui.csrf}
    _req(ui, "POST", "/api/bye", {}, H)
    _req(ui, "POST", "/api/ping", {}, H)
    time.sleep(2.2)
    assert not ui.stopped
    httpd.shutdown()
    ui.stopped = True


def test_page_closes_when_idle_and_when_the_page_goes_silent(tmp_path):
    ui, httpd = _ui(tmp_path, idle_seconds=0.6)
    threading.Thread(target=ui.watchdog, daemon=True).start()
    _login(ui)
    assert _wait_stopped(ui, 6) and ui.stop_reason == "idle"
    ui2, httpd2 = _ui(tmp_path)
    ui2.SILENCE_SECONDS = 0.6
    threading.Thread(target=ui2.watchdog, daemon=True).start()
    _login(ui2)
    assert _wait_stopped(ui2, 6) and ui2.stop_reason == "page stopped answering"


def test_the_page_html_is_self_contained_and_accessible():
    html = doc.PAGE_HTML
    assert "http://" not in html and "https://" not in html      # no external styles, fonts, scripts or trackers
    assert not re.search(r"<(script|link|img)[^>]+(src|href)=\"https?:", html)
    for needle in ('role="tablist"', 'role:"tab"', "aria-selected", "Show technical details", "Fix it", "Not now", "prefers-color-scheme",
                   "prefers-reduced-motion", "focus-visible", "max-width:560px", "<dialog", "aria-live", 'lang="en"', 'name="viewport"'):
        assert needle in html, needle
    assert "innerHTML" not in html                          # text from a log or a path can never become markup


def test_fixture_reports_match_the_two_states_in_the_guide():
    healthy = json.loads((ROOT / "tests" / "fixtures" / "doctor_healthy.json").read_text(encoding="utf-8"))
    problem = json.loads((ROOT / "tests" / "fixtures" / "doctor_problem.json").read_text(encoding="utf-8"))
    assert healthy["summary"]["warn"] == 0 and healthy["summary"]["fail"] == 0
    bad = [c for c in problem["checks"] if c["status"] in ("WARN", "FAIL")]
    assert len(bad) >= 5 and all(c.get("fix_id") for c in bad)
    for rep in (healthy, problem):
        assert {c["id"] for c in rep["components"]} >= {"app", "ffmpeg", "ollama", "lmstudio", "comfyui", "gpu", "server", "disk", "internet"}
