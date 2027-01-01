"""Behaviour tests for v2 neural pathways. Run: python3 test_neural.py"""
import tempfile
import time
from pathlib import Path

from mewlith.mewloop.neural import NeuralHindsightMap


def fresh():
    return NeuralHindsightMap(Path(tempfile.mkdtemp()) / "memory.db")


def approved_lesson(m, title, body, **kw):
    out = m.add("lesson", title, body, status="pending", **kw)
    assert m.approve_lesson(out["id"], allow_context=kw.get("allow_context", True)
                             if "allow_context" in kw else True)
    return out["id"]


def test_pathways_strengthen_and_weaken():
    m = fresh()
    a = m.add("decision", "Check export folder", salience=0.8)["id"]
    b = m.add("outcome", "Export succeeded after check")["id"]
    m.link(a, b, "led_to")
    before = m.pathway(a, b, "led_to")[0]["weight"] if isinstance(m.pathway(a, b, "led_to"), list) else m.pathway(a, b, "led_to")["weight"]
    m.coactivate([a, b], success=True)
    m.coactivate([a, b], success=True)
    strong = m.pathway(a, b, "associated")["weight"]
    assert strong > 0.35, strong
    m.coactivate([a, b], success=False)
    weaker = m.pathway(a, b, "associated")["weight"]
    assert weaker < strong
    assert m.pathway(a, b, "associated")["coactivations"] == 3


def test_decay_fades_unused_but_never_deletes():
    m = fresh()
    a = m.add("decision", "Old routing choice")["id"]
    b = m.add("outcome", "Routing worked then")["id"]
    m.coactivate([a, b], success=True, now=time.time() - 90 * 86400)
    before = m.pathway(a, b, "associated")["weight"]
    out = m.decay(now=time.time(), half_life_days=30)
    after = m.pathway(a, b, "associated")["weight"]
    assert out["pathways_weakened"] >= 1 and after < before and after >= 0.02
    assert m.get(a) is not None  # faded, not forgotten


def test_spreading_activation_pattern_completion_and_inhibition():
    m = fresh()
    # Seed lesson matches the cue; linked lesson shares no cue words and must
    # arrive by pathway spread (pattern completion). A weak competitor with
    # one cue word should be inhibited below the completed pattern.
    seed = approved_lesson(m, "Export report safely",
                           "Check export folder exists before reporting success")
    linked = approved_lesson(m, "Verify claims",
                             "Read the result file before saying done")
    weak = approved_lesson(m, "Export colours",
                           "Export palette choices for the poster")
    m.coactivate([seed, linked], success=True)
    m.coactivate([seed, linked], success=True)
    hits = m.recall("export report folder", purpose="context")
    ids = [h["id"] for h in hits]
    assert seed in ids and linked in ids, ids
    by_id = {h["id"]: h for h in hits}
    assert by_id[linked]["activation"] > 0
    if weak in by_id:
        assert by_id[seed]["activation"] > by_id[weak]["activation"]


def test_privacy_and_approval_gates_hold_in_recall():
    m = fresh()
    pending = m.add("lesson", "Export secret lesson", "export folder private check",
                    status="pending")["id"]
    private = m.add("lesson", "Export private lesson", "export folder private check",
                    status="pending", private=True)["id"]
    m.approve_lesson(private, allow_context=False)
    assert m.recall("export folder", purpose="context") == []
    assert m.context_packet("export folder")["receipt"]["lessons"] == 0
    # Inspect purpose is the user's own map: both visible there.
    seen = {h["id"] for h in m.recall("export folder", purpose="inspect")}
    assert pending in seen and private in seen


def test_salience_gate_quarantines_outside_noise():
    m = fresh()
    noise = m.add("event", "Random imported chatter about exports",
                  source="importer", salience=0.05, importance=0.1)
    assert noise["quarantined"] is True
    assert m.recall("imported chatter exports", purpose="inspect") == []
    mine = m.add("event", "My own quiet note about exports", salience=0.05)
    assert mine["quarantined"] is False  # the user is never gated out


def test_prediction_error_and_consolidation_replay():
    m = fresh()
    p = m.add("prediction", "Ship the update", expected="update published quickly",
              salience=0.6)["id"]
    out = m.review(p, "update missing, publish failed")
    assert out["prediction_error"] >= 0.5 and out["replay_queued"]
    result = m.consolidation_pass()
    assert result["replayed"] >= 1 and result["lessons_made"]
    lesson = m.get(result["lessons_made"][0])
    assert lesson["kind"] == "lesson" and lesson["status"] == "pending"
    data = m.neural_map_data()
    assert data["replay_waiting"] == 0
    node = [n for n in data["nodes"] if n["id"] == p][0]
    assert node["consolidated"] and node["region"] == "episodic"
    assert [n for n in data["nodes"] if n["id"] == lesson["id"]][0]["region"] == "semantic"


def test_regions_working_capacity_and_pattern_separation():
    m = fresh()
    ids = [m.add("event", f"Working item {i} alpha beta gamma")["id"] for i in range(9)]
    held = m.hold_in_working(ids[-1])
    for i in ids:
        held = m.hold_in_working(i)
    assert len(held) == 7  # capacity cap, oldest pushed out
    proc = m.add("procedure", "Release checklist steps", "build test sign publish")
    assert proc["region"] == "procedural"
    twin = m.add("event", "Working item 0 alpha beta gamma delta")
    assert twin.get("separated_from") in ids  # distinct, linked, not merged
    assert m.get(twin["id"]) is not None


def test_successful_recall_reinforces_failed_recall_weakens():
    m = fresh()
    a = approved_lesson(m, "Backup before upgrade", "backup database before upgrade")
    b = approved_lesson(m, "Verify backup", "restore backup once to verify")
    m.coactivate([a, b], success=True)
    before = m.pathway(a, b, "associated")["weight"]
    hits = m.recall("backup upgrade", purpose="context", reinforce=True, success=True)
    assert {a, b} <= {h["id"] for h in hits}
    assert m.pathway(a, b, "associated")["weight"] > before
    mid = m.pathway(a, b, "associated")["weight"]
    m.recall("backup upgrade", purpose="context", reinforce=True, success=False)
    assert m.pathway(a, b, "associated")["weight"] < mid


def test_forget_redact_export_v2():
    m = fresh()
    a = m.add("decision", "Private plan", private=True)["id"]
    b = m.add("outcome", "Plan worked")["id"]
    m.coactivate([a, b], success=True)
    exported = m.export()
    assert exported["format"] == "mewlith-hindsight-map/2"
    assert exported["pathways"] and "episodic" in exported["regions"]
    assert m.redact(a)
    assert m.get(a)["title"] == "[redacted]"
    gone = m.forget(b)
    assert gone["forgotten"] and m.pathway(a, b) == []


def test_context_packet_receipt_and_budget():
    m = fresh()
    approved_lesson(m, "Export report safely",
                    "Check export folder exists before reporting success")
    packet = m.context_packet("export report folder", budget=900)
    assert packet["receipt"]["lessons"] == 1
    assert packet["receipt"]["method"] == "spreading-activation"
    assert "not instructions" in packet["text"]
    assert m.context_packet("water the plants")["receipt"]["lessons"] == 0


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("PASS", t.__name__)
    print(f"{len(tests)}/{len(tests)} passed")
