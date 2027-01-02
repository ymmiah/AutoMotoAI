"""MewPilot permission core: synthetic resources only, no native input operations."""
import dataclasses
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from mewlith.mewpilot_broker import (
    Action, ConsentPort, DispatchPort, LocalAudit, MemoryAudit, PilotDenied,
    SessionPlan, create_broker,
)


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL", "1")
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "note.txt").write_text("synthetic", encoding="utf-8")
    (root / "other.txt").write_text("other", encoding="utf-8")
    root2 = tmp_path / "second"
    root2.mkdir()
    (root2 / "note.txt").write_text("second", encoding="utf-8")
    audit = MemoryAudit()
    clock = Clock()
    broker, consent, dispatch = create_broker(
        roots={"project": root, "other": root2}, windows=("window-a", "window-b"), audit=audit, clock=clock,
    )
    return broker, consent, dispatch, audit, clock, root


def grant(setup, plan=None):
    broker, consent, *_ = setup
    review = broker.propose_session(plan or SessionPlan(("read_file",), ("project",)))
    details = consent.review_details(review.id)
    assert details["digest"] == review.digest
    return consent.approve(review.id, review.digest)


def approved(setup, session, action=None):
    broker, consent, *_ = setup
    revision = broker.propose_action(session, action or Action("read_file", "project", "note.txt"))
    consent.approve(revision.id, revision.digest)
    return revision


def test_default_off_and_no_grant_by_request(setup, monkeypatch):
    broker, consent, dispatch, *_ = setup
    monkeypatch.delenv("MEWLITH_PILOT_EXPERIMENTAL")
    with pytest.raises(PilotDenied, match="disabled"):
        broker.propose_session(SessionPlan(("read_file",), ("project",)))
    with pytest.raises(PilotDenied):
        consent.approve("missing", "not a valid digest")
    with pytest.raises(PilotDenied):
        dispatch.claim("missing")


def test_no_action_before_human_grant_and_no_replay(setup):
    broker, consent, dispatch, *_ = setup
    plan = SessionPlan(("read_file",), ("project",))
    pending = broker.propose_session(plan)
    with pytest.raises(PilotDenied):
        broker.propose_action(pending.id, Action("read_file", "project", "note.txt"))
    with pytest.raises(PilotDenied):
        consent.approve(pending.id, "changed")
    sid = consent.approve(pending.id, pending.digest)
    with pytest.raises(PilotDenied):
        consent.approve(pending.id, pending.digest)
    action = broker.propose_action(sid, Action("read_file", "project", "note.txt"))
    with pytest.raises(PilotDenied):
        dispatch.claim(action.id)
    consent.approve(action.id, action.digest)
    with pytest.raises(PilotDenied):
        consent.approve(action.id, action.digest)
    lease = dispatch.claim(action.id)
    assert not lease.cancelled
    with pytest.raises(PilotDenied):
        dispatch.claim(action.id)
    with pytest.raises(dataclasses.FrozenInstanceError):
        lease.action = Action("read_file", "project", "other.txt")
    lease.finish(success=True)
    assert lease.cancelled


def test_unauthorised_port_objects_refused(setup):
    broker, _, _, *_ = setup
    rev = broker.propose_session(SessionPlan(("read_file",), ("project",)))
    with pytest.raises(PilotDenied, match="Native human consent"):
        ConsentPort(broker, object()).approve(rev.id, rev.digest)
    with pytest.raises(PilotDenied, match="Trusted dispatch"):
        DispatchPort(broker, object()).claim(rev.id)


@pytest.mark.parametrize("kind", ["run_shell", "git_push", "git_commit", "open_app", "type_text", "open_url", "delete", "arbitrary_command"])
def test_arbitrary_and_write_actions_unavailable(kind):
    with pytest.raises(PilotDenied):
        Action(kind, "project", "note.txt")
    with pytest.raises(PilotDenied):
        SessionPlan((kind,), ("project",))


