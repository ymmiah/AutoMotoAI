"""Shared foundations: errors, hashing, validation, plain-ask parsing.

Deterministic code does all planning, validation and execution.  A model
may only *advise* by proposing a structured operation; the proposal is
validated here exactly like any other input and discarded if invalid.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
import xml.etree.ElementTree as ET

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_ZIP_ENTRIES = 5000
MAX_UNCOMPRESSED = 256 * 1024 * 1024
MAX_TEXT = 20000
MAX_FIND = 1000

FORMATS = ("docx", "txt", "md", "csv", "xlsx", "pptx", "pdf",
           "doc", "xls", "ppt")
MODERN = ("docx", "txt", "md", "csv", "xlsx", "pptx", "pdf")
LEGACY = {"doc": "docx", "xls": "xlsx", "ppt": "pptx"}
ZIP_FORMATS = ("docx", "xlsx", "pptx")
OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_][A-Za-z0-9_.\- ]*?)\s*\}\}")
CELL_RE = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]*)$")


class EditError(Exception):
    """Base error; message is safe to show to the user."""


class ValidationError(EditError):
    pass


class UnsupportedError(EditError):
    """Honest limit: this operation cannot be done safely for this format."""


class ConvertOnlyError(UnsupportedError):
    def __init__(self, fmt: str):
        self.fmt = fmt
        self.convert_to = LEGACY.get(fmt, "")
        super().__init__(
            f".{fmt} is a legacy binary format and is convert-only here: "
            f"convert a copy to .{self.convert_to} first, then edit that "
            f"copy. The original .{fmt} file is never modified.")


class AskParseError(EditError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_placeholders(text: str) -> list[str]:
    seen: list[str] = []
    for m in PLACEHOLDER_RE.finditer(text or ""):
        name = m.group(1).strip()
        if name not in seen:
            seen.append(name)
    return seen


def fill_placeholder_text(text: str, values: dict) -> tuple[str, int]:
    count = 0

    def repl(m):
        nonlocal count
        name = m.group(1).strip()
        if name in values:
            count += 1
            return str(values[name])
        return m.group(0)

    return PLACEHOLDER_RE.sub(repl, text), count


# --------------------------------------------------------------------------
# Operation schemas.  Every operation is a plain dict with a "type".
# --------------------------------------------------------------------------

# field -> (kind, required)   kind: text, short, int, values, row, bool
OP_FIELDS = {
    "replace_text": {"find": ("short", True), "replace": ("text", True),
                     "slide": ("int", False)},
    "fill_placeholders": {"values": ("values", True)},
    "append_paragraph": {"text": ("text", True), "style": ("short", False)},
    "append_line": {"text": ("text", True)},
    "append_heading": {"text": ("short", True), "level": ("int", False)},
    "set_cell": {"cell": ("short", True), "value": ("text", True),
                 "sheet": ("short", False)},
    "append_row": {"values": ("row", True), "sheet": ("short", False),
                   "allow_ragged": ("bool", False)},
    "set_slide_title": {"slide": ("int", True), "text": ("short", True)},
    "add_slide": {"title": ("short", True), "body": ("text", False)},
    "append_page": {"text": ("text", True)},
}

ALLOWED_OPS = {
    "docx": {"replace_text", "fill_placeholders", "append_paragraph",
             "append_heading"},
    "txt": {"replace_text", "fill_placeholders", "append_paragraph",
            "append_line", "append_heading"},
    "md": {"replace_text", "fill_placeholders", "append_paragraph",
           "append_line", "append_heading"},
    "csv": {"replace_text", "fill_placeholders", "set_cell", "append_row"},
    "xlsx": {"replace_text", "fill_placeholders", "set_cell", "append_row"},
    "pptx": {"replace_text", "fill_placeholders", "set_slide_title",
             "add_slide"},
    # replace/fill are accepted by validation so the handler can refuse
    # them honestly with guidance, instead of a bare "unknown operation".
    "pdf": {"append_page", "replace_text", "fill_placeholders"},
    "doc": set(), "xls": set(), "ppt": set(),
}


def _check_text(value, limit, field):
    if not isinstance(value, str):
        raise ValidationError(f"{field} must be text")
    if "\x00" in value:
        raise ValidationError(f"{field} must not contain NUL bytes")
    if len(value) > limit:
        raise ValidationError(f"{field} is too long (limit {limit})")
    return value


def validate_op(op, fmt: str) -> dict:
    """Return a cleaned copy of *op* or raise ValidationError.

    This is the single gate every operation passes through, whether it
    came from the plain-ask parser, a host program, or a model adviser.
    """
    if fmt not in FORMATS:
        raise ValidationError(f"unknown format: {fmt!r}")
    if fmt in LEGACY:
        raise ConvertOnlyError(fmt)
    if not isinstance(op, dict):
        raise ValidationError("operation must be an object")
    kind = op.get("type")
    if kind not in OP_FIELDS:
        raise ValidationError(f"unknown operation type: {kind!r}")
    if kind not in ALLOWED_OPS[fmt]:
        raise ValidationError(
            f"{kind} is not supported for .{fmt}; supported: "
            + ", ".join(sorted(ALLOWED_OPS[fmt])))
    fields = OP_FIELDS[kind]
    extra = set(op) - set(fields) - {"type"}
    if extra:
        raise ValidationError(f"unexpected fields for {kind}: "
                              + ", ".join(sorted(extra)))
    out = {"type": kind}
    for name, (ftype, required) in fields.items():
        if name not in op or op[name] is None:
            if required:
                raise ValidationError(f"{kind} needs field {name!r}")
            continue
        v = op[name]
        if ftype == "text":
            out[name] = _check_text(v, MAX_TEXT, name)
        elif ftype == "short":
            out[name] = _check_text(v, MAX_FIND, name)
        elif ftype == "int":
            if isinstance(v, bool) or not isinstance(v, int):
                raise ValidationError(f"{name} must be a whole number")
            if not 1 <= v <= 100000:
                raise ValidationError(f"{name} is out of range")
            out[name] = v
        elif ftype == "bool":
            if not isinstance(v, bool):
                raise ValidationError(f"{name} must be true or false")
            out[name] = v
        elif ftype == "values":
            if not isinstance(v, dict) or not v:
                raise ValidationError("values must be a non-empty object")
            if len(v) > 100:
                raise ValidationError("too many placeholder values (limit 100)")
            clean = {}
            for k, val in v.items():
                _check_text(k, 200, "placeholder name")
                if not k.strip():
                    raise ValidationError("placeholder name must not be empty")
                clean[k.strip()] = _check_text(str(val), MAX_TEXT, k)
            out[name] = clean
        elif ftype == "row":
            if not isinstance(v, list) or not v:
                raise ValidationError("row values must be a non-empty list")
            if len(v) > 512:
                raise ValidationError("row is too wide (limit 512)")
            out[name] = [_check_text(str(x), MAX_TEXT, "cell") for x in v]
    # Operation-specific rules.
    if kind == "replace_text" and not out["find"]:
        raise ValidationError("find must not be empty")
    if kind == "set_cell":
        if not CELL_RE.match(out["cell"].strip()):
            raise ValidationError(f"cell must look like B2, got {out['cell']!r}")
        out["cell"] = out["cell"].strip().upper()
        if out["value"].startswith("="):
            _validate_formula(out["value"])
    if kind == "append_heading":
        level = out.get("level", 1)
        if not 1 <= level <= 6:
            raise ValidationError("heading level must be 1 to 6")
        out["level"] = level
        if not out["text"].strip():
            raise ValidationError("heading text must not be empty")
    if kind in ("append_paragraph", "append_page") and not out["text"].strip():
        raise ValidationError("text must not be empty")
    if kind == "append_paragraph" and "style" in out:
        if not re.fullmatch(r"[A-Za-z0-9 ]{1,64}", out["style"]):
            raise ValidationError("style name has unsupported characters")
    return out


def _validate_formula(formula: str) -> None:
    body = formula[1:]
    if not body.strip():
        raise ValidationError("formula is empty")
    if "[" in body or "]" in body:
        raise ValidationError("external-workbook formulas are not allowed")
    if body.count("(") != body.count(")"):
        raise ValidationError("formula brackets are unbalanced")
    if re.search(r"(?i)\b(INDIRECT|HYPERLINK|WEBSERVICE)\s*\(", body):
        raise ValidationError("that formula function is not allowed here")


# --------------------------------------------------------------------------
# Plain-ask parsing: deterministic grammar, no model involved.
# --------------------------------------------------------------------------

ASK_EXAMPLES = [
    'replace "old words" with "new words"',
    "fill {{name}} with Ada",
    "set placeholder name to Ada",
    "append paragraph: Some text",
    "add heading: Summary",
    "add heading 2: Details",
    "append line: Some text",
    "set cell B2 to 42",
    "set cell Sheet1!B2 to =SUM(A1:A2)",
    "add row: Ada, 42, London",
    "set slide 2 title to Results",
    "add slide: Title | Body text",
    "append page: Some text",
]

_Q = r"""(?:"([^"]*)"|'([^']*)'|(.+?))"""


