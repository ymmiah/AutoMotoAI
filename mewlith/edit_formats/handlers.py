"""Dedicated edit workflows, one per format.

Every handler works on bytes and returns new bytes; nothing here touches
the original file.  Packaged formats (docx/xlsx/pptx) are edited with the
standard library zip and XML tools only, copying every untouched part
byte-for-byte so layout, styles, media and formulas survive.
"""
from __future__ import annotations

import csv
import io
import re
import xml.etree.ElementTree as ET
import zlib

from .common import (
    CELL_RE, ConvertOnlyError, EditError, LEGACY, OLE_MAGIC,
    UnsupportedError, cell_ref_to_rc, fill_placeholder_text,
    find_placeholders, parse_xml, part_map, q, rc_to_cell_ref, read_zip,
    sha256, write_zip, xml_bytes,
)

# ---------------------------------------------------------------------------
# Text formats: txt / md
# ---------------------------------------------------------------------------

def _decode_text(data: bytes) -> tuple[str, bool, str]:
    bom = data.startswith(b"\xef\xbb\xbf")
    raw = data[3:] if bom else data
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise EditError("text is not valid UTF-8; convert it to UTF-8 first")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), bom, newline


def _encode_text(text: str, bom: bool, newline: str) -> bytes:
    if newline == "\r\n":
        text = text.replace("\n", "\r\n")
    return (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")


def inspect_text(fmt: str, data: bytes) -> dict:
    text, bom, newline = _decode_text(data)
    info = {
        "format": fmt, "characters": len(text),
        "lines": text.count("\n") + (1 if text and not text.endswith("\n") else 0),
        "words": len(text.split()), "bom": bom,
        "newline": "CRLF" if newline == "\r\n" else "LF",
        "placeholders": find_placeholders(text),
        "text": text[:30000],
        "empty": not text.strip(),
    }
    if fmt == "md":
        info["headings"] = [
            {"level": len(m.group(1)), "text": m.group(2).strip()}
            for m in re.finditer(r"^(#{1,6})\s+(.+)$", text, re.M)]
        info["links"] = len(re.findall(r"\[[^\]]*\]\([^)]*\)", text))
        info["code_fences"] = text.count("```") // 2
        info["tables"] = len(re.findall(r"^\|.*\|\s*$", text, re.M))
    return info


def apply_text(fmt: str, data: bytes, op: dict) -> tuple[bytes, dict]:
    text, bom, newline = _decode_text(data)
    detail = {"changed_parts": ["<text>"]}
    kind = op["type"]
    if kind == "replace_text":
        detail["replacements"] = text.count(op["find"])
        if not detail["replacements"]:
            raise EditError(f"not found: {op['find']!r}")
        text = text.replace(op["find"], op["replace"])
    elif kind == "fill_placeholders":
        text, detail["replacements"] = fill_placeholder_text(text, op["values"])
        if not detail["replacements"]:
            raise EditError("none of those placeholders were found")
    elif kind in ("append_line", "append_paragraph"):
        sep = "\n" if kind == "append_line" else "\n\n"
        if text and not text.endswith("\n"):
            text += sep
        elif text.endswith("\n") and kind == "append_paragraph":
            text += "\n"
        text += op["text"].strip() + "\n"
    elif kind == "append_heading":
        if text and not text.endswith("\n"):
            text += "\n"
        if text:
            text += "\n"
        if fmt == "md":
            text += "#" * op["level"] + " " + op["text"].strip() + "\n"
        else:
            text += op["text"].strip() + "\n"
            text += ("=" if op["level"] == 1 else "-") * len(op["text"].strip()) + "\n"
    else:  # pragma: no cover - validation prevents this
        raise UnsupportedError(f"{kind} is not supported for .{fmt}")
    return _encode_text(text, bom, newline), detail


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------

def _csv_read(data: bytes):
    text, bom, newline = _decode_text(data)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    return rows, delimiter, bom, newline


def _csv_write(rows, delimiter, bom, newline) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=delimiter, lineterminator="\n",
                        quoting=csv.QUOTE_MINIMAL)
    writer.writerows(rows)
    return _encode_text(buf.getvalue(), bom, newline)


def inspect_csv(data: bytes) -> dict:
    rows, delimiter, bom, newline = _csv_read(data)
    widths = [len(r) for r in rows]
    width = max(widths) if widths else 0
    formula_like = [rc_to_cell_ref(i + 1, j + 1)
                    for i, row in enumerate(rows) for j, cell in enumerate(row)
                    if cell[:1] in ("=", "+", "@")
                    or (cell[:1] == "-" and len(cell) > 1
                        and not cell[1:].replace(".", "", 1).isdigit())]
    return {
        "format": "csv", "rows": len(rows), "columns": width,
        "header": rows[0] if rows else [],
        "delimiter": {"\t": "tab"}.get(delimiter, delimiter),
        "ragged_rows": [i + 1 for i, w in enumerate(widths) if w != width],
        "formula_like_cells": formula_like,
        "placeholders": find_placeholders(
            "\n".join(cell for row in rows for cell in row)),
        "bom": bom, "newline": "CRLF" if newline == "\r\n" else "LF",
        "empty": not rows or all(not c.strip() for r in rows for c in r),
    }


def apply_csv(data: bytes, op: dict) -> tuple[bytes, dict]:
    rows, delimiter, bom, newline = _csv_read(data)
    detail = {"changed_parts": ["<csv>"]}
    kind = op["type"]
    if kind == "replace_text":
        n = 0
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                if op["find"] in cell:
                    n += cell.count(op["find"])
                    rows[i][j] = cell.replace(op["find"], op["replace"])
        if not n:
            raise EditError(f"not found: {op['find']!r}")
        detail["replacements"] = n
    elif kind == "fill_placeholders":
        n = 0
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                rows[i][j], c = fill_placeholder_text(cell, op["values"])
                n += c
        if not n:
            raise EditError("none of those placeholders were found")
        detail["replacements"] = n
    elif kind == "set_cell":
        r, c = cell_ref_to_rc(op["cell"])
        while len(rows) < r:
            rows.append([])
        while len(rows[r - 1]) < c:
            rows[r - 1].append("")
        detail["previous"] = rows[r - 1][c - 1]
        rows[r - 1][c - 1] = op["value"]
    elif kind == "append_row":
        width = max((len(r) for r in rows), default=0)
        if width and len(op["values"]) != width and not op.get("allow_ragged"):
            raise EditError(
                f"row has {len(op['values'])} values but the table is "
                f"{width} columns wide; pass allow_ragged to override")
        rows.append(list(op["values"]))
        detail["row"] = len(rows)
    return _csv_write(rows, delimiter, bom, newline), detail


