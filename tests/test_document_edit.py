"""All-format editors: core workflows plus the authenticated Documents API.

Every format is exercised with generated fixtures only. Edits must land in a
new copy with the original preserved byte-for-byte; legacy .doc/.xls/.ppt are
convert-only; publish checks block on unfilled placeholders.
"""
import hashlib
import os
import sys
import tempfile
import unittest
import zipfile
import io

import pytest
from fastapi.testclient import TestClient

from mewlith import sandbox, server
from mewlith.edit_formats import (
    AskParseError, ConvertOnlyError, EditError, EditSession,
    UnsupportedError, ValidationError, build_fixture, convert_legacy,
    export_check, inspect_bytes, parse_plain_ask, propose_op, validate_op,
)
from mewlith.edit_formats.handlers import conversion_plan


def session(fmt):
    return EditSession.from_bytes(fmt, build_fixture(fmt))


class TestSessionCore(unittest.TestCase):
    def test_original_preserved_and_save_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "report.docx")
            with open(path, "wb") as fh:
                fh.write(build_fixture("docx"))
            with open(path, "rb") as fh:
                before = hashlib.sha256(fh.read()).hexdigest()
            s = EditSession.open(path)
            s.ask('replace "quarterly" with "monthly"')
            with self.assertRaises(EditError):
                s.save_as(path)
            out = os.path.join(tmp, "report-v2.docx")
            result = s.save_as(out)
            self.assertTrue(os.path.exists(out))
            with open(path, "rb") as fh:
                self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), before)
            self.assertEqual(result["original_hash"], before)
            self.assertNotEqual(result["hash"], before)

    def test_undo_redo_snapshots(self):
        s = session("md")
        original = s.current_hash
        s.ask("append line: One")
        mid = s.current_hash
        s.ask("append line: Two")
        self.assertEqual(s.undo()["hash"], mid)
        self.assertEqual(s.undo()["hash"], original)
        with self.assertRaises(EditError):
            s.undo()
        self.assertEqual(s.redo()["hash"], mid)
        # A fresh edit drops the redo branch.
        s.ask("append line: Three")
        with self.assertRaises(EditError):
            s.redo()
        self.assertEqual(len(s.history()), 3)
        self.assertTrue(s.dirty)

    def test_save_wrong_extension_refused(self):
        s = session("txt")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(EditError):
                s.save_as(os.path.join(tmp, "out.md"))

    def test_extension_magic_mismatch(self):
        with self.assertRaises(EditError):
            EditSession.from_bytes("docx", b"not a package")
        with self.assertRaises(EditError):
            EditSession.from_bytes("pdf", b"not a pdf")
        with self.assertRaises(EditError):
            EditSession.from_bytes("docx", build_fixture("doc"))

    def test_every_format_inspects(self):
        for fmt in ("docx", "txt", "md", "csv", "xlsx", "pptx", "pdf",
                    "doc", "xls", "ppt"):
            info = inspect_bytes(fmt, build_fixture(fmt))
            self.assertEqual(info["format"], fmt, fmt)


