"""External-copy handoff: actual scoped byte verification and conservative naming."""
import hashlib
import io
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from mewlith import server
from mewlith.artifact_catalog import ArtifactCatalog
from mewlith.artifact_external import external_copy_info
from mewlith.conversations import Conversations

AUTH={"X-Mewlith-Token":server.SESSION_TOKEN}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","1")
    monkeypatch.setenv("MEWLITH_OFFLINE","1")
    return TestClient(server.app)


def artifact(name,first=b"first"):
    cid=Conversations().create("Synthetic handoff")["id"]
    c=ArtifactCatalog()
    aid=c.begin(cid,"fixture","synthetic",name)["artifact_id"]
    c.publish(cid,aid,io.BytesIO(first))
    return c,cid,aid,f"/api/conversations/{cid}/artifacts/{aid}"


def test_exact_old_and_latest_copy(client):
    c,cid,aid,base=artifact("Report.txt")
    c.publish(cid,aid,io.BytesIO(b"second"),expected_revision=1)
    filenames=[]
    for revision,raw in [(1,b"first"),(2,b"second")]:
        info=client.get(base+"/external-copy-info",headers=AUTH,params={"revision":revision})
        assert info.status_code==200
        data=info.json()
        sha=hashlib.sha256(raw).hexdigest()
        assert data["sha256"]==sha and data["revision"]==revision
        assert data["filename"]==f"Report-r{revision}-{sha[:12]}.txt"
        assert data["native_chooser_available"] is False and data["opens_application"] is False
        response=client.get(base+"/external-copy",headers=AUTH,params={"revision":revision})
        assert response.status_code==200 and response.content==raw
        assert response.headers["content-type"]=="application/octet-stream"
        assert response.headers["x-content-type-options"]=="nosniff"
        assert response.headers["x-mewlith-content-sha256"]==sha
        assert response.headers["x-mewlith-artifact-revision"]==str(revision)
        assert unquote(response.headers["content-disposition"]).endswith(data["filename"])
        filenames.append(data["filename"])
    assert len(set(filenames))==2
    assert client.get(base+"/external-copy",headers=AUTH,params={"revision":3}).status_code==404


@pytest.mark.parametrize("name",["payload.exe","macro.docm","source.html","launch.url","thing.custom","job.desktop","script.ps1","icon.svg"])
def test_unrecognised_and_active_neutral_suffix(client,name):
    raw=b"fixture only"
    _,_,_,base=artifact(name,raw)
    info=client.get(base+"/external-copy-info",headers=AUTH,params={"revision":1}).json()
    assert info["neutral_suffix"] and info["filename"].endswith(".download")
    result=client.get(base+"/external-copy",headers=AUTH,params={"revision":1})
    assert result.content==raw and result.headers["content-disposition"].endswith(".download")


def test_names_not_paths_or_control_characters():
    meta={"number":4,"sha256":"a"*64,"byte_size":12}
    for name in ["CON.txt","weird\u202e.exe","foo<bar>.pdf","./../evil.txt","..","a"*150+".txt"]:
        out=external_copy_info(name,meta)
        assert "/" not in out["filename"] and "\\" not in out["filename"] and "\u202e" not in out["filename"]
        assert len(out["filename"])<110
    assert external_copy_info("CON.txt",meta)["filename"].startswith("Artifact CON-")


def test_no_scope_auth_and_corruption(client):
    c,cid,aid,base=artifact("note.txt")
    for endpoint in ("/external-copy","/external-copy-info"):
        assert client.get(base+endpoint,params={"revision":1}).status_code==403
        other=Conversations().create("Other scope")["id"]
        assert client.get(f"/api/conversations/{other}/artifacts/{aid}"+endpoint,headers=AUTH,params={"revision":1}).status_code==404
    digest=c.revisions(cid,aid)[0]["sha256"]
    (c.blobs/digest).write_bytes(b"wrong")
    response=client.get(base+"/external-copy",headers=AUTH,params={"revision":1})
    assert response.status_code==409 and b"wrong" not in response.content


def test_disabled(client,monkeypatch):
    _,_,_,base=artifact("note.txt")
    monkeypatch.delenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL")
    assert client.get(base+"/external-copy",headers=AUTH,params={"revision":1}).status_code==404