# ---------------------------------------------------------------------------
# Packaged formats: shared run-aware text replacement
# ---------------------------------------------------------------------------

def _replace_in_paragraph(par, text_tag: str, find: str, repl: str) -> int:
    """Replace text that may be split across runs inside one paragraph.

    Unchanged characters stay in their original run (keeping its
    formatting); replacement characters take the formatting of the run
    where the match started.
    """
    nodes = [el for el in par.iter(text_tag)]
    if not nodes:
        return 0
    joined = "".join(el.text or "" for el in nodes)
    if find not in joined:
        return 0
    owners: list[int] = []
    for idx, el in enumerate(nodes):
        owners.extend([idx] * len(el.text or ""))
    out_chars: list[str] = []
    out_owners: list[int] = []
    count = 0
    pos = 0
    while True:
        hit = joined.find(find, pos)
        if hit < 0:
            out_chars.extend(joined[pos:])
            out_owners.extend(owners[pos:])
            break
        out_chars.extend(joined[pos:hit])
        out_owners.extend(owners[pos:hit])
        start_owner = owners[hit] if hit < len(owners) else len(nodes) - 1
        out_chars.extend(repl)
        out_owners.extend([start_owner] * len(repl))
        count += 1
        pos = hit + len(find)
    rebuilt = [""] * len(nodes)
    for ch, owner in zip(out_chars, out_owners):
        rebuilt[owner] += ch
    for el, new_text in zip(nodes, rebuilt):
        el.text = new_text
        if new_text[:1].isspace() or new_text[-1:].isspace():
            el.set(q("xml", "space"), "preserve")
    return count


def _replace_in_xml(root, par_tag: str, text_tag: str,
                    find: str, repl: str) -> int:
    total = 0
    for par in root.iter(par_tag):
        total += _replace_in_paragraph(par, text_tag, find, repl)
    # Text outside paragraphs (rare) still gets a plain replacement.
    if total == 0:
        for el in root.iter(text_tag):
            if el.text and find in el.text:
                total += el.text.count(find)
                el.text = el.text.replace(find, repl)
    return total


def _fill_in_xml(root, par_tag, text_tag, values) -> int:
    total = 0
    # Fill per placeholder so split-run placeholders are handled too.
    probe = "".join(el.text or "" for el in root.iter(text_tag))
    for name in find_placeholders(probe):
        if name in values:
            for spelling in (f"{{{{{name}}}}}", f"{{{{ {name} }}}}"):
                total += _replace_in_xml(root, par_tag, text_tag,
                                         spelling, values[name])
    # Any remaining spelling variants, node by node.
    for el in root.iter(text_tag):
        if el.text and "{{" in el.text:
            el.text, c = fill_placeholder_text(el.text, values)
            total += c
    return total


def _xml_text(root, text_tag: str) -> str:
    return "".join(el.text or "" for el in root.iter(text_tag))


# ---------------------------------------------------------------------------
# DOCX workflow
# ---------------------------------------------------------------------------

def _docx_text_parts(names) -> list[str]:
    wanted = ["word/document.xml"]
    wanted += sorted(n for n in names
                     if re.fullmatch(r"word/(header|footer)\d*\.xml", n))
    return [n for n in wanted if n in names]


def inspect_docx(data: bytes) -> dict:
    parts = read_zip(data)
    names = part_map(parts)
    if "word/document.xml" not in names:
        raise EditError("package has no main document part; not a .docx file")
    root = parse_xml(names["word/document.xml"], "word/document.xml")
    text = "\n".join(_xml_text(p, q("w", "t"))
                     for p in root.iter(q("w", "p")))
    all_text = text
    for extra in _docx_text_parts(names)[1:]:
        all_text += "\n" + _xml_text(parse_xml(names[extra], extra), q("w", "t"))
    styles = []
    if "word/styles.xml" in names:
        sroot = parse_xml(names["word/styles.xml"], "word/styles.xml")
        styles = [el.get(q("w", "styleId")) for el in sroot.iter(q("w", "style"))]
    return {
        "format": "docx",
        "paragraphs": len(list(root.iter(q("w", "p")))),
        "tables": len(list(root.iter(q("w", "tbl")))),
        "sections": len(list(root.iter(q("w", "sectPr")))),
        "styles": [s for s in styles if s],
        "media_parts": sorted(n for n in names if n.startswith("word/media/")),
        "headers_footers": _docx_text_parts(names)[1:],
        "tracked_changes": len(list(root.iter(q("w", "ins"))))
                           + len(list(root.iter(q("w", "del")))),
        "has_comments": any("comments" in n for n in names),
        "has_macros": any(n.endswith("vbaProject.bin") for n in names),
        "placeholders": find_placeholders(all_text),
        "text": text[:30000],
        "words": len(all_text.split()),
        "empty": not all_text.strip(),
        "parts": sorted(names),
    }


