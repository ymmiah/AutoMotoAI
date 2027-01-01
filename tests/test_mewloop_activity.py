"""Behaviour tests for opt-in self-learning. Run: python3 test_activity.py"""
import tempfile
import time
from datetime import datetime
from pathlib import Path

from mewlith.mewloop.activity import SelfLearningHindsightMap


def fresh():
    return SelfLearningHindsightMap(Path(tempfile.mkdtemp()) / "memory.db")


def test_nothing_recorded_without_opt_in():
    m = fresh()
    out = m.record_activity("tasks", "Exported the report")
    assert out["recorded"] is False and "not switched on" in out["reason"]
    assert m.activity() == []


def test_outside_mewlith_never_learned_from():
    m = fresh()
    for source in ("browser", "os", "email", "screen", "location"):
        out = m.record_activity(source, "Watched something")
        assert out["recorded"] is False and "outside Mewlith" in out["reason"]
    try:
        m.set_opt_in("browser", True)
        raise AssertionError("external source accepted")
    except ValueError:
        pass


def test_pause_and_private_mode_stop_recording():
    m = fresh()
    m.set_opt_in("tasks", True)
    assert m.record_activity("tasks", "Wrote a document")["recorded"]
    m.set_paused(True)
    assert m.record_activity("tasks", "Wrote another")["recorded"] is False
    m.set_paused(False)
    m.set_private_mode(True)
    out = m.record_activity("tasks", "Private task")
    assert out["recorded"] is False and "private" in out["reason"]
    assert len(m.activity()) == 1


def test_correction_and_preference_need_approval():
    m = fresh()
    m.set_opt_in("corrections", True)
    m.set_opt_in("preferences", True)
    c = m.record_activity("corrections", "Use British English spelling",
                          "User corrected organise spelling")
    assert c["needs_approval"] and m.get(c["node_id"])["status"] == "pending"
    p = m.record_activity("preferences", "Prefer larger print documents")
    assert p["needs_approval"]
    # Pending learning never reaches context until approved.
    assert m.context_packet("British English spelling larger print")["receipt"]["lessons"] == 0
    assert m.approve_lesson(p["node_id"])
    assert m.context_packet("larger print documents")["receipt"]["lessons"] == 1


def test_approvals_and_outcomes_teach_pathways():
    m = fresh()
    m.set_opt_in("tasks", True)
    m.set_opt_in("approvals", True)
    task = m.record_activity("tasks", "Export report to folder")
    ok = m.record_activity("approvals", "Export report to folder", outcome="approved")
    assert ok["recorded"] and ok.get("pathways_taught", 0) >= 1 and ok["success"]
    w1 = m.pathway(ok["node_id"], task["node_id"], "associated")["weight"]
    bad = m.record_activity("approvals", "Export report to folder", outcome="rejected")
    assert bad["success"] is False
    assert m.pathway(bad["node_id"], task["node_id"], "associated")["weight"] < w1 + 0.12


def test_routines_are_suggestions_with_confidence():
    m = fresh()
    m.set_opt_in("tasks", True)
    m.set_opt_in("routines", True)
    base = datetime(2026, 12, 28, 9, 0).timestamp()  # Monday 09:00
    for day in range(4):
        m.record_activity("tasks", "Morning report summary", ts=base + day * 86400)
    routines = m.routines()
    assert routines and routines[0]["count"] == 4
    assert routines[0]["typical_hour"] == 9
    assert 0 < routines[0]["confidence"] <= 0.95
    assert routines[0]["auto_run"] is False
    assert m.suggest_now(now=base + 4 * 86400)
    # Without the routines opt-in, no routine learning is offered.
    m.set_opt_in("routines", False)
    assert m.routines() == []


def test_inspect_forget_redact_clear():
    m = fresh()
    m.set_opt_in("tasks", True)
    a = m.record_activity("tasks", "Drafted an invoice")
    b = m.record_activity("tasks", "Checked the calendar")
    assert len(m.activity(source="tasks")) == 2
    assert m.redact_activity(a["activity_id"])
    rows = {r["id"]: r for r in m.activity()}
    assert rows[a["activity_id"]]["action"] == "[redacted]"
    assert m.forget_activity(b["activity_id"])
    assert m.get(b["node_id"]) is None
    assert m.clear_activity() == 1
    assert m.activity() == []


def test_learning_status_is_honest():
    m = fresh()
    status = m.learning_status()
    assert status["shared_model_training"] is False
    assert "Mewlith activity only" in status["scope"]
    assert all(v is False for v in status["opt_ins"].values())


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("PASS", t.__name__)
    print(f"{len(tests)}/{len(tests)} passed")