class TestPlainAskAndValidation(unittest.TestCase):
    def test_grammar(self):
        cases = {
            'replace "old words" with "new words"':
                {"type": "replace_text", "find": "old words",
                 "replace": "new words"},
            "fill {{name}} with Ada":
                {"type": "fill_placeholders", "values": {"name": "Ada"}},
            "set placeholder name to Ada":
                {"type": "fill_placeholders", "values": {"name": "Ada"}},
            "append paragraph: Hello there":
                {"type": "append_paragraph", "text": "Hello there"},
            "add heading 2: Details":
                {"type": "append_heading", "text": "Details", "level": 2},
            "set cell B2 to 42":
                {"type": "set_cell", "cell": "B2", "value": "42"},
            "set cell Notes!A1 to =SUM(A1:A2)":
                {"type": "set_cell", "cell": "A1", "sheet": "Notes",
                 "value": "=SUM(A1:A2)"},
            "add row: Ada, 42, London":
                {"type": "append_row", "values": ["Ada", "42", "London"]},
            "set slide 2 title to Results":
                {"type": "set_slide_title", "slide": 2, "text": "Results"},
            "add slide: Title | Body":
                {"type": "add_slide", "title": "Title", "body": "Body"},
            "append page: Note":
                {"type": "append_page", "text": "Note"},
        }
        for ask, expected in cases.items():
            self.assertEqual(parse_plain_ask(ask), expected, ask)

    def test_unparseable_ask_refused_with_examples(self):
        with self.assertRaises(AskParseError) as ctx:
            parse_plain_ask("make it better somehow")
        self.assertIn("replace", str(ctx.exception))

    def test_validation_rejects_bad_ops(self):
        bad = [
            ({"type": "nope"}, "docx"),
            ({"type": "set_cell", "cell": "B2", "value": "1"}, "docx"),
            ({"type": "replace_text", "find": "", "replace": "x"}, "txt"),
            ({"type": "set_cell", "cell": "2B", "value": "1"}, "xlsx"),
            ({"type": "set_cell", "cell": "B2", "value": "=SUM("}, "xlsx"),
            ({"type": "set_cell", "cell": "B2",
              "value": "=[other.xlsx]Sheet1!A1"}, "xlsx"),
            ({"type": "append_heading", "text": "x", "level": 9}, "md"),
            ({"type": "replace_text", "find": "a", "replace": "b",
              "extra": 1}, "txt"),
            ({"type": "fill_placeholders", "values": {}}, "txt"),
            ("not-a-dict", "txt"),
        ]
        for op, fmt in bad:
            with self.assertRaises(ValidationError, msg=str(op)):
                validate_op(op, fmt)

    def test_adviser_only_fallback_and_validated(self):
        # Deterministic parse wins; adviser is not consulted.
        def exploding_adviser(ask):
            raise AssertionError("adviser must not be called")
        op, source = propose_op("append line: Hi", "txt",
                                adviser=exploding_adviser)
        self.assertEqual(source, "deterministic")
        # Unparseable ask + valid adviser proposal.
        op, source = propose_op(
            "please tidy the greeting", "txt",
            adviser=lambda ask: {"type": "replace_text",
                                 "find": "Dear", "replace": "Hello"})
        self.assertEqual((source, op["find"]), ("adviser", "Dear"))
        # Garbage advice is discarded; the parse error stands.
        for garbage in (lambda ask: {"type": "delete_everything"},
                        lambda ask: "yes",
                        lambda ask: None,
                        lambda ask: 1 / 0):
            with self.assertRaises(AskParseError):
                propose_op("please tidy the greeting", "txt",
                           adviser=garbage)

    def test_adviser_op_still_preservation_checked(self):
        s = session("txt")
        result = s.ask("tidy it",
                       adviser=lambda ask: {"type": "append_line",
                                            "text": "Advised line"})
        self.assertEqual(result["source"], "adviser")
        self.assertTrue(result["preservation"]["ok"])


class TestDocx(unittest.TestCase):
    def test_inspect(self):
        info = session("docx").inspect()
        self.assertEqual(info["placeholders"], ["name", "author"])
        self.assertEqual(info["tables"], 1)
        self.assertEqual(info["sections"], 1)
        self.assertIn("Heading1", info["styles"])
        self.assertEqual(info["headers_footers"], ["word/header1.xml"])

    def test_replace_split_runs_and_header(self):
        s = session("docx")
        result = s.ask('replace "quarterly" with "monthly"')
        self.assertEqual(result["detail"]["replacements"], 1)
        self.assertTrue(result["preservation"]["ok"])
        s.ask('replace "Header for" with "Notes for"')
        self.assertEqual(s.inspect()["placeholders"], ["name", "author"])

    def test_fill_placeholders_everywhere(self):
        s = session("docx")
        s.ask("fill placeholders name=Ada, author=Ben")
        self.assertEqual(s.placeholders(), [])
        self.assertTrue(s.publish_check()["ok"])

    def test_append_paragraph_and_heading(self):
        s = session("docx")
        before = s.inspect()["paragraphs"]
        s.ask("append paragraph: Closing words.")
        s.ask("add heading: Summary")
        info = s.inspect()
        self.assertEqual(info["paragraphs"], before + 2)
        self.assertEqual(info["sections"], 1)  # layout kept

    def test_untouched_parts_byte_identical(self):
        s = session("docx")
        s.ask('replace "quarterly" with "monthly"')
        before = {i.filename: i.CRC for i in
                  zipfile.ZipFile(io.BytesIO(build_fixture("docx"))).infolist()}
        after = {i.filename: i.CRC for i in
                 zipfile.ZipFile(io.BytesIO(s.current)).infolist()}
        for name in ("word/styles.xml", "word/media/image1.bin",
                     "word/header1.xml", "docProps/core.xml"):
            self.assertEqual(before[name], after[name], name)

    def test_replace_missing_text_refused(self):
        with self.assertRaises(EditError):
            session("docx").ask('replace "absent" with "x"')