def apply_docx(data: bytes, op: dict) -> tuple[bytes, dict]:
    parts = read_zip(data)
    names = part_map(parts)
    if "word/document.xml" not in names:
        raise EditError("package has no main document part; not a .docx file")
    replacements: dict[str, bytes] = {}
    detail: dict = {}
    kind = op["type"]
    if kind in ("replace_text", "fill_placeholders"):
        total = 0
        for part in _docx_text_parts(names):
            root = parse_xml(names[part], part)
            if kind == "replace_text":
                n = _replace_in_xml(root, q("w", "p"), q("w", "t"),
                                    op["find"], op["replace"])
            else:
                n = _fill_in_xml(root, q("w", "p"), q("w", "t"), op["values"])
            if n:
                replacements[part] = xml_bytes(root)
                total += n
        if not total:
            raise EditError("nothing matched; no change made")
        detail["replacements"] = total
    elif kind in ("append_paragraph", "append_heading"):
        root = parse_xml(names["word/document.xml"], "word/document.xml")
        body = root.find(q("w", "body"))
        if body is None:
            raise EditError("document has no body")
        par = ET.Element(q("w", "p"))
        style = op.get("style")
        if kind == "append_heading":
            style = f"Heading{op.get('level', 1)}"
        if style:
            ppr = ET.SubElement(par, q("w", "pPr"))
            pstyle = ET.SubElement(ppr, q("w", "pStyle"))
            pstyle.set(q("w", "val"), style.replace(" ", ""))
        run = ET.SubElement(par, q("w", "r"))
        node = ET.SubElement(run, q("w", "t"))
        node.text = op["text"].strip()
        if node.text[:1].isspace() or node.text[-1:].isspace():
            node.set(q("xml", "space"), "preserve")
        sect = body.find(q("w", "sectPr"))
        if sect is not None:
            body.insert(list(body).index(sect), par)
        else:
            body.append(par)
        replacements["word/document.xml"] = xml_bytes(root)
        detail["style"] = style
    detail["changed_parts"] = sorted(replacements)
    return write_zip(parts, replacements), detail


# ---------------------------------------------------------------------------
# XLSX workflow
# ---------------------------------------------------------------------------

def _xlsx_sheets(names) -> list[dict]:
    """Sheet name -> worksheet part, following the package relationships."""
    if "xl/workbook.xml" not in names:
        raise EditError("package has no workbook part; not a .xlsx file")
    wb = parse_xml(names["xl/workbook.xml"], "xl/workbook.xml")
    rels = {}
    if "xl/_rels/workbook.xml.rels" in names:
        rroot = parse_xml(names["xl/_rels/workbook.xml.rels"], "rels")
        for rel in rroot.iter(q("rel", "Relationship")):
            rels[rel.get("Id")] = rel.get("Target") or ""
    sheets = []
    for idx, sheet in enumerate(wb.iter(q("s", "sheet")), start=1):
        rid = sheet.get(q("r", "id"))
        target = rels.get(rid, f"worksheets/sheet{idx}.xml")
        part = target.lstrip("/")
        if not part.startswith("xl/"):
            part = "xl/" + part
        sheets.append({"name": sheet.get("name") or f"Sheet{idx}",
                       "part": part})
    if not sheets:
        raise EditError("workbook lists no sheets")
    return sheets


def _xlsx_shared_strings(names) -> list[str]:
    if "xl/sharedStrings.xml" not in names:
        return []
    root = parse_xml(names["xl/sharedStrings.xml"], "xl/sharedStrings.xml")
    return [_xml_text(si, q("s", "t")) for si in root.iter(q("s", "si"))]


def _xlsx_cell_value(cell, shared) -> tuple[str, str | None]:
    """(display value, formula or None) for one cell element."""
    formula_el = cell.find(q("s", "f"))
    formula = formula_el.text if formula_el is not None else None
    ctype = cell.get("t")
    if ctype == "inlineStr":
        is_el = cell.find(q("s", "is"))
        return (_xml_text(is_el, q("s", "t")) if is_el is not None else "",
                formula)
    v_el = cell.find(q("s", "v"))
    raw = v_el.text if v_el is not None and v_el.text is not None else ""
    if ctype == "s" and raw.isdigit() and int(raw) < len(shared):
        return shared[int(raw)], formula
    if ctype == "b":
        return ("TRUE" if raw == "1" else "FALSE"), formula
    return raw, formula


def inspect_xlsx(data: bytes) -> dict:
    parts = read_zip(data)
    names = part_map(parts)
    sheets = _xlsx_sheets(names)
    shared = _xlsx_shared_strings(names)
    sheet_info = []
    formulas: dict[str, str] = {}
    all_text: list[str] = list(shared)
    for sheet in sheets:
        if sheet["part"] not in names:
            raise EditError(f"sheet part missing: {sheet['part']}")
        root = parse_xml(names[sheet["part"]], sheet["part"])
        cells = {}
        max_row = max_col = 0
        for cell in root.iter(q("s", "c")):
            ref = cell.get("r") or ""
            value, formula = _xlsx_cell_value(cell, shared)
            if ref:
                cells[ref] = value
                if formula:
                    formulas[f"{sheet['name']}!{ref}"] = "=" + formula
                if CELL_RE.match(ref):
                    r, c = cell_ref_to_rc(ref)
                    max_row, max_col = max(max_row, r), max(max_col, c)
            if value:
                all_text.append(value)
        sheet_info.append({
            "name": sheet["name"], "part": sheet["part"],
            "rows": max_row, "columns": max_col, "cells": cells,
            "merged": len(list(root.iter(q("s", "mergeCell")))),
        })
    return {
        "format": "xlsx", "sheets": sheet_info,
        "sheet_names": [s["name"] for s in sheets],
        "formulas": formulas,
        "external_links": sorted(n for n in names
                                 if "externalLinks" in n),
        "has_macros": any(n.endswith("vbaProject.bin") for n in names),
        "placeholders": find_placeholders("\n".join(all_text)),
        "empty": all(not s["cells"] for s in sheet_info),
        "parts": sorted(names),
    }


def _xlsx_pick_sheet(sheets, wanted):
    if not wanted:
        return sheets[0]
    for sheet in sheets:
        if sheet["name"].lower() == wanted.lower():
            return sheet
    raise EditError(f"no sheet named {wanted!r}; sheets: "
                    + ", ".join(s["name"] for s in sheets))


