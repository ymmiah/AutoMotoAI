"""Mewlith Review v3 in Developer Studio: deterministic core first, any model
adviser-only through router.ask_turn, diff/codebase providers confined to the
existing trust roots, panel beside pulls. No model, no network in tests."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import developer_mewreview as mewreview
from mewlith import developer_pulls as pulls
from mewlith import router as provider_router
from mewlith import sandbox, server
from mewlith.toolcalls import Turn
from tests.gitutil import run_git

AUTH = {"X-Mewlith-Token": server.SESSION_TOKEN}
API = "/api/developer/studio/mewreview"
STATIC = Path(__file__).resolve().parent.parent / "mewlith" / "web" / "static"
DIFF = ("diff --git a/app/auth.py b/app/auth.py\n@@ -1 +1,2 @@\n"
        " def require_auth(req):\n+eval(req)\n"
        "diff --git a/tests/test_auth.py b/tests/test_auth.py\n@@ -1 +1,2 @@\n"
        " def test_auth():\n+    assert require_auth(None)\n")
CLEAN = DIFF.replace("eval(req)", "check(req)")
ADVISER_JSON = json.dumps({"findings": [
    {"rule": "maybe-race", "severity": "critical", "file": "app/auth.py",
     "line": 2, "evidence": "shared state", "fix": "lock it", "retest": "stress test"}]})


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path / "workspace"))
    monkeypatch.setenv("MEWLITH_RATE_LIMIT", "10000")
    mewreview._FIX_LOOPS.clear()
    return TestClient(server.app)


def _project(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_WORKSPACE", str(tmp_path / "workspace"))
    root = sandbox.default_root() / "app"
    root.mkdir(parents=True, exist_ok=True)
    run_git(root, "init", "-q", "-b", "main")
    (root / "app").mkdir(exist_ok=True)
    (root / "app" / "auth.py").write_text("def require_auth(req):\n    return True\n")
    (root / "app" / "main.py").write_text(
        "from app.auth import require_auth\n\ndef main():\n    require_auth(None)\n")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "-m", "First")
    return root


# --- registration + auth -----------------------------------------------------
def test_routes_registered_and_require_auth(client):
    paths = set(server.app.openapi()["paths"])
    for suffix in ("/review", "/triage", "/feedback", "/fix-loop"):
        assert API + suffix in paths
    r = client.post(API + "/review", json={"diff": DIFF})
    assert r.status_code in (401, 403)
    r = client.post(API + "/review", headers=AUTH, json={"diff": DIFF})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["contract"] == "mewlith-review/3"
    assert report["verdict"] == "changes-requested"
    assert report["adviser"]["status"] == "no-model"
    assert report["integration"]["adviser_available"] is True
    assert report["integration"]["proof_available"] is False  # honest: no runner wired
    assert report["proof_summary"]["proven"] == 0


def test_bad_request_is_generic_and_never_echoes(client):
    r = client.post(API + "/review", headers=AUTH,
                    json={"source": "local", "ref": "../../etc/passwd"})
    assert r.status_code == 400
    assert "passwd" not in r.text and r.json()["detail"]


# --- adviser: any LLM via ask_turn, adviser-only ------------------------------
def test_adviser_via_ask_turn_unverified_never_verdict(client, monkeypatch):
    calls = []

    def fake_ask_turn(messages, tools, *, known):
        calls.append((messages, tools, known))
        return Turn(text=ADVISER_JSON, provider="fake", model="any-llm")

    monkeypatch.setattr(provider_router, "ask_turn", fake_ask_turn)
    r = client.post(API + "/review", headers=AUTH,
                    json={"diff": CLEAN, "use_adviser": True})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["verdict"] == "no-blocking-findings"  # adviser critical cannot block
    assert report["adviser"]["status"] == "adviser-ok"
    assert report["findings"][0]["source"] == "adviser-unverified"
    messages, tools, known = calls[0]
    assert tools == [] and known == set()
    assert "DATA" in messages[1]["content"]  # diff-is-data injection guard


@pytest.mark.parametrize("reply", ["not json at all", '{"findings": "nope"}'])
def test_malformed_adviser_discarded(client, monkeypatch, reply):
    monkeypatch.setattr(provider_router, "ask_turn",
                        lambda messages, tools, *, known: Turn(text=reply))
    r = client.post(API + "/review", headers=AUTH,
                    json={"diff": DIFF, "use_adviser": True})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["verdict"] == "changes-requested"  # deterministic verdict stands
    assert report["adviser"]["status"] != "adviser-ok"
    assert all(f["source"] == "deterministic" for f in report["findings"])


def test_adviser_failure_and_not_requested(client, monkeypatch):
    def boom(messages, tools, *, known):
        raise RuntimeError("provider down, secret detail")

    monkeypatch.setattr(provider_router, "ask_turn", boom)
    r = client.post(API + "/review", headers=AUTH,
                    json={"diff": DIFF, "use_adviser": True})
    assert r.status_code == 200 and r.json()["verdict"] == "changes-requested"
    assert "secret detail" not in r.text
    calls = []
    monkeypatch.setattr(provider_router, "ask_turn",
                        lambda m, t, *, known: calls.append(1) or Turn(text=ADVISER_JSON))
    r = client.post(API + "/review", headers=AUTH, json={"diff": DIFF})
    assert r.status_code == 200 and calls == []  # opt-in only


# --- local diff + codebase via trust roots ------------------------------------
@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_local_working_diff_and_codebase_context(client, tmp_path, monkeypatch):
    root = _project(tmp_path, monkeypatch)
    (root / "app" / "auth.py").write_text(
        "def require_auth(req):\n    return eval(req)\n")
    (root / ".env").write_text("TOKEN=should-not-appear\n")
    run_git(root, "add", ".env")  # staged secret file must be stripped
    r = client.post(API + "/review", headers=AUTH, json={
        "source": "local", "ref": "working", "project": str(root)})
    assert r.status_code == 200, r.text
    report = r.json()
    assert report["verdict"] == "changes-requested"
    assert report["integration"]["codebase"] == "provider"
    assert report["context"]["indexed_files"] >= 2
    assert "app/main.py" in report["context"]["impact"]["dependents"]
    assert "should-not-appear" not in r.text
    assert ".env" not in {f["path"] for f in report["files"]}


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_local_branch_diff_and_refusals(client, tmp_path, monkeypatch):
    root = _project(tmp_path, monkeypatch)
    run_git(root, "switch", "-q", "-c", "feature")
    (root / "app" / "auth.py").write_text("def require_auth(req):\n    return eval(req)\n")
    run_git(root, "commit", "-q", "-am", "Change")
    r = client.post(API + "/review", headers=AUTH, json={
        "source": "local", "ref": "main", "project": str(root)})
    assert r.status_code == 200 and r.json()["verdict"] == "changes-requested"
    r = client.post(API + "/review", headers=AUTH, json={
        "source": "local", "ref": "no-such-branch", "project": str(root)})
    assert r.status_code == 404
    r = client.post(API + "/review", headers=AUTH, json={
        "source": "local", "ref": "working", "project": str(tmp_path / "outside")})
    assert r.status_code == 403  # outside approved roots
    r = client.post(API + "/review", headers=AUTH,
                    json={"source": "local", "ref": "working"})
    assert r.status_code == 400  # no project open


def test_client_codebase_text_is_ignored(client):
    r = client.post(API + "/review", headers=AUTH, json={
        "diff": DIFF, "codebase": {"evil.py": "def evil():\n    pass\n"}})
    assert r.status_code == 200
    assert r.json()["integration"]["codebase"] == "none"


# --- pull-request diff via existing sign-in helpers ----------------------------
def test_pull_request_diff_provider(client, tmp_path, monkeypatch):
    root = _project(tmp_path, monkeypatch)
    monkeypatch.setattr(pulls, "_ctx", lambda root_, need_write: {
        "provider": "github", "repo": "octo/app", "pid": "octo%2Fapp"})
    monkeypatch.setattr(pulls, "_ok", lambda ctx, path, what: [
        {"filename": "app/auth.py", "status": "modified",
         "patch": "@@ -1 +1,2 @@\n def require_auth(req):\n+eval(req)"},
        {"filename": ".env", "status": "added",
         "patch": "@@ -0,0 +1 @@\n+TOKEN=should-not-appear"},
    ])
    r = client.post(API + "/review", headers=AUTH, json={
        "source": "pull-request", "ref": "42", "project": str(root)})
    assert r.status_code == 200, r.text
    assert r.json()["verdict"] == "changes-requested"
    assert "should-not-appear" not in r.text
    r = client.post(API + "/review", headers=AUTH, json={
        "source": "pull-request", "ref": "not-a-number", "project": str(root)})
    assert r.status_code == 400


# --- feedback / triage / fix-loop ---------------------------------------------
def test_feedback_persists_learning_rules(client):
    r = client.post(API + "/feedback", headers=AUTH, json={"feedback": [
        {"rule": "todo-left", "kind": "false-positive"}] * 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["saved"] is True and "todo-left" in body["disabled"]
    # Critical security rules never snooze.
    r = client.post(API + "/feedback", headers=AUTH, json={"feedback": [
        {"rule": "secret-in-code", "kind": "false-positive"}] * 3})
    assert "secret-in-code" not in r.json()["disabled"]


def test_triage_and_fix_loop_gates(client):
    _, report = mewreview.create_router().dispatch(
        "POST", "/mewreview/review", {"diff": DIFF, "title": "Auth"})
    r = client.post(API + "/triage", headers=AUTH, json={"reports": [report, report]})
    assert r.status_code == 200 and len(r.json()["queue"]) == 2

    def loop(**body):
        return client.post(API + "/fix-loop", headers=AUTH,
                           json={"loop_id": "auth-fix", **body})

    assert loop(action="open").json()["state"] == "open"
    assert loop(action="merge", owner_approved=True).json()["state"] == "open"  # cannot skip
    assert loop(action="start-fix", approved=False).json()["state"] == "open"
    assert loop(action="start-fix", approved=True).json()["state"] == "fixing"
    assert loop(action="submit-retest", tests_green=False).json()["state"] == "fixing"
    assert loop(action="submit-retest", tests_green=True).json()["state"] == "re-review"
    assert loop(action="submit-re-review",
                verdict="no-blocking-findings").json()["state"] == "ready"
    assert loop(action="merge", owner_approved=False).json()["state"] == "ready"
    assert loop(action="merge", owner_approved=True).json()["state"] == "merged"


# --- panel wiring ---------------------------------------------------------------
def test_panel_mounted_beside_pulls_textcontent_only():
    studio = (STATIC / "developer-studio.js").read_text(encoding="utf-8")
    assert 'id="dsMewReviewRoot"' in studio
    assert studio.index('id="dsReviewRoot"') < studio.index('id="dsMewReviewRoot"')
    assert "mountDeveloperMewReview" in studio
    panel = (STATIC / "developer-mewreview.js").read_text(encoding="utf-8")
    assert "innerHTML" not in panel and "insertAdjacentHTML" not in panel
    assert "textContent" in panel and "Copy report" in panel
    assert "/api/developer/studio/mewreview/review" in panel
    assert "export function mountDeveloperMewReview" in panel
    css = (STATIC / "developer-mewreview.css").read_text(encoding="utf-8")
    assert "mewreview-light" in css and "48px" in css
    index = (STATIC.parent / "index.html").read_text(encoding="utf-8")
    assert "developer-mewreview.css" in index
    simple = (STATIC / "developer-simple.js").read_text(encoding="utf-8")
    assert '"mewreview","Mewlith Review"' in simple and "dsMewReviewRoot" in simple
