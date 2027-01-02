"""Deleted-chat managed-copy retention: synthetic local scopes only."""
import hashlib
import io
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import artifact_retention, sandbox, server
from mewlith.artifact_catalog import ArtifactCatalog, CatalogError, _SCHEMA
from mewlith.conversations import Conversations
from mewlith.routes._common import TASKS

AUTH={"X-Mewlith-Token":server.SESSION_TOKEN}
BASE="/api/files/managed-retention"

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","1")
    monkeypatch.setenv("MEWLITH_MANAGED_RETENTION_EXPERIMENTAL","1")
    monkeypatch.setattr(artifact_retention,"_REVIEWS",{})
    return TestClient(server.app)


def create(c, name, raw, *, publish=True):
    scope=Conversations().create("Synthetic retention")["id"]
    aid=c.begin(scope,"fixture","synthetic",name)["artifact_id"]
    if publish:c.publish(scope,aid,io.BytesIO(raw))
    return scope,aid


def review(client,scope):
    res=client.post(BASE+"/review",headers=AUTH,json={"scope":scope})
    assert res.status_code==200,res.text
    return res.json()


def remove(client,scope,token):
    return client.post(BASE+"/remove",headers=AUTH,json={"scope":scope,"review_token":token,"confirmation":"REMOVE_MANAGED_COPIES"})


def test_retire_verified_copies_and_preserve_shared_original(client):
    c=ArtifactCatalog();shared=b"shared copy";unique=b"exclusive"
    scope,aid=create(c,"Shared.txt",shared)
    c.publish(scope,aid,io.BytesIO(unique),expected_revision=1)
    other,other_aid=create(c,"Other.txt",shared)
    original=sandbox.default_root()/"original.txt";original.parent.mkdir(parents=True,exist_ok=True);original.write_bytes(unique)
    assert client.post(BASE+"/review",headers=AUTH,json={"scope":scope}).status_code==409
    assert client.delete("/api/conversations/"+scope,headers=AUTH).json()["ok"]
    assert client.get(BASE,headers=AUTH).json()["scopes"]==[scope]
    plan=review(client,scope)
    assert plan["records"]==1 and plan["revisions"]==2 and plan["shared_blobs"]==1
    assert plan["exclusive_bytes"]==len(unique)
    r=remove(client,scope,plan["review_token"])
    assert r.status_code==200 and r.json()=={"records_removed":1,"blobs_removed":1,"shared_preserved":1,"already_missing":0,"pending":0,"workspace_originals_untouched":True}
    assert client.get(BASE,headers=AUTH).json()["scopes"]==[]
    assert original.read_bytes()==unique
    assert not (c.blobs/hashlib.sha256(unique).hexdigest()).exists()
    with c.open_verified(other,other_aid,revision=1) as stream:
        assert stream.read()==shared
    with pytest.raises(CatalogError):c.get(scope,aid)
    with pytest.raises(CatalogError):c.begin(scope,"late","fixture","late.txt")
    assert remove(client,scope,plan["review_token"]).status_code==409


def test_local_auth_flags_and_explicit_confirmation(client,monkeypatch):
    c=ArtifactCatalog();scope,_=create(c,"A.txt",b"one");Conversations().delete(scope)
    assert client.get(BASE).status_code==403
    lan=TestClient(server.app,client=("192.168.1.22",5000))
    assert lan.get(BASE,headers=AUTH).status_code in (401,403)
    monkeypatch.delenv("MEWLITH_MANAGED_RETENTION_EXPERIMENTAL")
    assert client.get(BASE,headers=AUTH).json()["enabled"] is False
    assert client.post(BASE+"/review",headers=AUTH,json={"scope":scope}).status_code==404
    monkeypatch.setenv("MEWLITH_MANAGED_RETENTION_EXPERIMENTAL","1")
    plan=review(client,scope)
    assert client.post(BASE+"/remove",headers=AUTH,json={"scope":scope,"review_token":plan["review_token"],"confirmation":"no"}).status_code==422
    assert c.list_scope(scope)["items"]
    assert client.post(BASE+"/review",headers=AUTH,json={"scope":"../outside"}).status_code==422
    assert client.post(BASE+"/review",headers=AUTH,json={"scope":"0"*12}).status_code==409
    monkeypatch.setattr(artifact_retention.time,"monotonic",lambda:plan["expires_in_seconds"]+10**9)
    assert remove(client,scope,plan["review_token"]).status_code==409
    assert c.list_scope(scope)["items"]