def _xlsx_set_cell(root, ref: str, value: str, shared=()) -> str:
    """Set one cell in a worksheet tree; returns the previous display."""
    sheet_data = root.find(q("s", "sheetData"))
    if sheet_data is None:
        sheet_data = ET.SubElement(root, q("s", "sheetData"))
    row_num, col_num = cell_ref_to_rc(ref)
    row_el = None
    for candidate in sheet_data.findall(q("s", "row")):
        if candidate.get("r") == str(row_num):
            row_el = candidate
            break
    if row_el is None:
        row_el = ET.Element(q("s", "row"), {"r": str(row_num)})
        inserted = False
        for idx, candidate in enumerate(sheet_data.findall(q("s", "row"))):
            if int(candidate.get("r") or 0) > row_num:
                sheet_data.insert(idx, row_el)
                inserted = True
                break
        if not inserted:
            sheet_data.append(row_el)
    cell_el = None
    for candidate in row_el.findall(q("s", "c")):
        if candidate.get("r") == ref:
            cell_el = candidate
            break
    previous = ""
    if cell_el is None:
        cell_el = ET.Element(q("s", "c"), {"r": ref})
        inserted = False
        for idx, candidate in enumerate(row_el.findall(q("s", "c"))):
            cref = candidate.get("r") or ""
            if CELL_RE.match(cref) and cell_ref_to_rc(cref)[1] > col_num:
                row_el.insert(idx, cell_el)
                inserted = True
                break
        if not inserted:
            row_el.append(cell_el)
    else:
        previous, _ = _xlsx_cell_value(cell_el, list(shared))
        style = cell_el.get("s")
        for child in list(cell_el):
            cell_el.remove(child)
        for attr in list(cell_el.attrib):
            if attr != "r":
                del cell_el.attrib[attr]
        if style is not None:
            cell_el.set("s", style)
    if value.startswith("="):
        formula = ET.SubElement(cell_el, q("s", "f"))
        formula.text = value[1:]
        # No cached value: readers recalculate.  Recorded as a limit.
    elif re.fullmatch(r"-?\d+(\.\d+)?([eE][+-]?\d+)?", value.strip()):
        v_el = ET.SubElement(cell_el, q("s", "v"))
        v_el.text = value.strip()
    elif value.strip().upper() in ("TRUE", "FALSE"):
        cell_el.set("t", "b")
        v_el = ET.SubElement(cell_el, q("s", "v"))
        v_el.text = "1" if value.strip().upper() == "TRUE" else "0"
    elif value == "":
        pass  # cleared cell, style kept
    else:
        # Inline string: avoids rewriting the shared-strings table, so
        # every other cell keeps pointing at its original string.
        cell_el.set("t", "inlineStr")
        is_el = ET.SubElement(cell_el, q("s", "is"))
        t_el = ET.SubElement(is_el, q("s", "t"))
        t_el.text = value
        if value[:1].isspace() or value[-1:].isspace():
            t_el.set(q("xml", "space"), "preserve")
    return previous


def apply_xlsx(data: bytes, op: dict) -> tuple[bytes, dict]:
    parts = read_zip(data)
    names = part_map(parts)
    sheets = _xlsx_sheets(names)
    replacements: dict[str, bytes] = {}
    detail: dict = {}
    kind = op["type"]
    if kind in ("replace_text", "fill_placeholders"):
        total = 0
        # Shared strings first, then inline strings in each sheet.
        if "xl/sharedStrings.xml" in names:
            root = parse_xml(names["xl/sharedStrings.xml"], "sharedStrings")
            for si in root.iter(q("s", "si")):
                if kind == "replace_text":
                    total += _replace_in_paragraph(
                        si, q("s", "t"), op["find"], op["replace"])
                else:
                    total += _fill_in_xml(si, q("s", "si"), q("s", "t"),
                                          op["values"])
            if total:
                replacements["xl/sharedStrings.xml"] = xml_bytes(root)
        for sheet in sheets:
            root = parse_xml(names[sheet["part"]], sheet["part"])
            n = 0
            for is_el in root.iter(q("s", "is")):
                if kind == "replace_text":
                    n += _replace_in_paragraph(
                        is_el, q("s", "t"), op["find"], op["replace"])
                else:
                    n += _fill_in_xml(is_el, q("s", "is"), q("s", "t"),
                                      op["values"])
            if n:
                replacements[sheet["part"]] = xml_bytes(root)
                total += n
        if not total:
            raise EditError("nothing matched; no change made")
        detail["replacements"] = total
    elif kind == "set_cell":
        sheet = _xlsx_pick_sheet(sheets, op.get("sheet"))
        root = parse_xml(names[sheet["part"]], sheet["part"])
        detail["previous"] = _xlsx_set_cell(
            root, op["cell"], op["value"], _xlsx_shared_strings(names))
        detail["sheet"] = sheet["name"]
        replacements[sheet["part"]] = xml_bytes(root)
    elif kind == "append_row":
        sheet = _xlsx_pick_sheet(sheets, op.get("sheet"))
        root = parse_xml(names[sheet["part"]], sheet["part"])
        max_row = 0
        for cell in root.iter(q("s", "c")):
            ref = cell.get("r") or ""
            if CELL_RE.match(ref):
                max_row = max(max_row, cell_ref_to_rc(ref)[0])
        new_row = max_row + 1
        for idx, value in enumerate(op["values"], start=1):
            _xlsx_set_cell(root, rc_to_cell_ref(new_row, idx), value)
        detail["row"] = new_row
        detail["sheet"] = sheet["name"]
        replacements[sheet["part"]] = xml_bytes(root)
    detail["changed_parts"] = sorted(replacements)
    return write_zip(parts, replacements), detail


# ---------------------------------------------------------------------------
# PPTX workflow
# ---------------------------------------------------------------------------

