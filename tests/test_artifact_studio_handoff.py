"""Real local import APIs on synthetic files; no real model calls."""
from __future__ import annotations

import hashlib
import io

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image

from mewlith import sandbox, server
from mewlith.artifact_catalog import ArtifactCatalog
from mewlith.conversations import Conversations

AUTH = {"X-Mewlith-Token": server.SESSION_TOKEN}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL", "1")
    monkeypatch.setenv("MEWLITH_OFFLINE", "1")
    return TestClient(server.app)


def _record(name, data):
    cid = Conversations().create("fixture")["id"]
    catalog = ArtifactCatalog()
    record = catalog.begin(cid, "fixture", "fixture", name)
    aid = record["artifact_id"]
    catalog.publish(cid, aid, io.BytesIO(data), expected_revision=0)
    return cid, aid


def _handoff(client, cid, aid, studio):
    return client.post(f"/api/conversations/{cid}/artifacts/{aid}/studio", headers=AUTH,
                       json={"revision": 1, "studio": studio})


def test_docx_current_revision_import(client):
    doc = Document()
    doc.add_paragraph("Original synthetic report.")
    buffer = io.BytesIO()
    doc.save(buffer)
    raw = buffer.getvalue()
    cid, aid = _record("Report.docx", raw)
    a = _handoff(client, cid, aid, "documents")
    assert a.status_code == 200, a.text
    path = a.json()["path"]
    assert a.json()["copy"] is True
    assert (sandbox.default_root() / path).read_bytes() == raw
    opened = client.get("/api/documents/open", headers=AUTH, params={"path": path})
    assert opened.status_code == 200, opened.text
    assert opened.json()["editable"] is False
    assert "Original synthetic report." in opened.json()["extracted_text"]
    b = _handoff(client, cid, aid, "documents")
    assert b.status_code == 200 and b.json()["path"] != path
    assert ArtifactCatalog().get(cid, aid)["revision"]["sha256"] == hashlib.sha256(raw).hexdigest()


def test_xlsx_current_revision_import(client):
    book = Workbook()
    book.active.append(["Expense", "Amount"])
    book.active.append(["Materials", 42])
    book.create_sheet("February").append(["Second", 17])
    buffer = io.BytesIO()
    book.save(buffer)
    cid, aid = _record("Expenses.xlsx", buffer.getvalue())
    copy = _handoff(client, cid, aid, "spreadsheets")
    assert copy.status_code == 200, copy.text
    opened = client.post("/api/spreadsheets/import", headers=AUTH, json={"path": copy.json()["path"]})
    assert opened.status_code == 200, opened.text
    assert opened.json()["workbook"]["sheets"][0]["rows"][1] == ["Materials", 42]
    assert len(opened.json()["workbook"]["sheets"]) == 2


def test_png_current_revision_import(client):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "#456789").save(buffer, "PNG")
    cid, aid = _record("Cover.png", buffer.getvalue())
    copy = _handoff(client, cid, aid, "visual")
    assert copy.status_code == 200, copy.text
    opened = client.post("/api/visual/studio/import", headers=AUTH, json={"path": copy.json()["path"]})
    assert opened.status_code == 200, opened.text


def test_refuse_wrong_scope_type_and_missing_auth(client, monkeypatch):
    cid, aid = _record("Report.txt", b"Synthetic only")
    route = f"/api/conversations/{cid}/artifacts/{aid}/studio"
    payload = {"revision": 1, "studio": "documents"}
    assert client.post(route, json=payload).status_code == 403
    other = Conversations().create("other")["id"]
    assert _handoff(client, other, aid, "documents").status_code == 404
    assert _handoff(client, cid, aid, "visual").status_code == 415
    assert client.post(route, headers=AUTH, json={**payload, "revision": 2}).status_code == 409
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL", "0")
    assert client.post(route, headers=AUTH, json=payload).status_code == 404


def test_workspace_copy_and_traversal(client):
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    target = root / "demo.txt"
    target.write_bytes(b"Original synthetic note")
    response = client.post("/api/files/studio-copy", headers=AUTH,
                           json={"path": "demo.txt", "studio": "documents"})
    assert response.status_code == 200, response.text
    assert (root / response.json()["path"]).read_bytes() == target.read_bytes()
    assert client.post("/api/files/studio-copy", headers=AUTH,
                       json={"path": "../demo.txt", "studio": "documents"}).status_code == 400


def test_studio_capabilities_match_gate(client, monkeypatch):
    route = "/api/files/studio-capabilities"
    assert client.get(route).status_code == 403
    response = client.get(route, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["enabled"] is True
    assert ".xlsx" in response.json()["extensions"]["spreadsheets"]
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL", "0")
    assert client.get(route, headers=AUTH).json() == {"enabled": False, "extensions": {}}


def test_managed_read_routes_revision_and_integrity(client, monkeypatch):
    cid,aid=_record("Note.txt",b"first")
    c=ArtifactCatalog()
    c.publish(cid,aid,io.BytesIO(b"second"),expected_revision=1)
    base=f"/api/conversations/{cid}/artifacts"
    assert client.get(base).status_code==403
    items=client.get(base,headers=AUTH).json()["items"]
    assert len(items)==1 and items[0]["artifact_id"]==aid
    events=client.get(base+"/events",headers=AUTH).json()["events"]
    assert [event["type"] for event in events]==["artifact.created","artifact.ready","artifact.revised"]
    revisions=client.get(base+f"/{aid}/revisions",headers=AUTH).json()["revisions"]
    assert [r["number"] for r in revisions]==[1,2]
    url=base+f"/{aid}/content"
    first=client.get(url,headers=AUTH,params={"revision":1})
    assert first.status_code==200 and first.content==b"first"
    assert first.headers["content-type"]=="application/octet-stream"
    assert first.headers["x-content-type-options"]=="nosniff"
    assert "attachment" in first.headers["content-disposition"]
    assert client.get(url,headers=AUTH,params={"revision":2}).content==b"second"
    other=Conversations().create("other")["id"]
    assert client.get(f"/api/conversations/{other}/artifacts/{aid}/content",headers=AUTH,params={"revision":1}).status_code==404
    (c.blobs/revisions[0]["sha256"]).write_bytes(b"wrong")
    assert client.get(url,headers=AUTH,params={"revision":1}).status_code==409
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","0")
    assert client.get(base,headers=AUTH).status_code==404