class TestTextAndMarkdown(unittest.TestCase):
    def test_txt_crlf_preserved(self):
        s = session("txt")
        self.assertEqual(s.inspect()["newline"], "CRLF")
        s.ask("fill {{name}} with Ada")
        s.ask("append line: Regards")
        self.assertIn(b"\r\n", s.current)
        self.assertNotIn(b"\n", s.current.replace(b"\r\n", b""))
        self.assertEqual(s.placeholders(), [])

    def test_md_headings(self):
        s = session("md")
        info = s.inspect()
        self.assertEqual([h["level"] for h in info["headings"]], [1, 2])
        s.ask("add heading 2: Findings")
        self.assertEqual(len(s.inspect()["headings"]), 3)
        self.assertIn(b"## Findings", s.current)

    def test_bom_preserved(self):
        s = EditSession.from_bytes("txt", b"\xef\xbb\xbfHello {{name}}\n")
        s.ask("fill {{name}} with Ada")
        self.assertTrue(s.current.startswith(b"\xef\xbb\xbf"))

    def test_non_utf8_refused(self):
        with self.assertRaises(EditError):
            EditSession.from_bytes("txt", b"\xff\xfe\x00bad")


class TestCsv(unittest.TestCase):
    def test_inspect_and_edit(self):
        s = session("csv")
        info = s.inspect()
        self.assertEqual((info["rows"], info["columns"]), (3, 3))
        self.assertEqual(info["header"], ["name", "amount", "city"])
        s.ask("fill {{name}} with Ben")
        s.ask("set cell B2 to 43")
        s.ask("add row: Cid, 9, York")
        info = s.inspect()
        self.assertEqual(info["rows"], 4)
        self.assertEqual(info["placeholders"], [])

    def test_ragged_row_refused_unless_allowed(self):
        s = session("csv")
        with self.assertRaises(EditError):
            s.ask("add row: Only, Two")
        s.apply({"type": "append_row", "values": ["Only", "Two"],
                 "allow_ragged": True})
        self.assertEqual(s.inspect()["ragged_rows"], [4])

    def test_semicolon_delimiter_kept(self):
        s = EditSession.from_bytes("csv", b"a;b\n1;2\n")
        self.assertEqual(s.inspect()["delimiter"], ";")
        s.ask("set cell B2 to 5")
        self.assertIn(b"1;5", s.current)

    def test_formula_like_cells_warned(self):
        s = EditSession.from_bytes("csv", b"a,b\n=SUM(A1:A2),2\n")
        check = s.export_check()
        warned = [c for c in check["checks"]
                  if c["name"] == "formula-like cells"]
        self.assertEqual(warned[0]["status"], "warn")
        self.assertTrue(check["ok"])  # warning does not block export


class TestXlsx(unittest.TestCase):
    def test_inspect_formulas_and_sheets(self):
        info = session("xlsx").inspect()
        self.assertEqual(info["sheet_names"], ["Data", "Notes"])
        self.assertEqual(info["formulas"]["Data!C2"], "=SUM(A2:B2)")
        self.assertEqual(info["placeholders"], ["name"])

    def test_set_cell_keeps_formulas(self):
        s = session("xlsx")
        result = s.ask("set cell B2 to 25")
        self.assertEqual(result["detail"]["previous"], "20")
        formulas = s.inspect()["formulas"]
        self.assertEqual(formulas, {"Data!C2": "=SUM(A2:B2)",
                                    "Data!C3": "=C2*2"})
        self.assertTrue(result["preservation"]["ok"])

    def test_set_cell_types(self):
        s = session("xlsx")
        s.ask("set cell A5 to hello")
        s.ask("set cell B5 to TRUE")
        s.ask("set cell C5 to =A2+B2")
        info = s.inspect()
        cells = info["sheets"][0]["cells"]
        self.assertEqual(cells["A5"], "hello")
        self.assertEqual(cells["B5"], "TRUE")
        self.assertEqual(info["formulas"]["Data!C5"], "=A2+B2")

    def test_named_sheet_and_append_row(self):
        s = session("xlsx")
        s.ask("set cell Notes!B1 to reviewed")
        s.ask("add row: Ben, 3, York")
        info = s.inspect()
        self.assertEqual(info["sheets"][1]["cells"]["B1"], "reviewed")
        self.assertEqual(info["sheets"][0]["cells"]["A4"], "Ben")
        with self.assertRaises(EditError):
            s.ask("set cell Missing!A1 to x")

    def test_fill_placeholders_shared_and_inline(self):
        s = session("xlsx")
        result = s.ask("fill {{name}} with Ada")
        self.assertEqual(result["detail"]["replacements"], 2)
        self.assertEqual(s.placeholders(), [])

    def test_merged_cells_kept(self):
        s = session("xlsx")
        s.ask("set cell B2 to 1")
        self.assertEqual(s.inspect()["sheets"][0]["merged"], 1)