def _pptx_slide_parts(names) -> list[str]:
    """Slide parts in presentation order, following relationships."""
    if "ppt/presentation.xml" not in names:
        raise EditError("package has no presentation part; not a .pptx file")
    pres = parse_xml(names["ppt/presentation.xml"], "ppt/presentation.xml")
    rels = {}
    if "ppt/_rels/presentation.xml.rels" in names:
        rroot = parse_xml(names["ppt/_rels/presentation.xml.rels"], "rels")
        for rel in rroot.iter(q("rel", "Relationship")):
            rels[rel.get("Id")] = rel.get("Target") or ""
    ordered = []
    for sld_id in pres.iter(q("p", "sldId")):
        target = rels.get(sld_id.get(q("r", "id")), "")
        part = target.lstrip("/")
        if part and not part.startswith("ppt/"):
            part = "ppt/" + part
        if part in names:
            ordered.append(part)
    if not ordered:
        ordered = sorted(
            (n for n in names
             if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=lambda n: int(re.search(r"(\d+)", n).group(1)))
    return ordered


def _pptx_slide_title(root) -> str:
    for shape in root.iter(q("p", "sp")):
        ph = shape.find(f".//{q('p', 'ph')}")
        if ph is not None and ph.get("type") in ("title", "ctrTitle"):
            return _xml_text(shape, q("a", "t"))
    first = root.find(f".//{q('a', 't')}")
    return first.text if first is not None and first.text else ""


def inspect_pptx(data: bytes) -> dict:
    parts = read_zip(data)
    names = part_map(parts)
    slide_parts = _pptx_slide_parts(names)
    pres = parse_xml(names["ppt/presentation.xml"], "ppt/presentation.xml")
    size_el = pres.find(q("p", "sldSz"))
    slides = []
    all_text = []
    for idx, part in enumerate(slide_parts, start=1):
        root = parse_xml(names[part], part)
        text = " ".join(el.text or "" for el in root.iter(q("a", "t")))
        all_text.append(text)
        slides.append({"number": idx, "part": part,
                       "title": _pptx_slide_title(root),
                       "text": text.strip()})
    return {
        "format": "pptx", "slides": slides,
        "slide_count": len(slides),
        "slide_size": ({"cx": size_el.get("cx"), "cy": size_el.get("cy")}
                       if size_el is not None else None),
        "layouts": sorted(n for n in names
                          if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n)),
        "notes_parts": sorted(n for n in names
                              if n.startswith("ppt/notesSlides/")),
        "media_parts": sorted(n for n in names if n.startswith("ppt/media/")),
        "has_macros": any(n.endswith("vbaProject.bin") for n in names),
        "placeholders": find_placeholders("\n".join(all_text)),
        "empty": not any(s["text"] for s in slides),
        "parts": sorted(names),
    }


def _pptx_set_shape_text(shape, text: str) -> None:
    paragraphs = list(shape.iter(q("a", "p")))
    if not paragraphs:
        raise EditError("title shape has no text paragraph")
    first = paragraphs[0]
    nodes = list(first.iter(q("a", "t")))
    if not nodes:
        raise EditError("title shape has no text run")
    nodes[0].text = text
    for extra in nodes[1:]:
        extra.text = ""
    tx_body = shape.find(q("p", "txBody"))
    if tx_body is not None:
        for extra_par in paragraphs[1:]:
            if extra_par in list(tx_body):
                tx_body.remove(extra_par)


def apply_pptx(data: bytes, op: dict) -> tuple[bytes, dict]:
    parts = read_zip(data)
    names = part_map(parts)
    slide_parts = _pptx_slide_parts(names)
    replacements: dict[str, bytes] = {}
    additions: list[tuple[str, bytes]] = []
    detail: dict = {}
    kind = op["type"]
    if kind in ("replace_text", "fill_placeholders"):
        targets = slide_parts
        if op.get("slide"):
            if op["slide"] > len(slide_parts):
                raise EditError(f"slide {op['slide']} does not exist "
                                f"({len(slide_parts)} slides)")
            targets = [slide_parts[op["slide"] - 1]]
        else:
            targets = targets + sorted(
                n for n in names
                if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", n))
        total = 0
        for part in targets:
            root = parse_xml(names[part], part)
            if kind == "replace_text":
                n = _replace_in_xml(root, q("a", "p"), q("a", "t"),
                                    op["find"], op["replace"])
            else:
                n = _fill_in_xml(root, q("a", "p"), q("a", "t"), op["values"])
            if n:
                replacements[part] = xml_bytes(root)
                total += n
        if not total:
            raise EditError("nothing matched; no change made")
        detail["replacements"] = total
    elif kind == "set_slide_title":
        if op["slide"] > len(slide_parts):
            raise EditError(f"slide {op['slide']} does not exist "
                            f"({len(slide_parts)} slides)")
        part = slide_parts[op["slide"] - 1]
        root = parse_xml(names[part], part)
        shape = None
        for candidate in root.iter(q("p", "sp")):
            ph = candidate.find(f".//{q('p', 'ph')}")
            if ph is not None and ph.get("type") in ("title", "ctrTitle"):
                shape = candidate
                break
        if shape is None:
            shape = next(iter(root.iter(q("p", "sp"))), None)
        if shape is None:
            raise EditError("slide has no text shape to title")
        detail["previous"] = _pptx_slide_title(root)
        _pptx_set_shape_text(shape, op["text"])
        replacements[part] = xml_bytes(root)
    elif kind == "add_slide":
        if not slide_parts:
            raise EditError("presentation has no slide to base a new one on")
        source_part = slide_parts[-1]
        root = parse_xml(names[source_part], source_part)
        # Clone the last slide so layout and theme carry over, then set
        # the title and first body shape to the new text.
        shapes = list(root.iter(q("p", "sp")))
        title_shape = body_shape = None
        for shape in shapes:
            ph = shape.find(f".//{q('p', 'ph')}")
            ptype = ph.get("type") if ph is not None else None
            if ptype in ("title", "ctrTitle") and title_shape is None:
                title_shape = shape
            elif body_shape is None and shape is not title_shape:
                body_shape = shape
        if title_shape is None and shapes:
            title_shape = shapes[0]
        if title_shape is not None:
            _pptx_set_shape_text(title_shape, op["title"])
        if body_shape is not None:
            _pptx_set_shape_text(body_shape, op.get("body") or "")
        used = [int(m.group(1)) for n in names
                for m in [re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)] if m]
        new_num = max(used, default=0) + 1
        new_part = f"ppt/slides/slide{new_num}.xml"
        additions.append((new_part, xml_bytes(root)))
        source_rels = (f"ppt/slides/_rels/"
                       f"{source_part.rsplit('/', 1)[1]}.rels")
        if source_rels in names:
            additions.append((f"ppt/slides/_rels/slide{new_num}.xml.rels",
                              names[source_rels]))
        # Content types override for the new part.
        if "[Content_Types].xml" in names:
            ct = parse_xml(names["[Content_Types].xml"], "[Content_Types].xml")
            override = ET.SubElement(ct, q("ct", "Override"))
            override.set("PartName", "/" + new_part)
            override.set("ContentType",
                         "application/vnd.openxmlformats-officedocument."
                         "presentationml.slide+xml")
            replacements["[Content_Types].xml"] = xml_bytes(ct)
        # Presentation relationships: new id pointing at the new slide.
        rels_part = "ppt/_rels/presentation.xml.rels"
        if rels_part not in names:
            raise EditError("presentation relationships part is missing")
        rroot = parse_xml(names[rels_part], rels_part)
        existing = [rel.get("Id") or "" for rel in rroot]
        nums = [int(m.group(1)) for rid in existing
                for m in [re.fullmatch(r"rId(\d+)", rid)] if m]
        new_rid = f"rId{max(nums, default=0) + 1}"
        rel_el = ET.SubElement(rroot, q("rel", "Relationship"))
        rel_el.set("Id", new_rid)
        rel_el.set("Type", "http://schemas.openxmlformats.org/officeDocument"
                           "/2006/relationships/slide")
        rel_el.set("Target", f"slides/slide{new_num}.xml")
        replacements[rels_part] = xml_bytes(rroot)
        # Slide id list in the presentation part.
        pres = parse_xml(names["ppt/presentation.xml"], "ppt/presentation.xml")
        id_list = pres.find(q("p", "sldIdLst"))
        if id_list is None:
            raise EditError("presentation has no slide list")
        ids = [int(el.get("id") or 0) for el in id_list]
        sld_id = ET.SubElement(id_list, q("p", "sldId"))
        sld_id.set("id", str(max(ids, default=255) + 1))
        sld_id.set(q("r", "id"), new_rid)
        replacements["ppt/presentation.xml"] = xml_bytes(pres)
        detail["slide"] = len(slide_parts) + 1
        detail["added_parts"] = [name for name, _ in additions]
    detail["changed_parts"] = sorted(replacements)
    return write_zip(parts, replacements, additions), detail


