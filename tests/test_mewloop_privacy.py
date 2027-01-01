"""Security regressions using disposable databases and synthetic values."""
from contextlib import closing
import json
from unittest.mock import patch
import pytest

from mewlith.mewloop.learnloop import LearnLoopMap
from mewlith.mewloop.evaluate import evaluate


def test_refused_sources_and_private_mode_do_not_persist_rejected_input(tmp_path):
    m = LearnLoopMap(tmp_path / "memory.db")
    marker = "private synthetic marker"
    assert not m.ingest_event("external", "unknown", {"detail": marker})["recorded"]
    assert not m.ingest_event("chat", "correction_made", {"detail": marker})["recorded"]
    m.set_consent("chat", "corrections", True)
    m.set_private_mode(True)
    assert not m.ingest_event("chat", "correction_made", {"detail": marker})["recorded"]
    assert not m.ingest_event("external", "unknown", {"detail": marker})["recorded"]
    assert m.dead_letters() == []
    assert m.learn_status()["events"] == 0


def test_deadletter_only_keeps_sifted_fields_and_redacts_legacy(tmp_path):
    db = tmp_path / "memory.db"
    m = LearnLoopMap(db)
    m.set_consent("chat", "corrections", True)
    # Missing title forces a failure after Sift. The unapproved field and
    # synthetic credential must never reach the replay tray.
    out = m.ingest_event("chat", "correction_made", {
        "detail": 'password="synthetic secret" and safe text',
        "arbitrary": "private dropped marker"})
    assert out["dead_letter"] and not out["recorded"]
    raw = m.dead_letters()[0]["raw"]
    assert "safe text" in raw
    assert "synthetic secret" not in raw and "private dropped marker" not in raw
    assert set(json.loads(raw)) == {"detail"}
    with closing(m._conn()) as c, c:
        c.execute("DELETE FROM hindsight_settings WHERE key=?", ("learn_deadletter_redacted_v1",))
        c.execute("INSERT INTO learn_deadletter(ts,module,event_type,reason,raw) VALUES (?,?,?,?,?)",
                  (1, "old private source", "old private event",
                   "old private reason", '{"detail":"old private payload"}'))
    reopened = LearnLoopMap(db)
    assert all(row["raw"] == "" for row in reopened.dead_letters())
    assert "old private" not in json.dumps(reopened.dead_letters())
    assert reopened.replay_dead_letters()["unreplayable"] == 2


def test_consent_revoked_before_storage_is_respected(tmp_path):
    m = LearnLoopMap(tmp_path / "memory.db")
    m.set_consent("chat", "corrections", True)
    from mewlith.mewloop import learnloop
    original = learnloop._sift

    def revoke(payload, fields):
        m.set_consent("chat", "corrections", False)
        return original(payload, fields)

    with patch.object(learnloop, "_sift", side_effect=revoke):
        result = m.ingest_event("chat", "correction_made", {"title": "synthetic"})
    assert not result["recorded"] and "TraceGate" in result["reason"]
    assert m.learn_status()["events"] == 0 and not m.dead_letters()


def test_context_paths_deny_stale_private_or_inactive_lessons(tmp_path):
    m = LearnLoopMap(tmp_path / "memory.db")
    node = m.add("lesson", "Fixture blue colour", "Fixture blue colour preference",
                 status="approved")["id"]
    m.approve_lesson(node)
    m._set_validity(node, lifecycle="active", valid_from=0)
    m.set_mode("active")
    assert m.context_packet("blue colour")["receipt"]["ids"] == [node]
    assert m.what_if("blue colour", without_ids=[node])["after_ids"] == []
    m.set_mode("shadow")
    assert m.context_packet("blue colour")["text"] == ""
    assert m.what_if("blue colour")["after_ids"] == []
    m.set_mode("active")
    m.set_private_mode(True)
    assert not m.context_portions("blue colour")["text"]
    m.set_private_mode(False)
    for field in ("retention_until", "revalidate_by"):
        m._set_validity(node, **{field: 10})
        assert not m.context_portions("blue colour", now=11)["text"]
        m._set_validity(node, **{field: None})
    m.update(node, private=True)
    assert not m.context_packet("blue colour")["text"]
    assert evaluate(m, [{"cue":"blue colour", "relevant_ids":[node]}])["privacy_leakage"] == 0


def test_context_rechecks_a_concurrent_mode_switch(tmp_path):
    m = LearnLoopMap(tmp_path / "memory.db")
    node = m.add("lesson", "Fixture blue colour", "Fixture blue colour preference",
                 status="approved")["id"]
    m.approve_lesson(node)
    m._set_validity(node, lifecycle="active")
    m.set_mode("active")
    original = m._scan

    def switch(*args, **kwargs):
        m.set_mode("shadow")
        return original(*args, **kwargs)

    with patch.object(m, "_scan", side_effect=switch):
        assert not m.context_portions("blue colour")["text"]


def test_import_preflight_and_consent_pair_validation(tmp_path):
    m = LearnLoopMap(tmp_path / "memory.db")
    with pytest.raises(ValueError):
        m.set_consent("files", "preferences", True)
    assert "preferences" not in m.consent()["files"]
    for data in ({"facts": "not an array"},
                 {"facts": ["valid first", 5]},
                 {"facts": ["valid first", {"title": 5, "text": "invalid"}]}):
        with pytest.raises(ValueError):
            m.import_memory_export(data)
        assert not m.search("")


def test_sift_redacts_before_truncation_and_drops_nested_inputs():
    from mewlith.mewloop.learnloop import _sift
    prefix = "a" * 474
    text = prefix + ' password="synthetic-secret-spans-the-cap"'
    result = _sift({"detail": text, "title": {"password": "nested secret"}},
                   ("title", "detail"))
    assert "title" not in result
    assert "synthetic-secret" not in result["detail"]
    assert len(result["detail"]) <= 500


def test_manually_approved_lesson_is_sifted_at_model_boundary(tmp_path):
    m = LearnLoopMap(tmp_path / "memory.db")
    m.set_mode("active")
    node = m.add("lesson", "Fixture integration note",
                 'Fixture integration note, contact person@example.test.',
                 status="approved")["id"]
    m.approve_lesson(node)
    m._set_validity(node, lifecycle="active")
    packet = m.context_packet("fixture integration")
    assert packet["receipt"]["ids"] == [node]
    assert "person@example.test" not in packet["text"]
    assert "[email hidden]" in packet["text"]
