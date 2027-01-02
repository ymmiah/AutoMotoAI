"""Real Studio exports register only an explicit authenticated conversation copy."""
import hashlib
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from docx import Document
from openpyxl import load_workbook
from PIL import Image

from mewlith import sandbox, server
from mewlith.artifact_catalog import ArtifactCatalog
from mewlith.conversations import Conversations

AUTH={"X-Mewlith-Token":server.SESSION_TOKEN}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","1")
    return TestClient(server.app)


def check(client, response, cid=None):
    assert response.status_code==200,response.text
    data=response.json()
    record=data["chat_artifact"]
    scope=record["scope_id"]
    if cid:assert scope==cid
    rev=record["revision"];aid=record["artifact_id"]
    raw=(sandbox.default_root()/data["path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest()==rev["sha256"]
    with ArtifactCatalog().open_verified(scope,aid,revision=rev["number"]) as f:
        assert f.read()==raw
    url=f"/api/conversations/{scope}/artifacts/{aid}/content"
    assert client.get(url,headers=AUTH,params={"revision":1}).content==raw
    return raw,record


def test_document_export_and_reopen(client):
    cid=Conversations().create("synthetic")["id"]
    raw,record=check(client,client.post("/api/documents/export",params={"artifact_scope":cid},headers=AUTH,
                            json={"name":"Fixture report","markdown":"# Heading\n\nOriginal fixture text.","format":"docx"}),cid)
    assert "Original fixture text." in [p.text for p in Document(io.BytesIO(raw)).paragraphs]
    aid=record["artifact_id"]
    handoff=client.post(f"/api/conversations/{cid}/artifacts/{aid}/studio",headers=AUTH,json={"revision":1,"studio":"documents"})
    assert handoff.status_code==200,handoff.text
    opened=client.get("/api/documents/open",headers=AUTH,params={"path":handoff.json()["path"]})
    assert opened.status_code==200 and "Original fixture text." in opened.json()["extracted_text"]


def test_spreadsheet_export_and_reopen(client):
    raw,record=check(client,client.post("/api/spreadsheets/export",params={"artifact_scope":"new"},headers=AUTH,
                            json={"name":"Fixture sheet","sheets":[{"name":"Jan","rows":[["Name","Amount"],["Materials",42]]}],"format":"xlsx"}))
    assert load_workbook(io.BytesIO(raw)).active["B2"].value==42
    aid=record["artifact_id"];cid=record["scope_id"]
    handoff=client.post(f"/api/conversations/{cid}/artifacts/{aid}/studio",headers=AUTH,json={"revision":1,"studio":"spreadsheets"})
    opened=client.post("/api/spreadsheets/import",headers=AUTH,json={"path":handoff.json()["path"]})
    assert opened.status_code==200 and opened.json()["workbook"]["sheets"][0]["rows"][1]==["Materials",42]


def test_visual_export_and_reopen(client):
    spec={"width":800,"height":500,"theme":"illustrated-workflow","layout":"canvas","title":"Fixture graphic",
          "elements":[{"type":"rect","x":80,"y":80,"w":500,"h":300,"fill":"#5078CC"}]}
    raw,record=check(client,client.post("/api/visual/studio/export",params={"artifact_scope":"new"},headers=AUTH,
                            json={"name":"Fixture image","format":"png","spec":spec}))
    assert Image.open(io.BytesIO(raw)).size==(800,500)
    aid=record["artifact_id"];cid=record["scope_id"]
    handoff=client.post(f"/api/conversations/{cid}/artifacts/{aid}/studio",headers=AUTH,json={"revision":1,"studio":"visual"})
    opened=client.post("/api/visual/studio/import",headers=AUTH,json={"path":handoff.json()["path"]})
    assert opened.status_code==200


def test_scope_and_disabled_gate_before_export(client,monkeypatch):
    payload={"name":"Fixture","format":"txt","markdown":"Synthetic"}
    root=sandbox.default_root()
    before=set(root.rglob("*"))
    assert client.post("/api/documents/create",params={"artifact_scope":"missing"},headers=AUTH,json=payload).status_code==404
    assert set(root.rglob("*"))==before
    assert client.post("/api/documents/create",params={"artifact_scope":"new"},json=payload).status_code==403
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","0")
    assert client.post("/api/documents/create",params={"artifact_scope":"new"},headers=AUTH,json=payload).status_code==404
    response=client.post("/api/documents/create",headers=AUTH,json=payload)
    assert response.status_code==200 and "chat_artifact" not in response.json()


def test_other_trusted_studio_export_routes(client):
    from test_commercial_documents import document
    from test_financial_intelligence import book
    from test_visual_documents import body
    from test_spreadsheet_workspace import invoice
    cid=Conversations().create("Synthetic extra studio exports")["id"]
    cases=[
        ("/api/documents/create",{"name":"Slides","format":"pptx","markdown":"# Slide one\n\n- Test"}),
        ("/api/spreadsheets/invoice/export",invoice()),
        ("/api/spreadsheets/commercial/export",document()),
        ("/api/spreadsheets/finance/export",{**book(),"format":"csv"}),
        ("/api/visual/studio/document/export",{**body(2),"format":"pptx","output_mode":"layered"}),
    ]
    for route,payload in cases:
        raw,record=check(client,client.post(route,headers=AUTH,params={"artifact_scope":cid},json=payload),cid)
        assert raw
    assert len(ArtifactCatalog().list_scope(cid)["items"])==len(cases)


def test_research_and_invoice_record_exports(client):
    from test_research_publishing import _fixture
    from test_invoice_processing import _extract, _pdf_bytes, CLEAN
    body,*_=_fixture(client)
    cid=Conversations().create("Synthetic reviewed exports")["id"]
    req={**body,"format":"docx","acknowledgement":"EXPORT REVIEW","confirm_checked_references":True}
    check(client,client.post("/api/research/studio/publish/export",headers=AUTH,params={"artifact_scope":cid},json=req),cid)
    record=_extract(client,"fixture.pdf",_pdf_bytes(CLEAN)).json()
    check(client,client.post("/api/invoices/export",headers=AUTH,params={"artifact_scope":cid},json={"id":record["id"],"format":"json"}),cid)
