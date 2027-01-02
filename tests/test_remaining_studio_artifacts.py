"""Actual trusted output capture, separate from any media model or renderer."""
import base64
import hashlib
import io
import os
import shutil
import subprocess
import zipfile

import pytest
from fastapi.testclient import TestClient

from mewlith import sandbox, server, studio_exports
from mewlith.conversations import Conversations
from mewlith.artifact_catalog import ArtifactCatalog

AUTH={"X-Mewlith-Token":server.SESSION_TOKEN}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","1")
    monkeypatch.setenv("MEWLITH_OFFLINE","1")
    return TestClient(server.app)


def test_director_exact_final_file_capture_and_source_preserved(client,tmp_path):
    cid=Conversations().create("Synthetic video output")["id"]
    root=sandbox.default_root()
    proj=root/"silent-demo";(proj/"exports").mkdir(parents=True)
    output=proj/"exports"/"silent-demo_Storyboard_Final.mp4"
    # No audio or invented music. When FFmpeg exists this is an actual silent
    # video; on machines without it this branch tests byte-copy only.
    ff=shutil.which("ffmpeg")
    if ff:
        subprocess.run([ff,"-nostdin","-v","error","-f","lavfi","-i","color=c=blue:s=160x90:r=10",
                        "-t","1","-an","-c:v","libx264","-pix_fmt","yuv420p",str(output)],check=True,timeout=20)
    else:
        output.write_bytes(b"\x00\x00\x00\x18ftypisom"+b"synthetic header fixture")
    raw=output.read_bytes()
    result=studio_exports.attach_director(cid,proj,output)["chat_artifact"]
    assert result["revision"]["sha256"]==hashlib.sha256(raw).hexdigest()
    assert output.read_bytes()==raw
    base=f"/api/conversations/{cid}/artifacts/{result['artifact_id']}"
    preview=client.get(base+"/preview",headers=AUTH,params={"revision":1})
    assert preview.json()["mode"]=="video"
    assert client.get(base+"/content",headers=AUTH,params={"revision":1}).content==raw
    playback=client.get(base+"/playback",headers=AUTH,params={"revision":1})
    assert playback.status_code==200 and playback.headers["content-type"]=="video/mp4" and playback.content==raw
    assert client.get(base+"/playback",params={"revision":1}).status_code==403
    outside=tmp_path/"outside-owned";(outside/"exports").mkdir(parents=True)
    foreign=outside/"exports"/"outside-owned_Storyboard_Final.mp4"
    foreign.write_bytes(raw)
    assert "chat_artifact_error" in studio_exports.attach_director(cid,outside,foreign)
    assert foreign.read_bytes()==raw
    assert "chat_artifact_error" in studio_exports.attach_director(cid,proj,proj/"exports"/"other.mp4")


def test_developer_zip_and_list_only(client):
    raw=io.BytesIO()
    with zipfile.ZipFile(raw,"w") as archive:
        archive.writestr("manifest.review.json","{}")
        archive.writestr("../untrusted.txt","synthetic")
    data=raw.getvalue()
    result={"filename":"mewlith-research-typst-review.zip","zip_sha256":hashlib.sha256(data).hexdigest(),"zip_base64":base64.b64encode(data).decode()}
    captured=studio_exports.attach_developer_zip("new",result,data)["chat_artifact"]
    assert captured["revision"]["sha256"]==result["zip_sha256"]
    base=f"/api/conversations/{captured['scope_id']}/artifacts/{captured['artifact_id']}"
    response=client.get(base+"/preview",headers=AUTH,params={"revision":1})
    assert response.status_code==200 and "Archive listing only" in response.json()["message"]
    assert "manifest.review.json" in response.json()["text"]
    assert client.get(base+"/content",headers=AUTH,params={"revision":1}).content==data
    assert "chat_artifact_error" in studio_exports.attach_developer_zip("new",{**result,"filename":"evil.exe"},data)


def test_director_rejects_unapproved_scope_before_render(client):
    r=client.post("/api/director/storyboard/render",headers=AUTH,params={"artifact_scope":"missing"},json={"project":"nonexistent"})
    assert r.status_code==404 and "Output conversation" in r.json()["detail"]