# ---------------------------------------------------------------------------
# PDF workflow: inspect, extract simple text, append pages incrementally.
# In-place text replacement is refused honestly: rewriting laid-out text
# without the original fonts and layout would corrupt the page.
# ---------------------------------------------------------------------------

_PDF_OBJ_RE = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)endobj", re.S)
_PDF_STRING_RE = re.compile(rb"\((?:\\.|[^\\()])*\)\s*Tj")
_PDF_TJ_ARRAY_RE = re.compile(rb"\[(.*?)\]\s*TJ", re.S)


def _pdf_unescape(raw: bytes) -> str:
    out = bytearray()
    i = 0
    while i < len(raw):
        if raw[i:i + 1] == b"\\" and i + 1 < len(raw):
            nxt = raw[i + 1:i + 2]
            mapping = {b"n": b"\n", b"r": b"\r", b"t": b"\t",
                       b"(": b"(", b")": b")", b"\\": b"\\"}
            if nxt in mapping:
                out.extend(mapping[nxt])
                i += 2
                continue
            if nxt.isdigit():
                j = i + 1
                while j < len(raw) and j < i + 4 and raw[j:j + 1].isdigit():
                    j += 1
                out.append(int(raw[i + 1:j], 8) & 0xFF)
                i = j
                continue
            i += 1
            continue
        out.append(raw[i])
        i += 1
    return out.decode("latin-1", errors="replace")


def _pdf_escape(text: str) -> bytes:
    raw = text.encode("latin-1", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(") \
              .replace(b")", b"\\)")


def _pdf_objects(data: bytes):
    return {int(m.group(1)): m.group(3) for m in _PDF_OBJ_RE.finditer(data)}


def _pdf_streams_text(data: bytes) -> str:
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        blob = m.group(1)
        try:
            blob = zlib.decompress(blob)
        except zlib.error:
            pass
        for sm in _PDF_STRING_RE.finditer(blob):
            inner = sm.group(0)
            inner = inner[1:inner.rfind(b")")]
            chunks.append(_pdf_unescape(inner))
        for am in _PDF_TJ_ARRAY_RE.finditer(blob):
            parts = re.findall(rb"\((?:\\.|[^\\()])*\)", am.group(1))
            chunks.append("".join(_pdf_unescape(p[1:-1]) for p in parts))
    return "\n".join(chunks)


def inspect_pdf(data: bytes) -> dict:
    if not data.startswith(b"%PDF-"):
        raise EditError("file does not start with a PDF header")
    objects = _pdf_objects(data)
    pages = sum(1 for body in objects.values()
                if re.search(rb"/Type\s*/Page(?![a-zA-Z])", body))
    title = None
    m = re.search(rb"/Title\s*\((?:\\.|[^\\()])*\)", data)
    if m:
        raw = m.group(0)
        title = _pdf_unescape(raw[raw.find(b"(") + 1:-1])
    text = _pdf_streams_text(data)
    return {
        "format": "pdf",
        "version": data[5:8].decode("latin-1", errors="replace"),
        "pages": pages,
        "objects": len(objects),
        "title": title,
        "text": text,
        "words": len(text.split()),
        "placeholders": find_placeholders(text),
        "encrypted": b"/Encrypt" in data,
        "has_javascript": bool(re.search(rb"/JavaScript|/JS\b", data)),
        "has_embedded_files": b"/EmbeddedFile" in data,
        "has_eof": b"%%EOF" in data[-2048:],
        "empty": pages == 0,
    }


