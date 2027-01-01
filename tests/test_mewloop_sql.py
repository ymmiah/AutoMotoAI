"""Regression for the fixed, parameter-bound MewLoop SQL statements."""
from contextlib import closing

from mewlith.mewloop.learnloop import LearnLoopMap


def test_partial_update_keeps_unsupplied_fields(tmp_path):
    memory = LearnLoopMap(tmp_path / "memory.db")
    node = memory.add("lesson", "Original title", "Original body",
                      status="pending", private=True, confidence=0.3,
                      tags="original")["id"]
    marker = "Owner's quoted text; SELECT is ordinary prose."
    assert memory.update(node, body=marker, private=False, unknown_field="ignore")
    result = memory.get(node)
    assert result["body"] == marker
    assert result["private"] == 0
    assert result["title"] == "Original title"
    assert result["tags"] == "original"
    assert result["status"] == "pending"
    assert result["confidence"] == 0.3
    assert not memory.update(node, unknown_field="ignore")
    assert not memory.update(999999, title="missing")


def test_validity_can_explicitly_clear_nullable_field(tmp_path):
    memory = LearnLoopMap(tmp_path / "memory.db")
    node = memory.add("lesson", "A lesson")["id"]
    memory._set_validity(node, valid_from=10, valid_to=20, lifecycle="active", hold=1)
    memory._set_validity(node, valid_to=None, hold=0)
    validity = memory.validity(node)
    assert validity["valid_to"] is None
    assert validity["valid_from"] == 10
    assert validity["lifecycle"] == "active"
    assert validity["hold"] == 0


def test_aggregate_filters_and_cache_keep_exact_counts(tmp_path):
    memory = LearnLoopMap(tmp_path / "memory.db")
    a = memory.add("lesson", "One", status="pending", private=True)["id"]
    b = memory.add("lesson", "Two", status="approved")["id"]
    c = memory.add("decision", "Three", status="pending")["id"]
    memory.set_position(a, -0.1, -0.1)
    memory.set_position(b, 0.9, 0.9)
    memory.set_position(c, 1.1, 1.1)
    with closing(memory._conn()) as conn, conn:
        conn.executemany("UPDATE hindsight_nodes SET created=? WHERE id=?",
                         [(10, a), (20, b), (30, c)])
    full = memory.aggregate(cell=0.25)
    assert full["total"] == full["represented"] == 3
    assert any(row["gx"] == -1 and row["gy"] == -1 for row in full["clusters"])
    limited = memory.aggregate(cell=0.25, limit=1)
    assert limited["total"] == 3 and limited["represented"] == 1 and limited["truncated"]
    filtered = memory.aggregate(cell=0.25, kind="lesson", status="pending",
                                created_before=15, bounds=(0, 0, -1, -1))
    assert filtered["total"] == 1 and filtered["clusters"][0]["private_count"] == 1
    assert memory.aggregate(kind="lesson", status="approved")["total"] == 1
    assert memory.aggregate(created_before=15)["total"] == 1
    assert memory.aggregate(kind="unknown' literal")["total"] == 0
    assert memory.refresh_cluster_cache(cell=0.25)["represented"] == 3
    cached = memory.aggregate_cached(cell=0.25)
    assert cached["total"] == cached["represented"] == 3 and not cached["stale"]
    assert sorted(cached["clusters"], key=lambda r: (r["gx"], r["gy"])) == sorted(
        full["clusters"], key=lambda r: (r["gx"], r["gy"]))
