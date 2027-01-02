"""Real Win32 metadata test, isolated to disposable hidden fixture windows."""
import os
from pathlib import Path

import pytest

from mewlith.mewpilot_broker import Action, MemoryAudit, PilotDenied, SessionPlan, create_broker
from mewlith.mewpilot_host_harness import HostHarness
from mewlith.mewpilot_ipc import ProtocolError
from mewlith.mewpilot_window_fixture import FIXTURE_ID, HiddenWindowFixture


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    audit=tmp_path/"audit"; audit.mkdir()
    guard=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    assert (guard/"sitecustomize.py").is_file()
    return audit,guard


def approval(host, kind="inspect_window", window_id=FIXTURE_ID):
    planner=host.planner()
    consent=host.consent(lambda _:True)
    rid=planner.propose_session(actions=[kind],roots=[],windows=[window_id],duration=30,max_actions=2)
    sid=consent.review(rid)
    rid=planner.propose_action(sid,{"kind":kind,"root_id":None,"relative_path":None,
                                   "window_id":window_id,"element_id":None})
    assert consent.review(rid)==rid
    worker=host.dispatch()
    return sid,worker,worker.claim(rid)["lease_id"]


@pytest.mark.skipif(os.name!="nt", reason="Real Win32 window test")
def test_native_child_metadata_no_replay(environment):
    audit,guard=environment
    with HostHarness({},(FIXTURE_ID,),audit,test_guard=guard,readonly=True,window_fixture=True) as host:
        assert host.pid!=os.getpid()
        _,worker,lease=approval(host)
        output=worker.read(lease)
        assert output=={"execution":"readonly","result":{"kind":"inspect_window",
          "window_id":FIXTURE_ID,"platform":"windows","fixture":True,"visible":False,
          "client_width":320,"client_height":160,"process_id":host.pid}}
        with pytest.raises(ProtocolError):
            worker.read(lease)
    log=next(audit.glob("*.jsonl")).read_text()
    assert "action_completed" in log
    assert "MewPilot disposable fixture" not in log


@pytest.mark.skipif(os.name!="nt", reason="Real Win32 window test")
@pytest.mark.parametrize("mode",["unknown","capture","revoke"])
def test_refuses_nonfixture_and_revoked(environment,mode):
    audit,guard=environment
    with HostHarness({},(FIXTURE_ID,),audit,test_guard=guard,readonly=True,window_fixture=True) as host:
        if mode in {"capture","unknown"}:
            with pytest.raises(ProtocolError):
                approval(host,kind="capture_window" if mode=="capture" else "inspect_window",
                         window_id="other-window" if mode=="unknown" else FIXTURE_ID)
        else:
            sid,worker,lease=approval(host)
            host.consent(lambda _:True).revoke(sid)
            with pytest.raises(ProtocolError):
                worker.read(lease)


@pytest.mark.skipif(os.name!="nt", reason="Real Win32 window test")
def test_destroyed_fixture_invalidates_approved_lease(environment):
    fixture=HiddenWindowFixture()
    try:
        broker,consent,worker=create_broker(roots={},windows=(FIXTURE_ID,),audit=MemoryAudit(),
                                            window_identity=fixture.resource_identity)
        plan=broker.propose_session(SessionPlan(("inspect_window",),windows=(FIXTURE_ID,)))
        sid=consent.approve(plan.id,plan.digest)
        review=broker.propose_action(sid,Action("inspect_window",window_id=FIXTURE_ID))
        consent.approve(review.id,review.digest)
        lease=worker.claim(review.id)
        fixture.close()
        with pytest.raises(PilotDenied):
            fixture.inspect(lease)
        assert not lease.finish(success=True)
    finally:
        fixture.close()


@pytest.mark.skipif(os.name!="nt", reason="Real Win32 window test")
def test_changed_generation_invalidates_own_window(environment):
    fixture=HiddenWindowFixture()
    try:
        identity=fixture.identity_for(FIXTURE_ID)
        # Mutate only this test-created window, not any user window.
        assert fixture._u.SetPropW(fixture._handle,fixture._property,fixture._generation+1)
        try:
            with pytest.raises(PilotDenied,match="generation"):
                fixture.identity_for(FIXTURE_ID)
        finally:
            assert fixture._u.SetPropW(fixture._handle,fixture._property,fixture._generation)
        assert fixture.identity_for(FIXTURE_ID)==identity
        with pytest.raises(PilotDenied):
            fixture.identity_for("arbitrary-window")
    finally:
        fixture.close()


def test_fixture_requires_explicit_mode(environment):
    audit,guard=environment
    with pytest.raises(ProtocolError):
        HostHarness({},(FIXTURE_ID,),audit,test_guard=guard,window_fixture=True)
    with pytest.raises(ProtocolError):
        HostHarness({},("arbitrary-window",),audit,test_guard=guard,readonly=True,window_fixture=True)


def test_no_fixture_default_denies_actual_window_read(environment):
    audit,guard=environment
    with HostHarness({},(FIXTURE_ID,),audit,test_guard=guard,readonly=True) as host:
        _,worker,lease=approval(host)
        with pytest.raises(ProtocolError):
            worker.read(lease)


@pytest.mark.skipif(os.name=="nt", reason="Unsupported platform test")
def test_non_windows_fixture_explicitly_unavailable(environment):
    audit,guard=environment
    with pytest.raises(PilotDenied):
        HiddenWindowFixture()
    with pytest.raises(ProtocolError):
        HostHarness({},(FIXTURE_ID,),audit,test_guard=guard,readonly=True,window_fixture=True)


@pytest.mark.skipif(os.name!="nt", reason="Real Win32 process termination test")
def test_emergency_stop_terminates_actual_window_owner(environment):
    import ctypes
    from ctypes import wintypes

    audit,guard=environment
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
    kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    with HostHarness({},(FIXTURE_ID,),audit,test_guard=guard,readonly=True,window_fixture=True) as host:
        _,worker,lease=approval(host)
        pid=worker.read(lease)["result"]["process_id"]
        assert pid==host.pid and pid!=os.getpid()
        handle=kernel.OpenProcess(0x00100000,False,pid) # SYNCHRONIZE only
        assert handle
        try:
            assert kernel.WaitForSingleObject(handle,0)==258 # WAIT_TIMEOUT: alive
            host.emergency_stop()
            assert kernel.WaitForSingleObject(handle,2000)==0 # WAIT_OBJECT_0: exited
            assert host._process.poll() is not None
        finally:
            kernel.CloseHandle(handle)