def apply_pdf(data: bytes, op: dict) -> tuple[bytes, dict]:
    if op["type"] in ("replace_text", "fill_placeholders"):
        raise UnsupportedError(
            "in-place text editing is not offered for PDF: the text is "
            "already laid out with its fonts, and rewriting it blind "
            "would corrupt the page. Append a correction page instead "
            "(append page: ...), or edit the source document and "
            "export a fresh PDF.")
    if op["type"] != "append_page":  # pragma: no cover
        raise UnsupportedError(f"{op['type']} is not supported for .pdf")
    info = inspect_pdf(data)
    if info["encrypted"]:
        raise UnsupportedError("encrypted PDFs cannot be edited here")
    objects = _pdf_objects(data)
    catalog_num = pages_num = None
    pages_body = b""
    for num, body in objects.items():
        if re.search(rb"/Type\s*/Catalog", body):
            catalog_num = num
            m = re.search(rb"/Pages\s+(\d+)\s+\d+\s+R", body)
            if m:
                pages_num = int(m.group(1))
    if catalog_num is None or pages_num is None or pages_num not in objects:
        raise UnsupportedError(
            "the document catalogue is not readable in plain form "
            "(it may use compressed object streams), so a page cannot "
            "be appended safely here")
    pages_body = objects[pages_num]
    kids_m = re.search(rb"/Kids\s*\[(.*?)\]", pages_body, re.S)
    count_m = re.search(rb"/Count\s+(\d+)", pages_body)
    if not kids_m or not count_m:
        raise UnsupportedError("the page tree is not readable in plain form")
    kids = kids_m.group(1).strip()
    count = int(count_m.group(1))
    mediabox_m = re.search(rb"/MediaBox\s*\[[^\]]*\]", pages_body)
    mediabox = mediabox_m.group(0) if mediabox_m else b"/MediaBox [0 0 595 842]"

    lines: list[str] = []
    for paragraph in op["text"].split("\n"):
        while len(paragraph) > 92:
            cut = paragraph.rfind(" ", 0, 92)
            cut = cut if cut > 20 else 92
            lines.append(paragraph[:cut])
            paragraph = paragraph[cut:].lstrip()
        lines.append(paragraph)
    content = [b"BT /F1 12 Tf 56 786 Td 16 TL"]
    for idx, line in enumerate(lines[:44]):
        if idx:
            content.append(b"T*")
        content.append(b"(" + _pdf_escape(line) + b") Tj")
    content.append(b"ET")
    stream = b"\n".join(content)

    next_num = max(objects) + 1
    page_num, content_num, font_num = next_num, next_num + 1, next_num + 2
    new_objects = {
        page_num: (b"<< /Type /Page /Parent " + str(pages_num).encode()
                   + b" 0 R " + mediabox
                   + b" /Resources << /Font << /F1 " + str(font_num).encode()
                   + b" 0 R >> >> /Contents " + str(content_num).encode()
                   + b" 0 R >>"),
        content_num: (b"<< /Length " + str(len(stream)).encode()
                      + b" >>\nstream\n" + stream + b"\nendstream"),
        font_num: b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
        pages_num: (b"<< /Type /Pages /Kids [" + kids + b" "
                    + str(page_num).encode() + b" 0 R] /Count "
                    + str(count + 1).encode() + b" " + mediabox + b" >>"),
    }
    # Incremental update: original bytes stay verbatim as a prefix.
    out = bytearray(data)
    if not out.endswith(b"\n"):
        out.extend(b"\n")
    offsets = {}
    for num in sorted(new_objects):
        offsets[num] = len(out)
        out.extend(f"{num} 0 obj\n".encode())
        out.extend(new_objects[num])
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    prev_m = list(re.finditer(rb"startxref\s+(\d+)", data))
    prev = int(prev_m[-1].group(1)) if prev_m else 0
    out.extend(b"xref\n")
    # Group consecutive object numbers into subsections.
    nums = sorted(offsets)
    groups: list[list[int]] = [[nums[0]]]
    for num in nums[1:]:
        if num == groups[-1][-1] + 1:
            groups[-1].append(num)
        else:
            groups.append([num])
    for group in groups:
        out.extend(f"{group[0]} {len(group)}\n".encode())
        for num in group:
            out.extend(f"{offsets[num]:010d} 00000 n \n".encode())
    size = max(max(objects), font_num) + 1
    out.extend(b"trailer\n<< /Size " + str(size).encode()
               + b" /Root " + str(catalog_num).encode()
               + b" 0 R /Prev " + str(prev).encode() + b" >>\n")
    out.extend(b"startxref\n" + str(xref_pos).encode() + b"\n%%EOF\n")
    return bytes(out), {"changed_parts": ["<appended-page>"],
                        "pages_before": count, "pages_after": count + 1,
                        "original_prefix_preserved": True}


# ---------------------------------------------------------------------------
# Legacy formats: inspect and convert-only guidance.
# ---------------------------------------------------------------------------

def inspect_legacy(fmt: str, data: bytes) -> dict:
    is_ole = data.startswith(OLE_MAGIC)
    is_zip = data.startswith(b"PK\x03\x04")
    note = ("legacy binary container recognised"
            if is_ole else
            "content does not look like a legacy binary container"
            + ("; it looks like a modern packaged document, so the "
               "extension is probably wrong" if is_zip else ""))
    return {
        "format": fmt, "editable": False, "convert_only": True,
        "convert_to": LEGACY[fmt], "legacy_container": is_ole,
        "looks_like_modern_package": is_zip, "note": note,
        "bytes": len(data), "placeholders": [], "empty": len(data) == 0,
        "workflow": (f"convert a copy to .{LEGACY[fmt]} with a converter "
                     f"you trust, then edit the converted copy here; "
                     f"the original .{fmt} stays untouched"),
    }


def conversion_plan(fmt: str, converter=None) -> dict:
    """Describe (or, with a host-supplied converter, perform) conversion.

    No converter is bundled: the host may pass a callable taking
    (fmt, data) and returning (new_fmt, new_data).  Without one this
    returns the honest plan only.
    """
    if fmt not in LEGACY:
        raise EditError(f".{fmt} is not a legacy format")
    plan = {"from": fmt, "to": LEGACY[fmt], "convert_only": True,
            "converter_supplied": converter is not None}
    return plan


# ---------------------------------------------------------------------------
# Dispatch + preservation checks
# ---------------------------------------------------------------------------

