import hashlib
import io
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from mewlith import home, tenancy
from mewlith.artifact_catalog import ArtifactCatalog, CatalogError


def begin(catalog, key="request-1", scope="chat-1", name="report.pdf"):
    return catalog.begin(scope, key, "document_export", name)["artifact_id"]


def test_lifecycle_replay_and_restart():
    catalog = ArtifactCatalog()
    aid = begin(catalog)
    assert catalog.get("chat-1", aid)["revision"] is None
    catalog.progress("chat-1", aid, 50)
    catalog.progress("chat-1", aid, 50)
    raw = b"not a PDF, but actual managed bytes"
    result = catalog.publish("chat-1", aid, io.BytesIO(raw))
    assert result["state"] == "ready"
    assert result["revision"]["verification"] == "bytes_verified"
    assert result["revision"]["format_verified"] is False
    assert result["revision"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["revision"]["byte_size"] == len(raw)
    assert result["progress"] == 100
    assert "path" not in str(result.keys())
    assert catalog.publish("chat-1", aid, io.BytesIO(raw)) == result
    assert ArtifactCatalog().get("chat-1", aid) == result
    events = ArtifactCatalog().events("chat-1")
    assert [e["type"] for e in events] == ["artifact.created", "artifact.progress", "artifact.ready"]
    assert ArtifactCatalog().events("chat-1", after=events[0]["seq"], limit=1) == [events[1]]
    assert begin(catalog) == aid
    with ArtifactCatalog().open_verified("chat-1", aid, revision=1) as fh:
        assert fh.read() == raw


def test_versions_and_optimistic_conflict():
    catalog = ArtifactCatalog()
    aid = begin(catalog)
    catalog.publish("chat-1", aid, io.BytesIO(b"one"))
    result = catalog.publish("chat-1", aid, io.BytesIO(b"two"), expected_revision=1)
    assert result["revision"]["number"] == 2
    assert catalog.publish("chat-1", aid, io.BytesIO(b"two"), expected_revision=1) == result
    with pytest.raises(CatalogError, match="revision changed"):
        catalog.publish("chat-1", aid, io.BytesIO(b"stale"), expected_revision=1)
    with catalog.open_verified("chat-1", aid, revision=1) as first:
        assert first.read() == b"one"
    with catalog.open_verified("chat-1", aid, revision=2) as second:
        assert second.read() == b"two"
    assert [e["type"] for e in catalog.events("chat-1")] == ["artifact.created", "artifact.ready", "artifact.revised"]


def test_scope_and_tenant_isolation():
    a = tenancy.Tenant("a", "a", "user", home.home() / "tenant-a")
    b = tenancy.Tenant("b", "b", "user", home.home() / "tenant-b")
    with tenancy.use(a):
        catalog_a = ArtifactCatalog()
        aid = begin(catalog_a)
        catalog_a.publish("chat-1", aid, io.BytesIO(b"private"))
        with pytest.raises(CatalogError, match="not found"):
            catalog_a.get("chat-2", aid)
        with pytest.raises(CatalogError, match="not found"):
            catalog_a.publish("chat-2", aid, io.BytesIO(b"x"))
        assert catalog_a.events("chat-2") == []
    with tenancy.use(b):
        catalog_b = ArtifactCatalog()
        assert catalog_b.events("chat-1") == []
        with pytest.raises(CatalogError, match="not found"):
            catalog_b.get("chat-1", aid)
        with pytest.raises(CatalogError, match="tenant changed"):
            catalog_a.get("chat-1", aid)


def test_failed_cancelled_and_progress_are_honest():
    catalog = ArtifactCatalog(max_bytes=8)
    aid = begin(catalog)
    catalog.progress("chat-1", aid, 20)
    with pytest.raises(CatalogError):
        catalog.progress("chat-1", aid, 19)
    with pytest.raises(CatalogError):
        catalog.progress("chat-1", aid, 100)
    with pytest.raises(CatalogError, match="size limit"):
        catalog.publish("chat-1", aid, io.BytesIO(b"123456789"))
    assert catalog.get("chat-1", aid)["state"] == "generating"
    assert not list(catalog.blobs.iterdir())
    result = catalog.fail("chat-1", aid, "size_limit")
    assert result["state"] == "failed" and result["revision"] is None
    with pytest.raises(CatalogError, match="not publishable"):
        catalog.publish("chat-1", aid, io.BytesIO(b"ok"))
    aid2 = begin(catalog, key="cancel")
    assert catalog.fail("chat-1", aid2, "cancelled")["state"] == "cancelled"
    assert not list(catalog.blobs.iterdir())


@pytest.mark.parametrize("name", ["../x.pdf", "a/b", "a\\b", "C:x", "a\nfile", ".", "..", " extra "])
def test_reject_path_as_display_name(name):
    with pytest.raises(CatalogError):
        begin(ArtifactCatalog(), name=name)


def test_unknown_extensions_and_many_outputs_are_not_truncated():
    c = ArtifactCatalog()
    ids = {begin(c, key=f"key-{i}", name=f"file-{i}.custom") for i in range(36)}
    events = c.events("chat-1", limit=500)
    assert len(ids) == len(events) == 36
    assert all(e["artifact"]["state"] == "generating" for e in events)
    with pytest.raises(CatalogError, match="conflict"):
        begin(c, key="key-0", name="different.ext")


def test_content_tampering_missing_and_repair_are_detected():
    c = ArtifactCatalog()
    aid = begin(c)
    r = c.publish("chat-1", aid, io.BytesIO(b"real"))
    blob = c.blobs / r["revision"]["sha256"]
    blob.write_bytes(b"fake")
    with pytest.raises(CatalogError, match="integrity"):
        with c.open_verified("chat-1", aid, revision=1):
            pass
    blob.unlink()
    with pytest.raises(CatalogError, match="unavailable"):
        with c.open_verified("chat-1", aid, revision=1):
            pass
    # Identical producer replay restores bytes and does not add an event.
    c.publish("chat-1", aid, io.BytesIO(b"real"))
    with c.open_verified("chat-1", aid, revision=1) as fh:
        assert fh.read() == b"real"
    assert len(c.events("chat-1")) == 2


def test_blob_symlink_refused(tmp_path):
    c = ArtifactCatalog()
    aid = begin(c)
    r = c.publish("chat-1", aid, io.BytesIO(b"same"))
    blob = c.blobs / r["revision"]["sha256"]
    target = tmp_path / "outside"
    target.write_bytes(b"same")
    blob.unlink()
    try:
        blob.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    with pytest.raises(CatalogError, match="Unsafe"):
        with c.open_verified("chat-1", aid, revision=1):
            pass


def test_concurrent_begin_and_publish_are_idempotent():
    c = ArtifactCatalog()
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(lambda _: begin(c), range(12)))
    assert len(set(ids)) == 1
    aid = ids[0]
    with ThreadPoolExecutor(max_workers=6) as pool:
        copies = list(pool.map(lambda _: c.publish("chat-1", aid, io.BytesIO(b"content")), range(12)))
    assert all(copy["revision"]["number"] == 1 for copy in copies)
    assert len(c.events("chat-1")) == 2


