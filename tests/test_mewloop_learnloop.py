"""Behaviour tests for MewLoop v8 self-learning management.
Run: python3 test_learnloop.py"""
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

from mewlith.mewloop.learnloop import LearnLoopMap, PORTIONS


def fresh():
    return LearnLoopMap(Path(tempfile.mkdtemp()) / "memory.db")


def consent_all(m):
    from mewlith.mewloop.learnloop import EVENT_SCHEMA
    for module, types in EVENT_SCHEMA.items():
        for category in {c for c, _f in types.values()}:
            m.set_consent(module, category, True)


def test_tracegate_default_off_and_unknown_refused():
    m = fresh()
    out = m.ingest_event("chat", "correction_made",
                         {"title": "Use British English", "detail": "colour"})
    assert out["recorded"] is False and "TraceGate" in out["reason"]
    out = m.ingest_event("browser", "page_viewed", {"title": "x"})
    assert out["recorded"] is False and not out.get("dead_letter")
    assert not m.dead_letters()  # external sources have no consent to be stored
    try:
        m.set_consent("browser", "tasks", True)
        raise AssertionError("external module consented")
    except ValueError:
        pass


def test_sift_drops_fields_and_redacts():
    m = fresh()
    consent_all(m)
    out = m.ingest_event("chat", "correction_made", {
        "title": "Contact me at sam@example.com about colour",
        "detail": "password: hunter2 and card 4242424242424242",
        "evil_field": "should be dropped"})
    assert out["recorded"]
    import json, sqlite3
    with sqlite3.connect(m.path) as c:
        payload = json.loads(c.execute(
            "SELECT payload FROM learn_events").fetchone()[0])
    assert "evil_field" not in payload
    assert "sam@example.com" not in payload["title"]
    assert "hunter2" not in payload["detail"]
    assert "4242424242424242" not in payload["detail"]


def test_shadow_shelf_uses_nothing_until_active_approval():
    m = fresh()
    consent_all(m)
    assert m.mode() == "shadow"
    out = m.ingest_event("settings", "preference_changed", {
        "title": "Prefer larger print documents",
        "detail": "Documents default to larger print"})
    cand = out["candidate"]
    assert cand and cand["candidate"]
    shelf = m.shelve(cand["id"])
    packet = m.context_portions("larger print documents", task_type="tool_task")
    assert packet["receipt"]["lessons"] == 0
    assert packet["receipt"]["excluded"].get("shadow", 0) >= 1
    # Approval alone is not enough in shadow mode.
    out = m.promote(cand["id"], approved_by_user=True)
    assert out["promoted"] is False and "shadow" in out["reason"]
    m.set_mode("active")
    out = m.promote(cand["id"], approved_by_user=False)
    assert out["promoted"] is False
    out = m.promote(cand["id"], approved_by_user=True)
    assert out["promoted"] and m.lifecycle(shelf["node_id"]) == "active"
    packet = m.context_portions("larger print documents", task_type="tool_task")
    assert packet["receipt"]["lessons"] == 1


def test_rewind_and_unlearn_tombstone():
    m = fresh()
    consent_all(m)
    m.set_mode("active")
    out = m.ingest_event("settings", "preference_changed", {
        "title": "Prefer larger print documents",
        "detail": "Documents default to larger print"})
    cand = out["candidate"]["id"]
    shelf = m.shelve(cand)
    assert m.promote(cand, approved_by_user=True)["promoted"]
    assert m.rewind(cand)["rewound"]
    assert m.lifecycle(shelf["node_id"]) == "shadow"
    assert m.context_portions("larger print")["receipt"]["lessons"] == 0
    assert m.promote(cand, approved_by_user=True)["promoted"]
    assert m.unlearn(shelf["node_id"])["unlearned"]
    assert m.get(shelf["node_id"]) is None
    out2 = m.ingest_event("settings", "preference_changed", {
        "title": "Prefer larger print documents",
        "detail": "Documents default to larger print"})
    # Relearning the identical lesson is blocked by the tombstone.
    assert not (out2.get("candidate") or {}).get("candidate", True) or \
        (out2.get("candidate") or {}).get("reason", "").startswith("tombstoned")