def test_stale_scope_review_never_removes_new_revision(client):
    c=ArtifactCatalog();scope,aid=create(c,"A.txt",b"one");Conversations().delete(scope)
    plan=review(client,scope)
    c.publish(scope,aid,io.BytesIO(b"two"),expected_revision=1)
    assert remove(client,scope,plan["review_token"]).status_code==409
    assert len(c.revisions(scope,aid))==2


def test_generating_or_active_scope_never_retired(client,monkeypatch):
    c=ArtifactCatalog();scope,aid=create(c,"In progress",b"one",publish=False);Conversations().delete(scope)
    assert review(client,scope)["blocked"]
    assert review(client,scope)["review_token"] is None
    c.publish(scope,aid,io.BytesIO(b"one"))
    plan=review(client,scope)
    monkeypatch.setattr(TASKS,"active_for_conversation",lambda x:x==scope)
    assert remove(client,scope,plan["review_token"]).status_code==409
    assert c.get(scope,aid)["state"]=="ready"


def test_failed_physical_cleanup_retries_and_preserves_new_shared_copy(client,monkeypatch):
    c=ArtifactCatalog();raw=b"unique for now";scope,_=create(c,"File.txt",raw);Conversations().delete(scope)
    blob=c.blobs/hashlib.sha256(raw).hexdigest()
    real=Path.unlink
    with monkeypatch.context() as m:
        def fail_one(path,*args,**kwargs):
            if path==blob:raise PermissionError("fixture open handle")
            return real(path,*args,**kwargs)
        m.setattr(Path,"unlink",fail_one)
        r=remove(client,scope,review(client,scope)["review_token"])
        assert r.status_code==200 and r.json()["pending"]==1 and blob.is_file()
    # Later a different conversation uses the same content. Retry must never
    # unlink the shared physical data, even after the previous records are gone.
    other,aid=create(c,"Later.txt",raw)
    plan=review(client,scope)
    assert plan["records"]==0 and plan["pending"]==1 and plan["shared_blobs"]==1
    r=remove(client,scope,plan["review_token"])
    assert r.status_code==200 and r.json()["pending"]==0 and blob.is_file()
    with c.open_verified(other,aid,revision=1) as stream: assert stream.read()==raw


def test_pending_cleanup_retries_exact_blob_and_nothing_else(client,monkeypatch):
    c=ArtifactCatalog();raw=b"unique";scope,_=create(c,"File.txt",raw);Conversations().delete(scope)
    blob=c.blobs/hashlib.sha256(raw).hexdigest()
    unrelated=c.blobs/"not-part-of-retention";unrelated.write_bytes(b"keep")
    real=Path.unlink
    with monkeypatch.context() as m:
        def fail_one(path,*args,**kwargs):
            if path==blob:raise PermissionError("fixture open handle")
            return real(path,*args,**kwargs)
        m.setattr(Path,"unlink",fail_one)
        assert remove(client,scope,review(client,scope)["review_token"]).json()["pending"]==1
    assert remove(client,scope,review(client,scope)["review_token"]).json()["pending"]==0
    assert not blob.exists() and unrelated.read_bytes()==b"keep"


def test_v1_database_migrates_without_losing_artifact(client):
    c=ArtifactCatalog();scope,aid=create(c,"Versioned.txt",b"original")
    # Simulate the exact v1 schema before the additive v2 migration.
    with sqlite3.connect(c.db) as db:
        db.execute("DROP TABLE retention_queue")
        db.execute("DROP TABLE retired_scope")
        db.execute("PRAGMA user_version=1")
    migrated=ArtifactCatalog()
    with sqlite3.connect(migrated.db) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0]==2
    with migrated.open_verified(scope,aid,revision=1) as fh:assert fh.read()==b"original"


def test_corrupted_same_size_blob_is_never_erased(client):
    c=ArtifactCatalog();raw=b"original";scope,_=create(c,"File.txt",raw);Conversations().delete(scope)
    blob=c.blobs/hashlib.sha256(raw).hexdigest()
    blob.write_bytes(b"tampered")
    plan=review(client,scope)
    result=remove(client,scope,plan["review_token"]).json()
    assert result["pending"]==1 and result["blobs_removed"]==0
    assert blob.read_bytes()==b"tampered"
    assert c.clean_orphans()["removed"]==0
    # Explicit review after restoring exact synthetic bytes can finish cleanup.
    blob.write_bytes(raw)
    assert remove(client,scope,review(client,scope)["review_token"]).json()["pending"]==0
    assert not blob.exists()
