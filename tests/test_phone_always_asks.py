"""Every action on a real phone asks first, whatever the approval mode or auto-approve list says."""
from __future__ import annotations

import pytest

from mewlith import phone_studio_tools, policy

ACTIONS = sorted(policy.ALWAYS_ASK)


def test_every_risky_phone_tool_is_in_always_ask():
    risky = {t.name for t in phone_studio_tools.STUDIO.tools if t.level == "risky"}
    assert risky <= set(policy.ALWAYS_ASK)


def test_ios_install_is_in_always_ask():
    # Installing an app on the plugged-in iPhone is a phone action too (M-14): it must ask
    # even in auto-approve mode, and it is registered as a risky tool.
    from mewlith import developer_ios_studio_tools

    assert "ios_install" in policy.ALWAYS_ASK
    tool = next(t for t in developer_ios_studio_tools.STUDIO.tools if t.name == "ios_install")
    assert tool.level == "risky"


@pytest.mark.parametrize("tool", ACTIONS)
@pytest.mark.parametrize("tainted", [False, True])
def test_auto_mode_and_auto_approve_list_still_ask(monkeypatch, tool, tainted):
    monkeypatch.setattr(policy, "mode", lambda: "auto")
    monkeypatch.setattr(policy, "_csv", lambda name: set(ACTIONS) if name == "MEWLITH_AUTO_APPROVE" else set())
    decision = policy.decide(tool, "risky", {}, tainted=tainted)
    assert decision.action == policy.ASK
    assert "phone actions always ask" in decision.reason


@pytest.mark.parametrize("tool", ACTIONS)
def test_ask_mode_asks(monkeypatch, tool):
    monkeypatch.setattr(policy, "mode", lambda: "ask")
    assert policy.decide(tool, "risky", {}).action == policy.ASK


@pytest.mark.parametrize("tool", ACTIONS)
def test_safe_base_level_cannot_skip_the_question(monkeypatch, tool):
    monkeypatch.setattr(policy, "mode", lambda: "auto")
    assert policy.decide(tool, "safe", {}).action == policy.ASK


@pytest.mark.parametrize("tool", ACTIONS)
def test_readonly_and_block_list_still_refuse(monkeypatch, tool):
    monkeypatch.setattr(policy, "mode", lambda: "readonly")
    assert policy.decide(tool, "risky", {}).action == policy.DENY
    monkeypatch.setattr(policy, "mode", lambda: "auto")
    monkeypatch.setattr(policy, "_csv", lambda name: {tool} if name == "MEWLITH_BLOCK_TOOLS" else set())
    assert policy.decide(tool, "risky", {}).action == policy.DENY


@pytest.mark.parametrize("tool", ["phone_status", "phone_screen", "phone_apps"])
def test_reading_the_phone_needs_no_question(monkeypatch, tool):
    monkeypatch.setattr(policy, "mode", lambda: "ask")
    assert policy.decide(tool, "safe", {}).action == policy.ALLOW


def test_other_tools_keep_auto_approval(monkeypatch):
    monkeypatch.setattr(policy, "mode", lambda: "auto")
    monkeypatch.setattr(policy, "_csv", lambda name: set())
    assert policy.decide("run_shell", "risky", {"command": "echo hi"}).action == policy.ALLOW