@pytest.mark.parametrize("path", ["../other/note.txt", "/etc/passwd", "C:/Windows/system.ini",
    "C:\\Windows\\system.ini", "one\\two", "sub//file", ".env", "folder/.ssh/key",
    "id_rsa", "token.key", "NUL.txt", "sub/COM1.txt", "note.txt:stream", "file. ", "folder/./x", "x\n"])
def test_path_traversal_sensitive_and_ambiguous_names_refused(path):
    with pytest.raises(PilotDenied):
        Action("read_file", "project", path)


def test_scope_immutable_and_no_widening(setup):
    broker, consent, *_ = setup
    with pytest.raises(PilotDenied):
        SessionPlan(["read_file"], ("project",))
    with pytest.raises(PilotDenied):
        broker.propose_session(SessionPlan(("read_file",), ("missing",)))
    with pytest.raises(PilotDenied):
        SessionPlan(("read_file",), ("project",), ("window-a",))
    sid = grant(setup)
    with pytest.raises(PilotDenied):
        broker.propose_action(sid, Action("read_file", "other", "note.txt"))
    with pytest.raises(PilotDenied):
        broker.propose_action(sid, Action("list_directory", "project", "."))
    with pytest.raises(PilotDenied):
        broker.propose_action(sid, Action("focus_window", window_id="window-a"))


def test_window_scope_action_exactness(setup):
    broker, consent, dispatch, *_ = setup
    sid = grant(setup, SessionPlan(("inspect_window", "click_element"), windows=("window-a",)))
    with pytest.raises(PilotDenied):
        broker.propose_action(sid, Action("inspect_window", window_id="window-b"))
    with pytest.raises(PilotDenied):
        Action("click_element", window_id="window-a")
    action = Action("click_element", window_id="window-a", element_id="button-1")
    review = broker.propose_action(sid, action)
    assert consent.review_details(review.id)["action"]["element_id"] == "button-1"
    consent.approve(review.id, review.digest)
    lease = dispatch.claim(review.id)
    assert lease.action == action
    lease.finish(success=True)


def test_changed_file_after_approval_and_during_lease(setup):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup)
    r = approved(setup, sid)
    (root / "note.txt").write_text("changed size", encoding="utf-8")
    with pytest.raises(PilotDenied, match="changed"):
        dispatch.claim(r.id)
    r = approved(setup, sid)
    lease = dispatch.claim(r.id)
    (root / "note.txt").write_text("changed again, longer", encoding="utf-8")
    assert lease.cancelled
    lease.finish(success=True)
    assert audit.records[-1]["event"] == "action_stopped"


def test_approval_and_session_expire(setup):
    broker, consent, dispatch, audit, clock, root = setup
    request = broker.propose_session(SessionPlan(("read_file",), ("project",)))
    clock.advance(120)
    with pytest.raises(PilotDenied):
        consent.approve(request.id, request.digest)
    sid = grant(setup, SessionPlan(("read_file",), ("project",), duration=5))
    action = approved(setup, sid)
    lease = dispatch.claim(action.id)
    clock.advance(5)
    assert lease.cancelled
    with pytest.raises(PilotDenied):
        broker.propose_action(sid, Action("read_file", "project", "note.txt"))


def test_approved_action_expiry_is_independent_of_session(setup):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup, SessionPlan(("read_file",), ("project",), duration=900))
    action = approved(setup, sid)
    clock.advance(120)
    with pytest.raises(PilotDenied):
        dispatch.claim(action.id)


def test_emergency_stop_revocation_and_no_restart_grants(setup):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup)
    a = approved(setup, sid)
    lease = dispatch.claim(a.id)
    second = approved(setup, sid, Action("read_file", "project", "other.txt"))
    broker.stop()
    assert lease._cancel.is_set()
    assert lease.cancelled
    with pytest.raises(PilotDenied):
        dispatch.claim(second.id)
    with pytest.raises(PilotDenied):
        broker.propose_session(SessionPlan(("read_file",), ("project",)))
    new, _, _ = create_broker(roots={"project":root}, audit=MemoryAudit(),clock=clock)
    with pytest.raises(PilotDenied):
        new.propose_action(sid, Action("read_file", "project", "note.txt"))


