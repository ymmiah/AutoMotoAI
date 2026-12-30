"""Generated sample documents for tests and demonstrations.

Each builder returns bytes for a small but structurally real document,
built with the standard library only.  The legacy samples are synthetic:
they carry the legacy container signature and nothing else, because no
legacy document is ever edited here.
"""
from __future__ import annotations

import io
import zipfile

from .common import OLE_MAGIC

_CT = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
       'content-types">{}</Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
         '<Relationships xmlns="http://schemas.openxmlformats.org/'
         'package/2006/relationships">{}</Relationships>')
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _package(parts: dict[str, str | bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, blob.encode() if isinstance(blob, str) else blob)
    return out.getvalue()


def build_docx() -> bytes:
    document = (
        f'<w:document xmlns:w="{_W}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:t>Report for {{name}}</w:t></w:r></w:p>'
        # "quarterly" split across two runs on purpose.
        '<w:p><w:r><w:t>The quar</w:t></w:r>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>terly total is ready.</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Cell text</w:t></w:r></w:p>'
        '</w:tc></w:tr></w:tbl>'
        '<w:p><w:r><w:t>Prepared by {{author}}.</w:t></w:r></w:p>'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
        '</w:body></w:document>')
    styles = (
        f'<w:styles xmlns:w="{_W}">'
        '<w:style w:type="paragraph" w:styleId="Normal">'
        '<w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2">'
        '<w:name w:val="heading 2"/></w:style></w:styles>')
    header = (f'<w:hdr xmlns:w="{_W}"><w:p><w:r>'
              '<w:t>Header for {{name}}</w:t></w:r></w:p></w:hdr>')
    return _package({
        "[Content_Types].xml": _CT.format(
            '<Default Extension="rels" ContentType="application/vnd.'
            'openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.styles+xml"/>'
            '<Override PartName="/word/header1.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.header+xml"/>'),
        "_rels/.rels": _RELS.format(
            f'<Relationship Id="rId1" Type="{_R}/officeDocument" '
            'Target="word/document.xml"/>'),
        "word/document.xml": document,
        "word/styles.xml": styles,
        "word/header1.xml": header,
        "word/media/image1.bin": b"\x89PNG\r\n\x1a\nsample-media-bytes",
        "docProps/core.xml":
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.'
            'org/package/2006/metadata/core-properties">'
            "<dc:title xmlns:dc=\"http://purl.org/dc/elements/1.1/\">"
            "Sample report</dc:title></cp:coreProperties>",
    })


def build_xlsx() -> bytes:
    workbook = (
        f'<workbook xmlns="{_S}" xmlns:r="{_R}"><sheets>'
        '<sheet name="Data" sheetId="1" r:id="rId1"/>'
        '<sheet name="Notes" sheetId="2" r:id="rId2"/>'
        '</sheets></workbook>')
    shared = (
        f'<sst xmlns="{_S}" count="3" uniqueCount="3">'
        "<si><t>Name</t></si><si><t>{{name}}</t></si>"
        "<si><t>Total</t></si></sst>")
    sheet1 = (
        f'<worksheet xmlns="{_S}"><sheetData>'
        '<row r="1"><c r="A1" t="s"><v>0</v></c>'
        '<c r="B1" t="s"><v>1</v></c></row>'
        '<row r="2"><c r="A2"><v>10</v></c><c r="B2"><v>20</v></c>'
        '<c r="C2"><f>SUM(A2:B2)</f><v>30</v></c></row>'
        '<row r="3"><c r="A3" t="s"><v>2</v></c>'
        '<c r="C3"><f>C2*2</f><v>60</v></c></row>'
        '</sheetData><mergeCells count="1">'
        '<mergeCell ref="A5:B5"/></mergeCells></worksheet>')
    sheet2 = (
        f'<worksheet xmlns="{_S}"><sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Notes for {{name}}'
        "</t></is></c></row></sheetData></worksheet>")
    return _package({
        "[Content_Types].xml": _CT.format(
            '<Default Extension="rels" ContentType="application/vnd.'
            'openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sharedStrings+xml"/>'),
        "_rels/.rels": _RELS.format(
            f'<Relationship Id="rId1" Type="{_R}/officeDocument" '
            'Target="xl/workbook.xml"/>'),
        "xl/workbook.xml": workbook,
        "xl/_rels/workbook.xml.rels": _RELS.format(
            f'<Relationship Id="rId1" Type="{_R}/worksheet" '
            'Target="worksheets/sheet1.xml"/>'
            f'<Relationship Id="rId2" Type="{_R}/worksheet" '
            'Target="worksheets/sheet2.xml"/>'
            f'<Relationship Id="rId3" Type="{_R}/sharedStrings" '
            'Target="sharedStrings.xml"/>'),
        "xl/sharedStrings.xml": shared,
        "xl/worksheets/sheet1.xml": sheet1,
        "xl/worksheets/sheet2.xml": sheet2,
        "docProps/core.xml":
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.'
            'org/package/2006/metadata/core-properties"/>',
    })


def _slide(title: str, body: str) -> str:
    return (
        f'<p:sld xmlns:p="{_P}" xmlns:a="{_A}" xmlns:r="{_R}">'
        "<p:cSld><p:spTree>"
        "<p:sp><p:nvSpPr><p:cNvPr id=\"2\" name=\"Title\"/>"
        '<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>'
        f"<p:txBody><a:bodyPr/><a:p><a:r><a:t>{title}</a:t></a:r></a:p>"
        "</p:txBody></p:sp>"
        "<p:sp><p:nvSpPr><p:cNvPr id=\"3\" name=\"Body\"/>"
        '<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
        f"<p:txBody><a:bodyPr/><a:p><a:r><a:t>{body}</a:t></a:r></a:p>"
        "</p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:sld>")


def build_pptx() -> bytes:
    presentation = (
        f'<p:presentation xmlns:p="{_P}" xmlns:r="{_R}">'
        "<p:sldIdLst>"
        '<p:sldId id="256" r:id="rId2"/><p:sldId id="257" r:id="rId3"/>'
        "</p:sldIdLst>"
        '<p:sldSz cx="12192000" cy="6858000"/></p:presentation>')
    layout = (f'<p:sldLayout xmlns:p="{_P}" xmlns:a="{_A}">'
              "<p:cSld><p:spTree/></p:cSld></p:sldLayout>")
    slide_rels = _RELS.format(
        f'<Relationship Id="rId1" Type="{_R}/slideLayout" '
        'Target="../slideLayouts/slideLayout1.xml"/>')
    return _package({
        "[Content_Types].xml": _CT.format(
            '<Default Extension="rels" ContentType="application/vnd.'
            'openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/ppt/presentation.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'presentationml.presentation.main+xml"/>'
            '<Override PartName="/ppt/slides/slide1.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'presentationml.slide+xml"/>'
            '<Override PartName="/ppt/slides/slide2.xml" ContentType='
            '"application/vnd.openxmlformats-officedocument.'
            'presentationml.slide+xml"/>'
            '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'presentationml.slideLayout+xml"/>'),
        "_rels/.rels": _RELS.format(
            f'<Relationship Id="rId1" Type="{_R}/officeDocument" '
            'Target="ppt/presentation.xml"/>'),
        "ppt/presentation.xml": presentation,
        "ppt/_rels/presentation.xml.rels": _RELS.format(
            f'<Relationship Id="rId1" Type="{_R}/slideLayout" '
            'Target="slideLayouts/slideLayout1.xml"/>'
            f'<Relationship Id="rId2" Type="{_R}/slide" '
            'Target="slides/slide1.xml"/>'
            f'<Relationship Id="rId3" Type="{_R}/slide" '
            'Target="slides/slide2.xml"/>'),
        "ppt/slides/slide1.xml": _slide("Welcome {{name}}",
                                        "Opening words"),
        "ppt/slides/slide2.xml": _slide("Results", "Quarterly figures"),
        "ppt/slides/_rels/slide1.xml.rels": slide_rels,
        "ppt/slides/_rels/slide2.xml.rels": slide_rels,
        "ppt/slideLayouts/slideLayout1.xml": layout,
        "ppt/media/image1.bin": b"\x89PNG\r\n\x1a\nsample-media-bytes",
        "docProps/core.xml":
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.'
            'org/package/2006/metadata/core-properties"/>',
    })


def build_pdf() -> bytes:
    stream = (b"BT /F1 14 Tf 56 780 Td "
              b"(Sample document for {{name}}) Tj ET")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 "
        b"/MediaBox [0 0 595 842] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode()
        + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        b"<< /Title (Sample document) >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(b"trailer\n<< /Size " + str(len(objects) + 1).encode()
               + b" /Root 1 0 R /Info 6 0 R >>\nstartxref\n"
               + str(xref).encode() + b"\n%%EOF\n")
    return bytes(out)


def build_txt() -> bytes:
    return ("Dear {{name}},\r\n\r\nYour quarterly summary is ready.\r\n"
            ).encode()


def build_md() -> bytes:
    return ("# Report for {{name}}\n\nThe quarterly total is ready.\n\n"
            "## Details\n\n- First point\n- Second point\n").encode()


def build_csv() -> bytes:
    return b"name,amount,city\n{{name}},42,London\nAda,7,Leeds\n"


def build_legacy(fmt: str) -> bytes:
    """Synthetic legacy sample: container signature plus padding only."""
    return OLE_MAGIC + b"\x00" * 504


BUILDERS = {
    "docx": build_docx, "xlsx": build_xlsx, "pptx": build_pptx,
    "pdf": build_pdf, "txt": build_txt, "md": build_md, "csv": build_csv,
    "doc": lambda: build_legacy("doc"),
    "xls": lambda: build_legacy("xls"),
    "ppt": lambda: build_legacy("ppt"),
}


def build_fixture(fmt: str) -> bytes:
    return BUILDERS[fmt]()