class TestPptx(unittest.TestCase):
    def test_inspect_slides(self):
        info = session("pptx").inspect()
        self.assertEqual(info["slide_count"], 2)
        self.assertEqual([s["title"] for s in info["slides"]],
                         ["Welcome {{name}}", "Results"])
        self.assertEqual(info["slide_size"],
                         {"cx": "12192000", "cy": "6858000"})

    def test_set_title_and_fill(self):
        s = session("pptx")
        s.ask("set slide 2 title to Final results")
        s.ask("fill {{name}} with Ada")
        titles = [x["title"] for x in s.inspect()["slides"]]
        self.assertEqual(titles, ["Welcome Ada", "Final results"])
        with self.assertRaises(EditError):
            s.ask("set slide 9 title to Nope")

    def test_add_slide_preserves_others(self):
        s = session("pptx")
        before = {i.filename: i.CRC for i in
                  zipfile.ZipFile(io.BytesIO(build_fixture("pptx"))).infolist()}
        result = s.ask("add slide: Next steps | Ship it")
        info = s.inspect()
        self.assertEqual(info["slide_count"], 3)
        self.assertEqual(info["slides"][2]["title"], "Next steps")
        self.assertIn("Ship it", info["slides"][2]["text"])
        after = {i.filename: i.CRC for i in
                 zipfile.ZipFile(io.BytesIO(s.current)).infolist()}
        for name in ("ppt/slides/slide1.xml", "ppt/slides/slide2.xml",
                     "ppt/slideLayouts/slideLayout1.xml",
                     "ppt/media/image1.bin"):
            self.assertEqual(before[name], after[name], name)
        self.assertTrue(result["preservation"]["ok"])

    def test_replace_scoped_to_one_slide(self):
        s = session("pptx")
        s.apply({"type": "replace_text", "find": "Quarterly",
                 "replace": "Monthly", "slide": 2})
        self.assertIn("Monthly figures", s.inspect()["slides"][1]["text"])


class TestPdf(unittest.TestCase):
    def test_inspect(self):
        info = session("pdf").inspect()
        self.assertEqual(info["pages"], 1)
        self.assertEqual(info["title"], "Sample document")
        self.assertEqual(info["placeholders"], ["name"])
        self.assertTrue(info["has_eof"])

    def test_append_page_incremental(self):
        s = session("pdf")
        original = s.current
        result = s.ask("append page: Correction: the total is 42.")
        self.assertTrue(s.current.startswith(original))
        info = s.inspect()
        self.assertEqual(info["pages"], 2)
        self.assertIn("Correction: the total is 42.", info["text"])
        self.assertTrue(result["preservation"]["ok"])
        s.undo()
        self.assertEqual(s.inspect()["pages"], 1)

    def test_in_place_text_edit_refused_honestly(self):
        s = session("pdf")
        with self.assertRaises(UnsupportedError) as ctx:
            s.ask('replace "Sample" with "Final"')
        self.assertIn("Append a correction page", str(ctx.exception))
        with self.assertRaises(UnsupportedError):
            s.ask("fill {{name}} with Ada")

    def test_publish_blocks_unfilled_placeholder(self):
        s = session("pdf")
        self.assertTrue(s.export_check()["ok"])
        self.assertFalse(s.publish_check()["ok"])