def inspect_bytes(fmt: str, data: bytes) -> dict:
    if fmt == "docx":
        return inspect_docx(data)
    if fmt == "xlsx":
        return inspect_xlsx(data)
    if fmt == "pptx":
        return inspect_pptx(data)
    if fmt == "pdf":
        return inspect_pdf(data)
    if fmt == "csv":
        return inspect_csv(data)
    if fmt in ("txt", "md"):
        return inspect_text(fmt, data)
    if fmt in LEGACY:
        return inspect_legacy(fmt, data)
    raise EditError(f"unknown format: {fmt!r}")


def apply_bytes(fmt: str, data: bytes, op: dict) -> tuple[bytes, dict]:
    if fmt in LEGACY:
        raise ConvertOnlyError(fmt)
    if fmt == "docx":
        return apply_docx(data, op)
    if fmt == "xlsx":
        return apply_xlsx(data, op)
    if fmt == "pptx":
        return apply_pptx(data, op)
    if fmt == "pdf":
        return apply_pdf(data, op)
    if fmt == "csv":
        return apply_csv(data, op)
    if fmt in ("txt", "md"):
        return apply_text(fmt, data, op)
    raise EditError(f"unknown format: {fmt!r}")


def preservation_check(fmt: str, before: bytes, after: bytes,
                       op: dict, detail: dict) -> dict:
    """Verify the edit changed only what it was supposed to change.

    Returns {"ok": bool, "checks": [{name, status, detail}]}.  A failed
    check means the session must roll the edit back.
    """
    checks = []

    def add(name, ok, detail_text):
        checks.append({"name": name,
                       "status": "pass" if ok else "fail",
                       "detail": detail_text})

    if fmt in ("docx", "xlsx", "pptx"):
        before_parts = {i.filename: sha256(b) for i, b in read_zip(before)}
        after_parts = {i.filename: sha256(b) for i, b in read_zip(after)}
        allowed = set(detail.get("changed_parts", []))
        added = set(after_parts) - set(before_parts)
        removed = set(before_parts) - set(after_parts)
        unexpected = [name for name in before_parts
                      if name in after_parts
                      and before_parts[name] != after_parts[name]
                      and name not in allowed]
        add("untouched parts byte-identical", not unexpected,
            "changed without permission: " + ", ".join(unexpected)
            if unexpected else
            f"{len(before_parts) - len(allowed)} parts copied unchanged")
        add("no parts removed", not removed,
            "removed: " + ", ".join(sorted(removed)) if removed
            else "all original parts still present")
        declared_added = set(detail.get("added_parts", []))
        add("added parts declared", added <= declared_added,
            "undeclared additions: " + ", ".join(sorted(added - declared_added))
            if added - declared_added else
            f"{len(added)} part(s) added as declared")
    before_info = inspect_bytes(fmt, before)
    after_info = inspect_bytes(fmt, after)
    if fmt == "docx":
        add("section layout kept",
            before_info["sections"] == after_info["sections"],
            f"sections {before_info['sections']} -> {after_info['sections']}")
        add("tables kept", before_info["tables"] == after_info["tables"],
            f"tables {before_info['tables']} -> {after_info['tables']}")
        add("media kept",
            before_info["media_parts"] == after_info["media_parts"],
            f"{len(after_info['media_parts'])} media part(s)")
        add("styles kept", before_info["styles"] == after_info["styles"],
            f"{len(after_info['styles'])} styles")
    elif fmt == "xlsx":
        add("sheet names kept",
            before_info["sheet_names"] == after_info["sheet_names"],
            ", ".join(after_info["sheet_names"]))
        target = None
        if op["type"] == "set_cell":
            sheet = op.get("sheet") or before_info["sheet_names"][0]
            target = f"{sheet}!{op['cell']}"
        lost = {k: v for k, v in before_info["formulas"].items()
                if after_info["formulas"].get(k) != v and k != target}
        add("formulas kept", not lost,
            "changed/lost: " + ", ".join(sorted(lost)) if lost
            else f"{len(after_info['formulas'])} formula(s) intact")
        merged_before = sum(s["merged"] for s in before_info["sheets"])
        merged_after = sum(s["merged"] for s in after_info["sheets"])
        add("merged cells kept", merged_before == merged_after,
            f"merged ranges {merged_before} -> {merged_after}")
    elif fmt == "pptx":
        expected = before_info["slide_count"] + (
            1 if op["type"] == "add_slide" else 0)
        add("slide count as expected",
            after_info["slide_count"] == expected,
            f"slides {before_info['slide_count']} -> "
            f"{after_info['slide_count']}")
        add("slide size kept",
            before_info["slide_size"] == after_info["slide_size"],
            f"size {after_info['slide_size']}")
        add("layouts kept", before_info["layouts"] == after_info["layouts"],
            f"{len(after_info['layouts'])} layout(s)")
        add("media kept",
            before_info["media_parts"] == after_info["media_parts"],
            f"{len(after_info['media_parts'])} media part(s)")
    elif fmt == "pdf":
        add("original bytes preserved as prefix",
            after.startswith(before.rstrip(b"\n")[:len(before.rstrip(b"\n"))])
            and after[:len(before)] == before,
            "incremental update; earlier revisions untouched")
        add("page count grew by one",
            after_info["pages"] == before_info["pages"] + 1,
            f"pages {before_info['pages']} -> {after_info['pages']}")
    elif fmt in ("txt", "md", "csv"):
        add("encoding markers kept",
            before_info["bom"] == after_info["bom"]
            and before_info["newline"] == after_info["newline"],
            f"BOM={after_info['bom']}, newline={after_info['newline']}")
        if fmt == "md" and op["type"] != "append_heading":
            add("headings kept",
                len(before_info["headings"]) == len(after_info["headings"]),
                f"headings {len(before_info['headings'])} -> "
                f"{len(after_info['headings'])}")
        if fmt == "csv":
            add("delimiter kept",
                before_info["delimiter"] == after_info["delimiter"],
                f"delimiter {after_info['delimiter']!r}")
    return {"ok": all(c["status"] == "pass" for c in checks),
            "checks": checks}
