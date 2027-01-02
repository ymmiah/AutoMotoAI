"""Actual synthetic file rendering and scoped preview routes."""
import hashlib
import io
import shutil

import pytest
from fastapi.testclient import TestClient
from docx import Document
from pptx import Presentation
from openpyxl import Workbook
from reportlab.pdfgen import canvas

from mewlith import sandbox, server
from mewlith.artifact_catalog import ArtifactCatalog
from mewlith.conversations import Conversations

AUTH={"X-Mewlith-Token":server.SESSION_TOKEN}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL","1")
    monkeypatch.setenv("MEWLITH_OFFLINE","1")
    return TestClient(server.app)


def _managed(name,raw):
    cid=Conversations().create("synthetic")["id"]
    c=ArtifactCatalog()
    aid=c.begin(cid,"source","fixture",name)["artifact_id"]
    c.publish(cid,aid,io.BytesIO(raw))
    return f"/api/conversations/{cid}/artifacts/{aid}"


@pytest.mark.skipif(not(shutil.which("pdfinfo") and shutil.which("pdftoppm")),reason="Poppler unavailable")
def test_real_pdf_page_201_legacy_and_managed(client):
    raw=io.BytesIO()
    doc=canvas.Canvas(raw)
    for n in range(1,202):
        doc.drawString(72,700,f"Synthetic page {n}")
        doc.showPage()
    doc.save()
    base=_managed("report.pdf",raw.getvalue())
    info=client.get(base+"/preview",headers=AUTH,params={"revision":1,"page":201})
    assert info.status_code==200,info.text
    assert info.json()["pages"]==201
    a=client.get(base+"/raster",headers=AUTH,params={"revision":1,"page":200})
    b=client.get(base+"/raster",headers=AUTH,params={"revision":1,"page":201})
    assert a.status_code==b.status_code==200
    assert a.content.startswith(b"\x89PNG") and hashlib.sha256(a.content).digest()!=hashlib.sha256(b.content).digest()
    root=sandbox.default_root()
    (root/"fixture.pdf").write_bytes(raw.getvalue())
    legacy=client.get("/api/files/view-raster",headers=AUTH,params={"path":"fixture.pdf","page":201})
    assert legacy.status_code==200 and legacy.content==b.content
    assert client.get(base+"/raster",headers=AUTH,params={"revision":1,"page":202}).status_code==404


def test_office_structure_read_only(client):
    raw=io.BytesIO()
    d=Document()
    for n in range(70):
        d.add_paragraph(f"fixture paragraph {n}")
    d.save(raw)
    base=_managed("report.docx",raw.getvalue())
    result=client.get(base+"/preview",headers=AUTH,params={"revision":1,"page":2})
    assert result.status_code==200,result.text
    assert "fixture paragraph 55" in result.json()["text"] and "no print layout" in result.json()["message"]
    raw=io.BytesIO()
    p=Presentation()
    for name in ["First","Second"]:
        slide=p.slides.add_slide(p.slide_layouts[0])
        slide.shapes.title.text=name
    p.save(raw)
    base=_managed("slides.pptx",raw.getvalue())
    result=client.get(base+"/preview",headers=AUTH,params={"revision":1,"page":2})
    assert result.status_code==200,result.text
    assert "Second" in result.json()["text"]


def test_sheet_and_inert_html(client):
    raw=io.BytesIO()
    w=Workbook()
    w.active.append(["First",1])
    w.create_sheet("Second").append(["Materials","=2+2"])
    w.save(raw)
    base=_managed("book.xlsx",raw.getvalue())
    result=client.get(base+"/preview",headers=AUTH,params={"revision":1,"sheet":1})
    assert result.status_code==200,result.text
    assert result.json()["rows"][0]==["Materials","=2+2"]
    base=_managed("x.html",b"<script>alert(1)</script>")
    result=client.get(base+"/preview",headers=AUTH,params={"revision":1})
    assert result.json()["mode"]=="text" and "<script>" in result.json()["text"]
    assert client.get(base+"/raster",headers=AUTH,params={"revision":1}).status_code==415
    base=_managed("data.custom",b"not supported")
    assert client.get(base+"/preview",headers=AUTH,params={"revision":1}).json()["mode"]=="unsupported"