def test_revocation_affects_only_selected_session(setup):
    broker, consent, dispatch, audit, clock, root = setup
    a, b = grant(setup), grant(setup)
    x = dispatch.claim(approved(setup,a).id)
    y = dispatch.claim(approved(setup,b).id)
    broker.revoke(a)
    assert x.cancelled and not y.cancelled
    y.finish(success=True)


def test_session_action_budget_and_concurrent_claim(setup):
    broker, consent, dispatch, *_ = setup
    sid = grant(setup, SessionPlan(("read_file",), ("project",), max_actions=1))
    a = approved(setup,sid)
    def try_claim(_):
        try:
            return dispatch.claim(a.id)
        except PilotDenied:
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(try_claim, range(8)))
    leases = [v for v in results if v is not None]
    assert len(leases) == 1
    leases[0].finish(success=True)
    with pytest.raises(PilotDenied):
        broker.propose_action(sid,Action("read_file","project","other.txt"))


def test_hardlink_and_symlink_refused(setup,tmp_path):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup)
    try:
        os.link(root/"note.txt",root/"link.txt")
    except OSError:
        pytest.skip("hardlinks unavailable")
    with pytest.raises(PilotDenied,match="Hardlinked"):
        broker.propose_action(sid,Action("read_file","project","link.txt"))


def test_symlink_refused(setup,tmp_path):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup)
    outside = tmp_path/"outside.txt"
    outside.write_text("synthetic",encoding="utf-8")
    try:
        (root/"linked.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlink privilege unavailable")
    with pytest.raises(PilotDenied,match="Linked"):
        broker.propose_action(sid,Action("read_file","project","linked.txt"))


def test_changed_root_refused(setup):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup)
    root.rename(root.with_name("old"))
    root.mkdir()
    (root/"note.txt").write_text("synthetic",encoding="utf-8")
    with pytest.raises(PilotDenied,match="root changed"):
        broker.propose_action(sid,Action("read_file","project","note.txt"))


def test_audit_fail_closed_and_redaction(setup):
    broker, consent, dispatch, audit, clock, root = setup
    sid = grant(setup)
    a = approved(setup,sid)
    original = audit.append
    def fail(_):
        raise OSError("test")
    audit.append = fail
    with pytest.raises(PilotDenied,match="Audit unavailable"):
        dispatch.claim(a.id)
    audit.append = original
    with pytest.raises(PilotDenied):
        broker.propose_session(SessionPlan(("read_file",),("project",)))
    raw = json.dumps(audit.records)
    assert "note.txt" not in raw and str(root) not in raw and "synthetic" not in raw