def _pick(groups):
    for g in groups:
        if g is not None:
            return g.strip()
    return ""


def parse_plain_ask(ask: str) -> dict:
    """Turn a plain request into a structured operation, or raise.

    The grammar is deliberately small and predictable.  Anything outside
    it is refused with examples rather than guessed at.
    """
    if not isinstance(ask, str) or not ask.strip():
        raise AskParseError("ask must be non-empty text")
    s = ask.strip()
    low = s.lower()

    m = re.fullmatch(r"(?:replace|change)\s+" + _Q + r"\s+(?:with|to)\s+" + _Q,
                     s, re.I | re.S)
    if m:
        find = _pick(m.groups()[:3])
        repl = _pick(m.groups()[3:])
        if find:
            return {"type": "replace_text", "find": find, "replace": repl}

    m = re.fullmatch(r"(?:fill|set)\s+(?:placeholder\s+)?\{\{\s*([^}]+?)\s*\}\}"
                     r"\s+(?:with|to)\s+(.+)", s, re.I | re.S)
    if m:
        return {"type": "fill_placeholders",
                "values": {m.group(1).strip(): m.group(2).strip()}}

    m = re.fullmatch(r"(?:fill|set)\s+placeholder\s+([A-Za-z0-9_.\- ]+?)"
                     r"\s+(?:with|to)\s+(.+)", s, re.I | re.S)
    if m:
        return {"type": "fill_placeholders",
                "values": {m.group(1).strip(): m.group(2).strip()}}

    m = re.fullmatch(r"fill\s+placeholders?\s+(.+)", s, re.I | re.S)
    if m and "=" in m.group(1):
        values = {}
        for pair in re.split(r"[;,]", m.group(1)):
            if "=" in pair:
                k, v = pair.split("=", 1)
                values[k.strip()] = v.strip()
        if values:
            return {"type": "fill_placeholders", "values": values}

    m = re.fullmatch(r"(?:set\s+)?(?:cell\s+)?(?:([A-Za-z0-9_ ]+)!)?"
                     r"([A-Za-z]{1,3}[1-9][0-9]*)\s+(?:to|=)\s+(.+)",
                     s, re.I | re.S)
    if m and (low.startswith("set") or "!" in s):
        op = {"type": "set_cell", "cell": m.group(2).upper(),
              "value": m.group(3).strip()}
        if m.group(1):
            op["sheet"] = m.group(1).strip()
        return op

    m = re.fullmatch(r"(?:add|append)\s+row\s*:?\s*(.+)", s, re.I | re.S)
    if m:
        raw = m.group(1)
        sep = "|" if "|" in raw else ","
        return {"type": "append_row",
                "values": [p.strip() for p in raw.split(sep)]}

    m = re.fullmatch(r"(?:set|rename)\s+slide\s+(\d+)(?:\s+title)?\s+to\s+(.+)",
                     s, re.I | re.S)
    if m:
        return {"type": "set_slide_title", "slide": int(m.group(1)),
                "text": m.group(2).strip()}

    m = re.fullmatch(r"add\s+slide\s*:?\s*(.+)", s, re.I | re.S)
    if m:
        raw = m.group(1)
        if "|" in raw:
            title, body = raw.split("|", 1)
            return {"type": "add_slide", "title": title.strip(),
                    "body": body.strip()}
        return {"type": "add_slide", "title": raw.strip()}

    m = re.fullmatch(r"(?:add|append)\s+heading(?:\s+([1-6]))?\s*:?\s*(.+)",
                     s, re.I | re.S)
    if m:
        return {"type": "append_heading", "text": m.group(2).strip(),
                "level": int(m.group(1) or 1)}

    m = re.fullmatch(r"(?:add|append)\s+(paragraph|line|page)\s*:?\s*(.+)",
                     s, re.I | re.S)
    if m:
        kind = {"paragraph": "append_paragraph", "line": "append_line",
                "page": "append_page"}[m.group(1).lower()]
        return {"type": kind, "text": m.group(2).strip()}

    raise AskParseError(
        "could not understand that ask. Supported forms include: "
        + "; ".join(ASK_EXAMPLES))