class TestLegacy(unittest.TestCase):
    def test_convert_only_for_all_legacy(self):
        for fmt, modern in (("doc", "docx"), ("xls", "xlsx"),
                            ("ppt", "pptx")):
            s = session(fmt)
            info = s.inspect()
            self.assertTrue(info["convert_only"])
            self.assertEqual(info["convert_to"], modern)
            self.assertTrue(info["legacy_container"])
            with self.assertRaises(ConvertOnlyError):
                s.ask("append line: Hi")
            with self.assertRaises(ConvertOnlyError):
                s.apply({"type": "replace_text", "find": "a",
                         "replace": "b"})
            plan = conversion_plan(fmt)
            self.assertEqual(plan["to"], modern)

    def test_modern_content_with_legacy_extension_flagged(self):
        info = inspect_bytes("doc", build_fixture("docx"))
        self.assertTrue(info["looks_like_modern_package"])
        self.assertFalse(info["legacy_container"])

    def test_host_converter_hook(self):
        with self.assertRaises(UnsupportedError):
            convert_legacy("doc", build_fixture("doc"), None)
        converted = convert_legacy(
            "doc", build_fixture("doc"),
            lambda fmt, data: ("docx", build_fixture("docx")))
        self.assertEqual(converted.fmt, "docx")
        converted.ask("fill placeholders name=Ada, author=Ben")
        self.assertEqual(converted.placeholders(), [])
        with self.assertRaises(EditError):
            convert_legacy("doc", build_fixture("doc"),
                           lambda fmt, data: ("xlsx", build_fixture("xlsx")))


class TestExportPublishChecks(unittest.TestCase):
    def test_publish_blocks_placeholders_export_warns(self):
        s = session("md")
        export = s.export_check()
        publish = s.publish_check()
        self.assertTrue(export["ok"])
        self.assertFalse(publish["ok"])
        s.ask("fill {{name}} with Ada")
        self.assertTrue(s.publish_check()["ok"])

    def test_broken_package_fails_export(self):
        check = export_check("docx", b"PK\x03\x04garbage")
        self.assertFalse(check["ok"])

    def test_utf16_doctype_rejected_by_parser(self):
        from mewlith.edit_formats.common import parse_xml
        raw = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x><x/>'.encode("utf-16")
        with self.assertRaisesRegex(EditError, "document type declarations"):
            parse_xml(raw, "word/document.xml")

    def test_zip_safety_and_doctype_rejected(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("../evil.xml", "<x/>")
            zf.writestr("word/document.xml",
                        '<!DOCTYPE x [<!ENTITY e "boom">]>'
                        '<w:document xmlns:w="http://schemas.'
                        'openxmlformats.org/wordprocessingml/2006/main"/>')
        with self.assertRaises(EditError):
            inspect_bytes("docx", buf.getvalue())
        buf2 = io.BytesIO()
        with zipfile.ZipFile(buf2, "w") as zf:
            zf.writestr("word/document.xml",
                        '<!DOCTYPE x [<!ENTITY e "boom">]>'
                        '<w:document xmlns:w="http://schemas.'
                        'openxmlformats.org/wordprocessingml/2006/main"/>')
        with self.assertRaises(EditError):
            inspect_bytes("docx", buf2.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestCliAndRepeatEdits(unittest.TestCase):
    def test_pdf_append_twice(self):
        s = session("pdf")
        s.ask("append page: One")
        s.ask("append page: Two")
        self.assertEqual(s.inspect()["pages"], 3)

    def test_cli_inspect_ask_check(self):
        import subprocess
        root = os.path.join(os.path.dirname(__file__), "..")
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "notes.md")
            out = os.path.join(tmp, "notes-v2.md")
            with open(src, "wb") as fh:
                fh.write(build_fixture("md"))
            run = lambda *a: subprocess.run(  # noqa: E731
                [sys.executable, "-m", "mewlith.edit_formats", *a],
                cwd=root, capture_output=True, text=True)
            self.assertEqual(run("inspect", src).returncode, 0)
            self.assertEqual(run("check", src, "--publish").returncode, 2)
            done = run("ask", src, "fill {{name}} with Ada", "--out", out)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("Ada", open(out).read())
            self.assertIn("{{name}}", open(src).read())  # original kept


# ---------------------------------------------------------------------------
# Authenticated API: /api/documents/edit/*
# ---------------------------------------------------------------------------

H = {"X-Mewlith-Token": server.SESSION_TOKEN}


@pytest.fixture
def client():
    return TestClient(server.app, raise_server_exceptions=False)


def _upload(fmt, name=None):
    folder = sandbox.default_root() / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name or f"sample.{fmt}")
    path.write_bytes(build_fixture(fmt))
    return f"uploads/{path.name}", hashlib.sha256(path.read_bytes()).hexdigest(), path