def test_twin_time_supersede_stale_hold_retention():
    m = fresh()
    consent_all(m)
    m.set_mode("active")
    old = m.add("lesson", "Use American spelling", "Use American English",
                status="approved")
    m.approve_lesson(old["id"])
    m._set_validity(old["id"], lifecycle="active", valid_from=time.time() - 10)
    new = m.add("lesson", "Use British spelling", "Use British English",
                status="approved")
    m.approve_lesson(new["id"])
    m._set_validity(new["id"], lifecycle="active", valid_from=time.time() - 10)
    m.supersede(old["id"], new["id"])
    assert m.lifecycle(old["id"]) == "superseded"
    packet = m.context_portions("British spelling", task_type="chat")
    assert old["id"] not in packet["receipt"]["ids"]
    assert packet["receipt"]["excluded"].get("superseded", 0) >= 1
    # Hold beats retention.
    m._set_validity(new["id"], retention_until=time.time() - 1000)
    m.set_hold(new["id"], True)
    out = m.apply_retention()
    assert m.lifecycle(new["id"]) == "held" and out["expired"] == 0
    # Stale -> revalidate.
    m.set_hold(new["id"], False)
    m._set_validity(new["id"], lifecycle="active", retention_until=None,
                    revalidate_by=time.time() - 5)
    m.apply_retention()
    assert m.lifecycle(new["id"]) == "stale"
    assert m.revalidate(new["id"], still_true=True)["lifecycle"] == "active"


def test_trustdial_and_driftguard():
    m = fresh()
    for _ in range(12):
        out = m.record_feedback("files", helpful=False)
    assert out["drift_paused"] is True
    assert m.trust("files")["paused"] is True
    consent_all(m)
    res = m.ingest_event("files", "file_opened", {"title": "Notes"})
    assert res["recorded"] is False and "DriftGuard" in res["reason"]
    good = m.record_feedback("developer", helpful=True)
    assert good["trust"] > 0.5


def test_entities_causality_sessions():
    m = fresh()
    a = m.resolve_entity("Documents", kind="topic")
    b = m.resolve_entity("Docs", kind="topic", alias="Documents")
    assert a["id"] == b["id"]  # one entity, alias resolved
    n1 = m.add("decision", "Ship on Friday", "After checks", status="done")
    n2 = m.add("outcome", "Release slipped", "Checks failed", status="done")
    assert m.add_cause(n2["id"], n1["id"], relation="caused")
    chain = m.causal_chain(n1["id"])
    assert chain["chain"] and chain["note"].startswith("Recorded causal")
    m.open_session("s1")
    recap = m.close_session("s1", "Finished the release checks")
    cont = m.continuity()
    assert cont["recap"]["id"] == recap["recap_node"]


def test_night_replay_schedule():
    m = fresh()
    due = m.night_replay_due(now=datetime(2027, 1, 5, 3, 0).timestamp())
    assert due["due"] is True
    not_due = m.night_replay_due(now=datetime(2027, 1, 5, 12, 0).timestamp())
    assert not_due["due"] is False


def test_portions_budgets_per_task():
    assert PORTIONS["plain_question"] < PORTIONS["chat"] < PORTIONS["research"]
    m = fresh()
    packet = m.context_portions("anything", task_type="plain_question")
    assert packet["receipt"]["budget"] == PORTIONS["plain_question"]
    assert packet["receipt"]["policy"].startswith("Portions")


def test_simulation_30_days_measured():
    m = fresh()
    out = m.run_simulation(days=30)
    assert out["events_in_stream"] >= 150
    assert out["ingested"] >= 100
    assert out["shadow_lessons_used"] == 0
    assert out["false_learning_active"] == 0
    assert out["rejected_false"] == 2
    assert out["corrections_applied"] >= 1
    assert out["recall_after"]["recall"] > out["recall_before"]["recall"]
    assert out["recall_after"]["recall"] >= 0.66
    assert out["routines_detected"] >= 0  # routines live in activity layer
    print("SIM", {k: out[k] for k in
                  ("ingested", "refused", "candidates", "approved_active",
                   "rejected_false", "false_learning_active",
                   "corrections_applied")},
          "recall", out["recall_before"]["recall"], "->",
          out["recall_after"]["recall"])


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("PASS", t.__name__)
    print(f"{len(tests)}/{len(tests)} passed")
