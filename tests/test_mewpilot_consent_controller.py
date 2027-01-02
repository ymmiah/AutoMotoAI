"""Native approval controller with a real private child, synthetic inputs only."""
import os
from pathlib import Path

import pytest

from mewlith.mewpilot_consent_controller import DemoController
from mewlith.mewpilot_host_harness import HostHarness
from mewlith.mewpilot_ipc import ProtocolError


@pytest.fixture
def demo(tmp_path,monkeypatch):
    monkeypatch.setenv("MEWLITH_PILOT_EXPERIMENTAL","1")
    project=tmp_path/"demo-project";project.mkdir()
    audit=tmp_path/"audit";audit.mkdir()
    (project/"fixture.txt").write_bytes(b"Synthetic test note only.")
    guard=Path(__file__).resolve().parents[1] / "scripts" / "artifact_ui_fixture" / "guard"
    assert (guard/"sitecustomize.py").is_file()
    with HostHarness({"demo-project":project},(),audit,readonly=True,test_guard=guard) as host:
        yield DemoController(host),audit


def session(controller):
    review=controller.request_session()
    assert "Selected roots" in review.text
    assert not controller.status()["active"]
    controller.decide(review.token,True)
    assert controller.status()["active"]


def test_exact_native_review_and_actual_read(demo):
    controller,audit=demo
    session(controller)
    review=controller.request_read()
    assert "fixture.txt" in review.text
    with pytest.raises(ProtocolError):
        controller.decide("a different token",True)
    controller.decide(review.token,True)
    assert "Fixture read verified: 25 bytes" in controller.message
    assert controller.status()["active"][0]["actions_left"]==2
    with pytest.raises(ProtocolError):
        controller.decide(review.token,True)
    assert "action_completed" in next(audit.glob("*.jsonl")).read_text()


def test_decline_and_revoke(demo):
    controller,audit=demo
    review=controller.request_session()
    controller.decide(review.token,False)
    assert not controller.status()["active"]
    with pytest.raises(ProtocolError):controller.request_read()
    session(controller)
    review=controller.request_read()
    controller.revoke()
    with pytest.raises(ProtocolError):controller.decide(review.token,True)
    assert not controller.status()["active"]
    assert "action_completed" not in next(audit.glob("*.jsonl")).read_text()


def test_expired_local_review_and_duplicate(demo):
    controller,audit=demo
    now=[0.0]
    controller._clock=lambda:now[0]
    review=controller.request_session()
    with pytest.raises(ProtocolError):controller.request_session()
    now[0]=review.deadline+1
    with pytest.raises(ProtocolError):controller.decide(review.token,True)
    assert not controller.status()["active"]
    assert "action_completed" not in next(audit.glob("*.jsonl")).read_text()


def test_stop_during_pending_review(demo):
    controller,_=demo
    session(controller)
    review=controller.request_read()
    controller.stop()
    assert controller.host._process.poll() is not None
    assert controller.status()["stopped"]
    with pytest.raises(ProtocolError):controller.decide(review.token,True)
