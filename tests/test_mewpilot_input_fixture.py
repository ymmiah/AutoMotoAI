"""Actual same-process Win32 button notification, no user desktop input."""
import os
from pathlib import Path

import pytest

from mewlith.mewpilot_broker import Action, MemoryAudit, PilotDenied, SessionPlan, create_broker
from mewlith.mewpilot_host_harness import HostHarness
from mewlith.mewpilot_ipc import ProtocolError
from mewlith.mewpilot_window_fixture import FIXTURE_ID
from mewlith.mewpilot_input_fixture import BUTTON_ID, HiddenButtonFixture


@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    audit=tmp_path/"audit";audit.mkdir()
    guard=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    assert (guard/"sitecustomize.py").is_file()
    return audit,guard


def request(host,sid,kind,element=None,approve=True):
    rid=host.planner().propose_action(sid,{"kind":kind,"root_id":None,"relative_path":None,
                          "window_id":FIXTURE_ID,"element_id":element})
    consent=host.consent(lambda _:approve)
    accepted=consent.review(rid)
    if not approved(accepted):
        return rid,None
    worker=host.dispatch()
    return rid,worker.claim(rid)["lease_id"]


def approved(value):return value is not None


def grant(host):
    rid=host.planner().propose_session(actions=["click_element","inspect_window"],roots=[],windows=[FIXTURE_ID],
                                        duration=30,max_actions=8)
    return host.consent(lambda _:True).review(rid)


def count(host,sid):
    _,lease=request(host,sid,"inspect_window")
    return host.dispatch().read(lease)["result"]["fixture_click_count"]


@pytest.mark.skipif(os.name!="nt",reason="Actual Win32 native button")
def test_actual_click_and_replay(env):
    audit,guard=env
    with HostHarness({},(FIXTURE_ID,),audit,readonly=True,window_fixture=True,input_fixture=True,test_guard=guard) as host:
        assert host.consent(lambda _:True).status()["execution"]=="fixture_input"
        sid=grant(host)
        assert count(host,sid)==0
        _,lease=request(host,sid,"click_element",BUTTON_ID)
        result=host.dispatch().fixture_click(lease)
        assert result=={"execution":"fixture_input","result":{"kind":"click_element","fixture":True,
            "element_id":BUTTON_ID,"window_id":FIXTURE_ID,"notification":"BN_CLICKED",
            "count_before":0,"count_after":1,"global_input":False}}
        with pytest.raises(ProtocolError):host.dispatch().fixture_click(lease)
        assert count(host,sid)==1


@pytest.mark.skipif(os.name!="nt",reason="Actual Win32 native button")
def test_decline_wrong_element_and_wrong_dispatch_never_click(env):
    audit,guard=env
    with HostHarness({},(FIXTURE_ID,),audit,readonly=True,window_fixture=True,input_fixture=True,test_guard=guard) as host:
        sid=grant(host)
        denied,lease=request(host,sid,"click_element",BUTTON_ID,approve=False)
        assert lease is None
        with pytest.raises(ProtocolError):host.dispatch().claim(denied)
        with pytest.raises(ProtocolError):request(host,sid,"click_element","unregistered-element")
        _,lease=request(host,sid,"click_element",BUTTON_ID)
        with pytest.raises(ProtocolError):host.dispatch().read(lease)
        with pytest.raises(ProtocolError):host.dispatch().fixture_click(lease)
        assert count(host,sid)==0


@pytest.mark.skipif(os.name!="nt",reason="Actual Win32 native button")
def test_revoked_click_refused(env):
    audit,guard=env
    with HostHarness({},(FIXTURE_ID,),audit,readonly=True,window_fixture=True,input_fixture=True,test_guard=guard) as host:
        sid=grant(host)
        _,lease=request(host,sid,"click_element",BUTTON_ID)
        host.consent(lambda _:True).revoke(sid)
        with pytest.raises(ProtocolError):host.dispatch().fixture_click(lease)
        new=grant(host)
        assert count(host,new)==0


@pytest.mark.skipif(os.name!="nt",reason="Actual Win32 native button")
@pytest.mark.parametrize("mode",["destroy","generation"])
def test_stale_button_identity_refuses_click(env,mode):
    fixture=HiddenButtonFixture()
    try:
        broker,consent,worker=create_broker(roots={},windows=(FIXTURE_ID,),audit=MemoryAudit(),
                                            window_identity=fixture.resource_identity)
        plan=broker.propose_session(SessionPlan(("click_element",),windows=(FIXTURE_ID,)))
        sid=consent.approve(plan.id,plan.digest)
        review=broker.propose_action(sid,Action("click_element",window_id=FIXTURE_ID,element_id=BUTTON_ID))
        consent.approve(review.id,review.digest)
        lease=worker.claim(review.id)
        if mode=="destroy":
            fixture._u.DestroyWindow(fixture._button)
        else:
            assert fixture._u.SetPropW(fixture._button,fixture._button_property,fixture._button_generation+1)
        try:
            with pytest.raises(PilotDenied):fixture.click(lease)
            assert fixture._count==0
        finally:
            if mode=="generation":
                fixture._u.SetPropW(fixture._button,fixture._button_property,fixture._button_generation)
            else:fixture._button=None
    finally:fixture.close()


def test_input_flag_requires_isolation(env):
    audit,guard=env
    with pytest.raises(ProtocolError):
        HostHarness({},(FIXTURE_ID,),audit,readonly=True,input_fixture=True,test_guard=guard)
    with HostHarness({},(FIXTURE_ID,),audit,readonly=True,test_guard=guard) as host:
        sid=grant(host)
        _,lease=request(host,sid,"click_element",BUTTON_ID)
        with pytest.raises(ProtocolError):host.dispatch().fixture_click(lease)


@pytest.mark.skipif(os.name!="nt",reason="Actual Win32 window fixture")
def test_readonly_native_window_does_not_accept_click(env):
    audit,guard=env
    with HostHarness({},(FIXTURE_ID,),audit,readonly=True,window_fixture=True,test_guard=guard) as host:
        sid=grant(host)
        with pytest.raises(ProtocolError):request(host,sid,"click_element",BUTTON_ID)


@pytest.mark.skipif(os.name=="nt",reason="Unsupported-platform test")
def test_nonwindows_input_fixture_denied(env):
    audit,guard=env
    with pytest.raises(PilotDenied):HiddenButtonFixture()
    with pytest.raises(ProtocolError):
        HostHarness({},(FIXTURE_ID,),audit,readonly=True,window_fixture=True,input_fixture=True,test_guard=guard)


@pytest.mark.skipif(os.name!="nt",reason="Actual Win32 native button")
def test_review_and_stop_before_click(env):
    audit,guard=env
    with HostHarness({},(FIXTURE_ID,),audit,readonly=True,window_fixture=True,input_fixture=True,test_guard=guard) as host:
        sid=grant(host)
        rid=host.planner().propose_action(sid,{"kind":"click_element","root_id":None,"relative_path":None,
                         "window_id":FIXTURE_ID,"element_id":BUTTON_ID})
        review=[]
        assert host.consent(lambda message: (review.append(message),True)[1]).review(rid)==rid
        assert "hidden test button only" in review[0] and BUTTON_ID in review[0]
        lease=host.dispatch().claim(rid)["lease_id"]
        host.emergency_stop()
        assert host._process.poll() is not None
        with pytest.raises(ProtocolError):host.dispatch().fixture_click(lease)
    assert "action_completed" not in next(audit.glob("*.jsonl")).read_text()
