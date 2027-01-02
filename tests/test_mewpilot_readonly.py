"""Actual guarded native file reading through a separate authenticated process."""
import base64
import hashlib
import os
from pathlib import Path

import pytest

from mewlith.mewpilot_host_harness import HostHarness
from mewlith.mewpilot_ipc import ProtocolError


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL", "1")
    root=tmp_path/"synthetic"; root.mkdir()
    audit=tmp_path/"audit"; audit.mkdir()
    (root/"note.txt").write_bytes(b"fixture only\x00\xff")
    guard=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    assert (guard/"sitecustomize.py").is_file()
    return root,audit,guard


def approve(host, kind="read_file", path="note.txt"):
    planner=host.planner()
    consent=host.consent(lambda _:True)
    sid=consent.review(planner.propose_session(actions=[kind],roots=["fixture"],windows=[],duration=30,max_actions=2))
    rid=planner.propose_action(sid,{"kind":kind,"root_id":"fixture","relative_path":path,"window_id":None,"element_id":None})
    assert consent.review(rid)==rid
    worker=host.dispatch()
    return sid, worker, worker.claim(rid)["lease_id"]


def test_actual_read_exact_hash_and_no_replay(setup):
    root,audit,guard=setup
    with HostHarness({"fixture":root},(),audit,test_guard=guard,readonly=True) as host:
        _,worker,lease=approve(host)
        r=worker.read(lease)
        expected=(root/"note.txt").read_bytes()
        assert r["execution"]=="readonly"
        assert base64.b64decode(r["result"]["data"])==expected
        assert r["result"]["sha256"]==hashlib.sha256(expected).hexdigest()
        assert r["result"]["bytes"]==len(expected)
        with pytest.raises(ProtocolError):
            worker.read(lease)
    log=next(audit.glob("*.jsonl")).read_text()
    assert "action_completed" in log
    assert base64.b64encode(expected).decode() not in log


def test_disabled_default(setup):
    root,audit,guard=setup
    with HostHarness({"fixture":root},(),audit,test_guard=guard) as host:
        _,worker,lease=approve(host)
        with pytest.raises(ProtocolError):
            worker.read(lease)


@pytest.mark.parametrize("mode",["changed","revoked","oversized","outside","hardlink"])
def test_refuses_unsafe_resources(setup, mode):
    root,audit,guard=setup
    if mode=="oversized":
        (root/"note.txt").write_bytes(b"x"*4097)
    if mode=="hardlink":
        os.link(root/"note.txt",root/"second.txt")
    with HostHarness({"fixture":root},(),audit,test_guard=guard,readonly=True) as host:
        if mode in {"outside","hardlink"}:
            with pytest.raises(ProtocolError):
                approve(host,path="../note.txt" if mode=="outside" else "note.txt")
            return
        sid,worker,lease=approve(host)
        if mode=="changed":
            (root/"note.txt").write_bytes(b"changed content")
        if mode=="revoked":
            host.consent(lambda _:True).revoke(sid)
        with pytest.raises(ProtocolError):
            worker.read(lease)


def test_directory_explicit_platform_support(setup):
    root,audit,guard=setup
    (root/".env").write_text("synthetic-secret")
    (root/"docs").mkdir()
    with HostHarness({"fixture":root},(),audit,test_guard=guard,readonly=True) as host:
        _,worker,lease=approve(host,"list_directory",".")
        if os.name=="nt" or os.scandir not in os.supports_fd:
            with pytest.raises(ProtocolError):
                worker.read(lease)
        else:
            result=worker.read(lease)["result"]
            assert result["entries"]==[{"name":"docs","kind":"directory"},{"name":"note.txt","kind":"file"}]
            assert result["filtered"] is True


def test_opt_in_cannot_fake_execution(setup):
    root,audit,guard=setup
    with HostHarness({"fixture":root},(),audit,test_guard=guard,readonly=True) as host:
        assert host.consent(lambda _:True).status()["execution"]=="readonly"
        _,worker,lease=approve(host)
        with pytest.raises(ProtocolError):
            worker.acknowledge(lease,True)
        with pytest.raises(ProtocolError):
            worker.read(lease)
    assert "action_completed" not in next(audit.glob("*.jsonl")).read_text()


def test_unimplemented_git_refused(setup):
    root,audit,guard=setup
    with HostHarness({"fixture":root},(),audit,test_guard=guard,readonly=True) as host:
        _,worker,lease=approve(host,"git_status",".")
        with pytest.raises(ProtocolError):
            worker.read(lease)