def test_edit_api_needs_auth(client):
    assert client.get("/api/documents/edit/formats").status_code in (401, 403)
    assert client.post("/api/documents/edit/inspect", json={"path": "uploads/x.docx"}).status_code in (401, 403)
    assert client.post("/api/documents/edit/apply", json={"path": "uploads/x.docx", "ask": "append line: hi"}).status_code in (401, 403)


def test_formats_registry_covers_every_format(client):
    r = client.get("/api/documents/edit/formats", headers=H)
    assert r.status_code == 200, r.text
    by_fmt = {f["format"]: f for f in r.json()["formats"]}
    assert set(by_fmt) == {"docx", "txt", "md", "csv", "xlsx", "pptx", "pdf", "doc", "xls", "ppt"}
    for fmt in ("docx", "txt", "md", "csv", "xlsx", "pptx", "pdf"):
        assert by_fmt[fmt]["editable"] and not by_fmt[fmt]["convert_only"], fmt
    for fmt, modern in (("doc", "docx"), ("xls", "xlsx"), ("ppt", "pptx")):
        assert by_fmt[fmt]["convert_only"] and by_fmt[fmt]["convert_to"] == modern
    assert r.json()["ask_examples"]


@pytest.mark.parametrize("fmt,ask", [
    ("docx", 'replace "quarterly" with "monthly"'),
    ("txt", "append line: A new line"),
    ("md", "add heading 2: Details"),
    ("csv", "set cell B2 to 43"),
    ("xlsx", "set cell B2 to 42"),
    ("pptx", "set slide 1 title to Results"),
    ("pdf", "append page: Correction: the date is Friday."),
])
def test_apply_each_format_saves_new_copy_and_preserves_original(client, fmt, ask):
    rel, digest, original = _upload(fmt)
    seen = client.post("/api/documents/edit/inspect", headers=H, json={"path": rel})
    assert seen.status_code == 200, seen.text
    assert seen.json()["format"] == fmt and seen.json()["sha256"] == digest
    assert seen.json()["editable"] is True
    r = client.post("/api/documents/edit/apply", headers=H,
                    json={"path": rel, "sha256": digest, "ask": ask})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["path"] != rel and out["path"].endswith("." + fmt)
    assert out["original_preserved"] is True and out["original_sha256"] == digest
    assert out["preservation"]["ok"] is True
    assert hashlib.sha256(original.read_bytes()).hexdigest() == digest  # untouched
    assert out["sha256"] != digest  # the copy really changed


def test_fill_placeholders_then_publish_check_passes(client):
    rel, digest, _ = _upload("docx", "letter.docx")
    before = client.post("/api/documents/edit/check", headers=H,
                         json={"path": rel, "sha256": digest, "publish": True})
    assert before.status_code == 200 and before.json()["ok"] is False  # {{name}} unfilled
    r = client.post("/api/documents/edit/apply", headers=H, json={
        "path": rel, "sha256": digest,
        "op": {"type": "fill_placeholders", "values": {"name": "Ada", "author": "Ben"}}})
    assert r.status_code == 200, r.text
    assert r.json()["placeholders"] == []
    assert r.json()["publish_check"]["ok"] is True


@pytest.mark.parametrize("fmt,modern", [("doc", "docx"), ("xls", "xlsx"), ("ppt", "pptx")])
def test_legacy_is_convert_only_and_never_edited(client, fmt, modern):
    rel, digest, original = _upload(fmt)
    seen = client.post("/api/documents/edit/inspect", headers=H, json={"path": rel})
    assert seen.status_code == 200, seen.text
    assert seen.json()["convert_only"] is True and seen.json()["convert_to"] == modern
    r = client.post("/api/documents/edit/apply", headers=H,
                    json={"path": rel, "sha256": digest, "ask": 'replace "a" with "b"'})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "convert_only"
    assert hashlib.sha256(original.read_bytes()).hexdigest() == digest


def test_hash_pin_and_bad_asks_are_refused(client):
    rel, digest, _ = _upload("md", "notes.md")
    stale = client.post("/api/documents/edit/apply", headers=H,
                        json={"path": rel, "sha256": "0" * 64, "ask": "append line: hi"})
    assert stale.status_code == 409
    both = client.post("/api/documents/edit/apply", headers=H,
                       json={"path": rel, "sha256": digest, "ask": "append line: hi",
                             "op": {"type": "append_line", "text": "hi"}})
    assert both.status_code == 422
    nonsense = client.post("/api/documents/edit/apply", headers=H,
                           json={"path": rel, "sha256": digest, "ask": "make it pop somehow"})
    assert nonsense.status_code == 422  # refused with examples, never guessed
    outside = client.post("/api/documents/edit/inspect", headers=H, json={"path": "../settings.json"})
    assert outside.status_code in (403, 404)


