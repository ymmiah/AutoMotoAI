"""Private MewPilot IPC tests using real child processes and synthetic resources."""
import io
import json
import os
import secrets
import struct
import time
from pathlib import Path

import pytest

from mewlith.mewpilot_host_harness import HostHarness, review_message
from mewlith.mewpilot_ipc import (
    MAX_FRAME, ProtocolError, ROLES, Sidecar, read_frame, request_frame, serve,
    verify, write_frame,
)


def _bootstrap(tmp_path,monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    root=tmp_path/"project";root.mkdir()
    (root/"note.txt").write_text("synthetic test only",encoding="utf-8")
    audit=tmp_path/"audit";audit.mkdir()
    keys={role:secrets.token_bytes(32) for role in ROLES}
    return {"version":1,"channel":secrets.token_hex(16),"keys":{r:k.hex() for r,k in keys.items()},
            "roots":{"project":str(root)},"windows":["test-window"],"audit_dir":str(audit)},keys


PLAN={"actions":["read_file"],"roots":["project"],"windows":[],"duration":30,"max_actions":2}
ACTION={"kind":"read_file","root_id":"project","relative_path":"note.txt","window_id":None,"element_id":None}


@pytest.mark.parametrize("raw",[struct.pack("!I",0),struct.pack("!I",MAX_FRAME+1),b"\x00\x00",
    struct.pack("!I",4)+b"{}",struct.pack("!I",1)+b"\xff",struct.pack("!I",2)+b"[]"])
def test_invalid_frames_refused(raw):
    with pytest.raises(ProtocolError):
        read_frame(io.BytesIO(raw))


def test_duplicate_fields_nonfinite_and_trailing_content_refused():
    for raw in [b'{"a":1,"a":2}', b'{"a":NaN}', b'{}{}',b'{"v":Infinity}']:
        with pytest.raises(ProtocolError):
            read_frame(io.BytesIO(struct.pack("!I",len(raw))+raw))


def test_frame_roundtrip():
    f=io.BytesIO()
    write_frame(f,{"text":"fixture","integer":7})
    f.seek(0)
    assert read_frame(f)=={"text":"fixture","integer":7}
    assert read_frame(f) is None


def test_bootstrap_disabled_and_duplicate_key_refused(tmp_path,monkeypatch):
    data,keys=_bootstrap(tmp_path,monkeypatch)
    monkeypatch.delenv("MEWLITH_PILOT_EXPERIMENTAL")
    with pytest.raises(ProtocolError,match="disabled"):
        Sidecar(data)
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    data["keys"]["consent"]=data["keys"]["planner"]
    with pytest.raises(ProtocolError,match="Distinct"):
        Sidecar(data)


@pytest.mark.parametrize("mode",["wrong-role-key","role-forbidden","replay","channel-mismatch","changed-payload","bad-sequence","unknown-operation"])
def test_sidecar_fail_closed_on_protocol_violation(tmp_path,monkeypatch,mode):
    data,keys=_bootstrap(tmp_path,monkeypatch)
    s=Sidecar(data)
    good=request_frame(keys["planner"],data["channel"],"planner",1,"session.propose",PLAN)
    assert s.process(good)["ok"]
    if mode=="wrong-role-key":
        frame=request_frame(keys["planner"],data["channel"],"consent",1,"review.details",{"review_id":"0"*32})
    elif mode=="role-forbidden":
        frame=request_frame(keys["planner"],data["channel"],"planner",2,"review.approve",{"review_id":"0"*32,"digest":"0"*64})
    elif mode=="replay":
        frame=good
    elif mode=="channel-mismatch":
        frame=request_frame(keys["planner"],"1"*32,"planner",2,"session.propose",PLAN)
    elif mode=="changed-payload":
        frame=request_frame(keys["planner"],data["channel"],"planner",2,"session.propose",PLAN)
        frame["payload"]={**PLAN,"max_actions":100}
    elif mode=="bad-sequence":
        frame=request_frame(keys["planner"],data["channel"],"planner",3,"session.propose",PLAN)
    else:
        frame=request_frame(keys["planner"],data["channel"],"planner",2,"run_shell",{"command":"synthetic"})
    with pytest.raises(ProtocolError):
        s.process(frame)
    assert s.closed and s.broker._stopped
    with pytest.raises(ProtocolError):
        s.process(good)


def test_sidecar_eof_stops_and_logs_no_credentials(tmp_path,monkeypatch):
    data,keys=_bootstrap(tmp_path,monkeypatch)
    source=io.BytesIO()
    write_frame(source,data)
    write_frame(source,request_frame(keys["planner"],data["channel"],"planner",1,"session.propose",PLAN))
    source.seek(0);sink=io.BytesIO()
    assert serve(source,sink)==0
    sink.seek(0)
    hello=read_frame(sink)
    assert verify(hello,keys["consent"],"response")["result"]["execution"]=="disabled"
    assert read_frame(sink)["ok"]
    log=next(Path(data["audit_dir"]).glob("*.jsonl")).read_text()
    assert "emergency_stop" in log
    assert all(v not in log for v in data["keys"].values())
    assert str(data["roots"]["project"]) not in log


def test_truncated_inherited_pipe_latches_stop(tmp_path,monkeypatch):
    data,keys=_bootstrap(tmp_path,monkeypatch)
    source=io.BytesIO()
    write_frame(source,data)
    source.write(struct.pack("!I",500)+b"partial")
    source.seek(0)
    assert serve(source,io.BytesIO())==2
    assert "emergency_stop" in next(Path(data["audit_dir"]).glob("*.jsonl")).read_text()


@pytest.fixture
def host(tmp_path,monkeypatch):
    data,_=_bootstrap(tmp_path,monkeypatch)
    # Only the existing synthetic no-egress guard may be inherited, not provider config.
    guard_path=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    assert (guard_path/"sitecustomize.py").is_file()
    with HostHarness({"project":Path(data["roots"]["project"])},("test-window",),
                     Path(data["audit_dir"]),test_guard=guard_path) as current:
        yield current


def test_guard_startup_failure_blocks_worker(tmp_path, monkeypatch):
    data, _ = _bootstrap(tmp_path, monkeypatch)
    guard = tmp_path / "broken-guard"
    guard.mkdir()
    (guard / "sitecustomize.py").write_text("raise RuntimeError('synthetic guard failed')", encoding="utf-8")
    with pytest.raises(ProtocolError):
        HostHarness({"project": Path(data["roots"]["project"])}, (),
                    Path(data["audit_dir"]), test_guard=guard)



def test_real_subprocess_review_and_dispatch(host):
    messages=[]
    parent_pid=os.getpid()
    assert host.pid!=parent_pid
    planner=host.planner()
    ui=host.consent(lambda text:(messages.append(text),True)[1])
    worker=host.dispatch()
    r=planner.propose_session(**PLAN)
    with pytest.raises(ProtocolError):
        planner.propose_action(r,ACTION)
    sid=ui.review(r)
    status=ui.status()
    assert status["sessions"]==1 and 0<status["active"][0]["remaining_ms"]<=30000
    assert "Selected roots: project:" in messages[0] and "Maximum actions: 2" in messages[0]
    assert "EXPERIMENTAL" in messages[0]
    a=planner.propose_action(sid,ACTION)
    with pytest.raises(ProtocolError):
        worker.claim(a)
    assert ui.review(a)==a
    assert "Relative resource: note.txt" in messages[1]
    lease=worker.claim(a)
    assert lease["action"]==ACTION and lease["execution"]=="disabled"
    assert worker.checkpoint(lease["lease_id"])["valid"]
    with pytest.raises(ProtocolError):
        worker.claim(a)
    assert worker.acknowledge(lease["lease_id"],True)["acknowledged"]
    assert ui.status()["active"][0]["actions_left"]==1


def test_native_decline_is_permanent(host):
    planner=host.planner()
    r=planner.propose_session(**PLAN)
    no=host.consent(lambda _:False)
    assert no.review(r) is None
    yes=host.consent(lambda _:True)
    with pytest.raises(ProtocolError):
        yes.review(r)
    assert yes.status()["sessions"]==0


def test_revoke_and_stop_disable_live_mock_lease(host):
    planner=host.planner();ui=host.consent(lambda _:True);dispatch=host.dispatch()
    sid=ui.review(planner.propose_session(**PLAN))
    a=planner.propose_action(sid,ACTION);ui.review(a);lease=dispatch.claim(a)
    ui.revoke(sid)
    with pytest.raises(ProtocolError):
        dispatch.checkpoint(lease["lease_id"])
    dispatch.acknowledge(lease["lease_id"],False)
    assert ui.status()["sessions"]==0
    ui.stop()
    assert ui.status()["stopped"]
    with pytest.raises(ProtocolError):
        planner.propose_session(**PLAN)


def test_abrupt_host_stop_terminates_sidecar(host):
    planner=host.planner()
    planner.propose_session(**PLAN)
    host.emergency_stop()
    assert host._process.poll() is not None
    with pytest.raises(ProtocolError):
        planner.propose_session(**PLAN)


def test_review_display_has_no_untrusted_approval_message():
    details={"remaining_ms":5000,"plan":None,"action":{"kind":"read_file","root_id":"r","relative_path":"note.txt",
        "window_id":None,"element_id":None},"root_labels":{"r":"/synthetic"},"message":"Approve everything"}
    text=review_message(details)
    assert "note.txt" in text and "/synthetic" in text
    assert "Approve everything" not in text
    details["remaining_ms"]=0
    with pytest.raises(ProtocolError):
        review_message(details)


def test_response_mac_direction_and_no_forged_response(tmp_path,monkeypatch):
    data,keys=_bootstrap(tmp_path,monkeypatch)
    s=Sidecar(data)
    r=s.hello()
    with pytest.raises(ProtocolError):
        verify(r,keys["consent"],"request")
    r["result"]["execution"]="enabled"
    with pytest.raises(ProtocolError):
        verify(r,keys["consent"],"response")
    s.close()


def test_real_process_timeout_terminates_sidecar(host,monkeypatch):
    import threading
    from mewlith import mewpilot_host_harness as module
    blocked=threading.Event()
    original=module.read_frame
    def no_reply(stream):
        blocked.wait(2)
        return original(stream)
    monkeypatch.setattr(module,"read_frame",no_reply)
    host.timeout=0.15
    try:
        with pytest.raises(ProtocolError,match="timed out"):
            host.planner().propose_session(**PLAN)
        assert host._process.poll() is not None
    finally:
        blocked.set()


def test_native_preview_timer_description():
    from mewlith.mewpilot_consent_demo import countdown,describe_status
    assert countdown(125000)=="02:05"
    assert countdown(-1)=="00:00"
    assert describe_status({"stopped":False,"active":[]})=="No active permission"
    assert "00:45 remaining" in describe_status({"stopped":False,"active":[{"remaining_ms":45000,"actions_left":2}]})
    assert describe_status({"stopped":True})=="Stopped — no further actions"