def test_unknown_schema_refuses_without_rewriting():
    c = ArtifactCatalog()
    with sqlite3.connect(c.db) as db:
        db.execute("PRAGMA user_version=99")
    with pytest.raises(CatalogError, match="Unsupported"):
        ArtifactCatalog()
    with sqlite3.connect(c.db) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 99


def test_durable_catalog_pages_and_watermark():
    c = ArtifactCatalog()
    ids = {c.begin("chat-1", str(i), "studio", f"{i}.data", task_id="task1")["artifact_id"] for i in range(36)}
    begin(c, scope="other-chat")
    all_ids = set()
    cursor = None
    watermark = None
    while True:
        page = ArtifactCatalog().list_scope("chat-1", after_id=cursor, limit=7)
        if watermark is None:
            watermark = page["event_watermark"]
        assert all(i["task_id"] == "task1" for i in page["items"])
        all_ids.update(i["artifact_id"] for i in page["items"])
        cursor = page["next_id"]
        if cursor is None:
            break
    assert all_ids == ids
    new_id = c.begin("chat-1", "new", "studio", "new.data", task_id="task2")["artifact_id"]
    replay = c.events("chat-1", after=watermark)
    assert [e["artifact"]["artifact_id"] for e in replay] == [new_id]


def test_quota_and_record_revision_limits(monkeypatch):
    from mewlith import artifact_catalog as ac
    monkeypatch.setattr(ac, "MAX_CATALOG_BYTES", 6)
    monkeypatch.setattr(ac, "MAX_RECORDS", 2)
    monkeypatch.setattr(ac, "MAX_REVISIONS", 1)
    c=ArtifactCatalog()
    a=begin(c,key="a")
    b=begin(c,key="b")
    with pytest.raises(CatalogError,match="record limit"):
        begin(c,key="c")
    c.publish("chat-1",a,io.BytesIO(b"1234"))
    c.publish("chat-1",b,io.BytesIO(b"1234"))
    with pytest.raises(CatalogError,match="quota"):
        c.publish("chat-1",b,io.BytesIO(b"5678"),expected_revision=1)
    with pytest.raises(CatalogError,match="revision limit"):
        c.publish("chat-1",a,io.BytesIO(b"12"),expected_revision=1)
    assert len(list(c.blobs.iterdir())) == 1


def test_orphan_cleanup_preserves_unknown_and_referenced():
    c=ArtifactCatalog()
    aid=begin(c)
    result=c.publish("chat-1",aid,io.BytesIO(b"keep"))
    ref=c.blobs/result["revision"]["sha256"]
    orphan=c.blobs/("a"*64)
    orphan.write_bytes(b"orphan")
    staging=c.blobs/".staging-abandoned"
    staging.write_bytes(b"staging")
    unknown=c.blobs/"unknown"
    unknown.write_bytes(b"untouched")
    assert c.clean_orphans() == {"removed":2,"skipped":1}
    assert ref.read_bytes()==b"keep" and unknown.read_bytes()==b"untouched"


def test_recover_interrupted_only_known_stale_tasks():
    import time
    c=ArtifactCatalog()
    stale=c.begin("chat-1","a","studio","a",task_id="stale")["artifact_id"]
    live=c.begin("chat-1","b","studio","b",task_id="live")["artifact_id"]
    direct=c.begin("chat-1","c","studio","c")["artifact_id"]
    assert c.recover_interrupted({"live"},older_than=time.time()+1)==1
    assert c.get("chat-1",stale)["failure_code"]=="interrupted"
    assert c.get("chat-1",live)["state"]=="generating"
    assert c.get("chat-1",direct)["state"]=="generating"


def test_blob_hardlink_refused(tmp_path):
    import os
    c=ArtifactCatalog()
    aid=begin(c)
    r=c.publish("chat-1",aid,io.BytesIO(b"same"))
    blob=c.blobs/r["revision"]["sha256"]
    linked=tmp_path/"link"
    try:
        os.link(blob,linked)
    except OSError:
        pytest.skip("hardlinks unavailable")
    with pytest.raises(CatalogError,match="Unsafe"):
        with c.open_verified("chat-1",aid,revision=1):
            pass