def test_documents_ui_has_redo_gaps_copy_text_size_and_format_picker():
    from pathlib import Path
    static = Path(__file__).parent.parent / "mewlith" / "web" / "static"
    js = (static / "document-simple.js").read_text(encoding="utf-8")
    css = (static / "document-simple.css").read_text(encoding="utf-8")
    for marker in ("redoBtn", "doRedo", "typingBurst", "button.ds-fill", "gapPill",
                   "copyDocument", "ds-text-size", "FORMAT_EXTS", "/api/documents/edit/apply",
                   "/api/documents/edit/check", "convert-only", "publish"):
        assert marker in js, marker
    for fmt in ("docx", "pdf", "md", "txt", "csv", "xlsx", "pptx"):
        assert f'fmt: "{fmt}"' in js, fmt
    assert '[data-text="large"]' in css and '[data-text="xlarge"]' in css
    assert ".ds-fmt" in css and "min-height:44px" in css


# ---------------------------------------------------------------------------
# One Files place: auto-detect by magic, route to the right editor
# ---------------------------------------------------------------------------

from mewlith.edit_formats import detect_format_info  # noqa: E402


@pytest.mark.parametrize("name,fmt,editor", [
    ("report.docx", "xlsx", "spreadsheet"),   # Excel wearing a Word name
    ("notes.txt", "pdf", "pdf"),
    ("slides.pdf", "pptx", "slides"),
    ("data.bin", "csv", "spreadsheet"),
    ("letter.xlsx", "docx", "document"),
    ("old.docx", "doc", "document"),          # legacy content, modern name
    ("book.xlsx", "xls", "spreadsheet"),  # legacy Excel, modern name
    ("plain.pdf", "txt", "document"),
])
def test_wrong_extension_detected_by_magic(name, fmt, editor):
    info = detect_format_info(name, build_fixture(fmt))
    assert info["format"] == fmt and info["mismatch"] is True, info


def test_right_extension_and_no_extension():
    assert detect_format_info("a.xlsx", build_fixture("xlsx"))["mismatch"] is False
    info = detect_format_info("a", build_fixture("pptx"))
    assert info["format"] == "pptx" and info["mismatch"] is False
    assert detect_format_info("a", b"one,two\n1,2\n")["format"] == "csv"
    assert detect_format_info("a", b"# Title\n\nwords\n")["format"] == "md"
    with pytest.raises(EditError):
        detect_format_info("a.docx", b"\x00\x01\x02binary")


def test_api_routes_wrong_extension_to_right_editor(client):
    folder = sandbox.default_root() / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "report.docx"  # really Excel
    path.write_bytes(build_fixture("xlsx"))
    r = client.post("/api/documents/edit/inspect", headers=H,
                    json={"path": "uploads/report.docx"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["format"] == "xlsx" and out["editor"] == "spreadsheet"
    assert out["detection"]["mismatch"] is True
    assert "Spreadsheet editor" in out["message"]
    assert out["manual_options"]  # edit-it-yourself options present
    # Editing saves a correctly-named .xlsx copy; original untouched.
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    r2 = client.post("/api/documents/edit/apply", headers=H, json={
        "path": "uploads/report.docx", "sha256": digest,
        "ask": "set cell B2 to 42"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["path"].endswith(".xlsx")
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_files_hub_ui_markers():
    from pathlib import Path
    static = Path(__file__).parent.parent / "mewlith" / "web" / "static"
    js = (static / "document-simple.js").read_text(encoding="utf-8")
    css = (static / "document-simple.css").read_text(encoding="utf-8")
    for marker in ("All your files, one place", "ds-drop", "fromFiles",
                   "dataTransfer", "ds-queue", "renderManual", "Ask AI",
                   "Edit it yourself", "Change this box", "Add a slide",
                   "Add page at the end", "full spreadsheet grid",
                   "editor_label", "detection"):
        assert marker in js, marker
    for marker in (".ds-drop", ".ds-queue-item", ".ds-manual-input",
                   ".ds-cell", "min-height:48px"):
        assert marker in css, marker