def propose_op(ask: str, fmt: str, adviser=None) -> tuple[dict, str]:
    """Deterministic parse first; a model adviser is only a fallback.

    The adviser receives the ask text and may return a structured
    operation dict.  Its output is validated by the same gate as
    everything else; invalid, empty or failing advice is discarded and
    the original parse error is raised.  The adviser never executes
    anything itself.
    """
    try:
        return validate_op(parse_plain_ask(ask), fmt), "deterministic"
    except AskParseError as parse_error:
        if adviser is None:
            raise
        try:
            proposal = adviser(ask)
        except Exception:
            raise parse_error
        if not isinstance(proposal, dict):
            raise parse_error
        try:
            return validate_op(proposal, fmt), "adviser"
        except EditError:
            raise parse_error


# --------------------------------------------------------------------------
# Zip / XML helpers for the packaged formats (standard library only).
# --------------------------------------------------------------------------

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
    "xml": "http://www.w3.org/XML/1998/namespace",
}
for _prefix, _uri in NS.items():
    if _prefix != "xml":
        ET.register_namespace(_prefix, _uri)
# The spreadsheet main namespace is conventionally the default namespace.
ET.register_namespace("", NS["s"])


def q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


def read_zip(data: bytes) -> list[tuple[zipfile.ZipInfo, bytes]]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise EditError(f"not a valid packaged document: {exc}")
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise EditError("document has too many parts")
    total = sum(i.file_size for i in infos)
    if total > MAX_UNCOMPRESSED:
        raise EditError("document expands beyond the safety limit")
    parts = []
    for info in infos:
        name = info.filename
        if name.startswith(("/", "\\")) or ".." in name.split("/"):
            raise EditError(f"unsafe part name in document: {name!r}")
        parts.append((info, zf.read(name)))
    return parts