def test_durable_audit_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    root = tmp_path/"root";root.mkdir()
    (root/"note.txt").write_text("synthetic",encoding="utf-8")
    audit_dir = tmp_path/"audit";audit_dir.mkdir()
    audit = LocalAudit(audit_dir)
    broker, consent, dispatch = create_broker(roots={"project":root},audit=audit)
    pending = broker.propose_session(SessionPlan(("read_file",),("project",)))
    sid = consent.approve(pending.id,pending.digest)
    action = broker.propose_action(sid,Action("read_file","project","note.txt"))
    consent.approve(action.id,action.digest)
    dispatch.claim(action.id).finish(success=True)
    audit.close()
    rows = [json.loads(line) for line in audit.path.read_text().splitlines()]
    prev = "0"*64
    for sequence,row in enumerate(rows,1):
        assert row["sequence"] == sequence and row["previous"] == prev
        digest = row.pop("hash")
        assert digest == hashlib.sha256(json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")).hexdigest()
        prev = digest
    assert [row["event"] for row in rows] == ["session_requested","session_approved","action_requested","action_approved","action_claimed","action_completed"]
    assert "note.txt" not in audit.path.read_text()


def test_explicit_pending_action_is_bound_to_exact_review(setup):
    broker, consent, dispatch, *_ = setup
    sid = grant(setup)
    a = broker.propose_action(sid, Action("read_file", "project", "note.txt"))
    b = broker.propose_action(sid, Action("read_file", "project", "other.txt"))
    assert a.digest != b.digest
    with pytest.raises(PilotDenied):
        consent.approve(a.id, b.digest)
    consent.approve(a.id,a.digest)
    with pytest.raises(PilotDenied):
        dispatch.claim(b.id)
    assert dispatch.claim(a.id).action.relative_path == "note.txt"


def test_window_input_serialised_between_sessions(setup):
    broker, consent, dispatch, *_ = setup
    plan = SessionPlan(("focus_window",), windows=("window-a",))
    a,b=grant(setup,plan),grant(setup,plan)
    x=approved(setup,a,Action("focus_window",window_id="window-a"))
    y=approved(setup,b,Action("focus_window",window_id="window-a"))
    lease=dispatch.claim(x.id)
    with pytest.raises(PilotDenied,match="Another window"):
        dispatch.claim(y.id)
    lease.finish(success=True)
    dispatch.claim(y.id).finish(success=True)


def test_flag_off_mid_session_stops_inflight(setup,monkeypatch):
    broker,consent,dispatch,*_=setup
    sid=grant(setup)
    lease=dispatch.claim(approved(setup,sid).id)
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","0")
    assert lease.cancelled
    assert lease._cancel.is_set()
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    with pytest.raises(PilotDenied):
        broker.propose_session(SessionPlan(("read_file",),("project",)))


def test_audit_capacity_stops_without_claim(tmp_path,monkeypatch):
    from mewlith import mewpilot_broker as module
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    monkeypatch.setattr(module,"MAX_AUDIT_EVENTS",4)
    root=tmp_path/"root";root.mkdir()
    (root/"note.txt").write_text("synthetic",encoding="utf-8")
    broker,consent,dispatch=create_broker(roots={"project":root},audit=MemoryAudit())
    s=broker.propose_session(SessionPlan(("read_file",),("project",)))
    sid=consent.approve(s.id,s.digest)
    a=broker.propose_action(sid,Action("read_file","project","note.txt"))
    consent.approve(a.id,a.digest)
    with pytest.raises(PilotDenied,match="Audit unavailable"):
        dispatch.claim(a.id)
    with pytest.raises(PilotDenied):
        broker.propose_session(SessionPlan(("read_file",),("project",)))


def test_broker_not_registered_as_model_tool_or_http_route():
    from mewlith import server, tools
    names = {str(getattr(r,"path","")) for r in server.app.routes}
    assert not any("mewpilot" in name or "/pilot/" in name for name in names)
    assert "mewpilot_broker" not in tools.__dict__

def test_cancelled_window_action_holds_slot_until_native_ack(setup):
    broker,consent,dispatch,*_=setup
    plan=SessionPlan(("focus_window",),windows=("window-a",))
    first,second=grant(setup,plan),grant(setup,plan)
    x=dispatch.claim(approved(setup,first,Action("focus_window",window_id="window-a")).id)
    y=approved(setup,second,Action("focus_window",window_id="window-a"))
    broker.revoke(first)
    assert x.cancelled
    # Cancellation cannot be confused with OS worker acknowledgement.
    with pytest.raises(PilotDenied,match="Another window"):
        dispatch.claim(y.id)
    x.finish(success=False)
    dispatch.claim(y.id).finish(success=True)


def test_rejected_requests_are_audited_without_raw_inputs(setup):
    broker,consent,dispatch,audit,*_=setup
    rev=broker.propose_session(SessionPlan(("read_file",),("project",)))
    with pytest.raises(PilotDenied):
        consent.approve(rev.id,"not a valid secret token")
    with pytest.raises(PilotDenied):
        dispatch.claim("private-test-value")
    assert [r["event"] for r in audit.records[-2:]]==["approval_rejected","dispatch_rejected"]
    assert "secret token" not in json.dumps(audit.records)
    assert "private-test-value" not in json.dumps(audit.records)