def write_zip(parts: list[tuple[zipfile.ZipInfo, bytes]],
              replacements: dict[str, bytes],
              additions: list[tuple[str, bytes]] | None = None) -> bytes:
    """Rewrite a package, copying untouched parts byte-for-byte."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for info, blob in parts:
            new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            new.compress_type = info.compress_type
            new.external_attr = info.external_attr
            zf.writestr(new, replacements.get(info.filename, blob))
        for name, blob in additions or []:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, blob)
    return out.getvalue()


def part_map(parts) -> dict[str, bytes]:
    return {info.filename: blob for info, blob in parts}


def parse_xml(blob: bytes, part: str) -> ET.Element:
    if b"<!DOCTYPE" in blob or b"<!ENTITY" in blob:
        raise EditError(f"{part}: document type declarations are not allowed")
    try:
        return SafeET.fromstring(blob, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise EditError(f"{part}: document type declarations are not allowed") from None
    except ET.ParseError as exc:
        raise EditError(f"{part}: invalid XML ({exc})") from None


def xml_bytes(root: ET.Element) -> bytes:
    raw = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    # Package-level parts (content types, relationships) are written by
    # every producer with a default namespace, and some readers reject
    # prefixed forms even though they are equivalent XML.  Rewrite those
    # two part kinds to the conventional default-namespace spelling.
    for prefix in ("ct", "rel"):
        uri = NS[prefix].encode()
        if b"xmlns:" + prefix.encode() + b'="' + uri + b'"' in raw:
            text = raw.decode("utf-8")
            text = text.replace(f"<{prefix}:", "<").replace(f"</{prefix}:", "</")
            text = text.replace(f' xmlns:{prefix}="{NS[prefix]}"',
                                f' xmlns="{NS[prefix]}"', 1)
            return text.encode("utf-8")
    return raw


def cell_ref_to_rc(ref: str) -> tuple[int, int]:
    m = CELL_RE.match(ref)
    col = 0
    for ch in m.group(1).upper():
        col = col * 26 + (ord(ch) - 64)
    return int(m.group(2)), col


def rc_to_cell_ref(row: int, col: int) -> str:
    letters = ""
    while col:
        col, rem = divmod(col - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{row}"

