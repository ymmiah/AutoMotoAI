"""Bounded streaming helpers for large tabular files (CSV and XLSX).

Design rules:

* Nothing here loads a whole data file into memory. CSV is read with the
  :mod:`csv` module row by row; XLSX is read by streaming the sheet XML out
  of the zip container with ``defusedxml.ElementTree.iterparse``. Callers consume rows
  in chunks, a window, or a single-pass summary (stats / group-by / dedupe).
* Every unbounded structure (distinct-value counters, dedupe hashes, group
  table, join hash index, shared-string table) has an explicit cap in
  :class:`Limits`. Crossing a cap raises :class:`CapExceededError` naming
  the limit, instead of silently growing until the process runs out of
  memory. Memory caps are enforced against a documented estimate
  (payload length plus a per-entry overhead), not an exact measurement.
* Values are returned as strings (or ``None`` for a missing field), exactly
  as stored. Numbers in XLSX cells come back as their stored decimal text;
  dates come back as their stored serial number text (no date conversion).
  Interpretation (numeric stats, aggregates) happens in the summary
  functions, never by mutating the rows.
* Input is untrusted: file-size, row, column and cell-size caps apply
  before and during streaming, zip containers are checked for expansion
  beyond the byte cap, and XML with a DOCTYPE/ENTITY declaration is
  rejected outright (entity-expansion attacks).
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import os
import posixpath
import zipfile
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

__all__ = [
    "BigDataError",
    "CapExceededError",
    "Limits",
    "sniff_encoding",
    "sniff_delimiter",
    "csv_header",
    "iter_csv_rows",
    "iter_csv_chunks",
    "xlsx_sheet_names",
    "xlsx_header",
    "iter_xlsx_rows",
    "iter_xlsx_chunks",
    "column_stats",
    "stats_csv",
    "stats_xlsx",
    "dedupe_rows",
    "dedupe_csv",
    "groupby_summary",
    "groupby_csv",
    "iter_join_csvs",
    "join_csvs",
    "window_rows",
    "csv_window",
    "xlsx_window",
]

# Rough per-entry overhead (dict slot + object headers) used for the
# estimated-memory caps. Deliberately conservative, not exact.
_ENTRY_OVERHEAD = 72
_SAMPLE_BYTES = 65536
# Workbook / relationship parts are small; anything bigger is not legitimate.
_SMALL_XML_CAP = 16 * 1024 * 1024


class BigDataError(ValueError):
    """Malformed input, bad arguments, or an unreadable tabular file."""


class CapExceededError(BigDataError):
    """An explicit :class:`Limits` cap was crossed while streaming."""

    def __init__(self, limit: str, maximum: int, observed: int):
        self.limit = limit
        self.maximum = maximum
        self.observed = observed
        super().__init__(f"{limit} cap exceeded: {observed} > {maximum}")


@dataclass(frozen=True)
class Limits:
    """Explicit caps for every streaming operation.

    ``max_memory_bytes`` bounds the *estimated* size of in-memory indexes
    (distinct counters, dedupe hashes, group table, join hash side,
    shared strings). ``max_bytes`` bounds the input file size and, for
    XLSX, the total uncompressed size of the container.
    """

    max_rows: int = 5_000_000
    max_bytes: int = 1 << 30
    max_columns: int = 4096
    max_cell_chars: int = 1_000_000
    max_distinct: int = 250_000  # distinct values tracked per column
    max_groups: int = 250_000
    max_hash_entries: int = 2_000_000  # dedupe hashes kept
    max_join_rows: int = 1_000_000  # rows held on the hash side of a join
    max_shared_strings: int = 1_000_000
    max_memory_bytes: int = 512 << 20
    max_window: int = 10_000

    def __post_init__(self) -> None:
        for name in (
            "max_rows", "max_bytes", "max_columns", "max_cell_chars",
            "max_distinct", "max_groups", "max_hash_entries",
            "max_join_rows", "max_shared_strings", "max_memory_bytes",
            "max_window",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise BigDataError(f"Limits.{name} must be a positive int, got {value!r}")


_DEFAULT = Limits()


def _limits(limits: Limits | None) -> Limits:
    return _DEFAULT if limits is None else limits


def _check_chunk_size(chunk_size: int) -> int:
    if not isinstance(chunk_size, int) or isinstance(chunk_size, bool) or chunk_size < 1:
        raise BigDataError(f"chunk_size must be a positive int, got {chunk_size!r}")
    return chunk_size


def _check_file(path: str | os.PathLike, limits: Limits) -> Path:
    p = Path(path)
    if not p.is_file():
        raise BigDataError(f"no such file: {path}")
    size = p.stat().st_size
    if size > limits.max_bytes:
        raise CapExceededError("max_bytes", limits.max_bytes, size)
    return p


def _normalise_header(raw: Sequence[str | None], limits: Limits) -> list[str]:
    """Strip names, name blanks ``col_N``, de-duplicate with ``_2`` suffixes."""
    if len(raw) > limits.max_columns:
        raise CapExceededError("max_columns", limits.max_columns, len(raw))
    header: list[str] = []
    seen: Counter[str] = Counter()
    for i, name in enumerate(raw, start=1):
        text = (name or "").strip()
        if len(text) > limits.max_cell_chars:
            raise CapExceededError("max_cell_chars", limits.max_cell_chars, len(text))
        if not text:
            text = f"col_{i}"
        seen[text] += 1
        header.append(text if seen[text] == 1 else f"{text}_{seen[text]}")
    return header


def _row_dict(header: list[str], values: Sequence[str | None], limits: Limits,
              row_number: int) -> dict[str, str | None]:
    if len(values) > len(header):
        raise BigDataError(
            f"row {row_number} has {len(values)} fields but the header has {len(header)}"
        )
    row: dict[str, str | None] = {}
    for i, name in enumerate(header):
        value = values[i] if i < len(values) else None
        if value is not None and len(value) > limits.max_cell_chars:
            raise CapExceededError("max_cell_chars", limits.max_cell_chars, len(value))
        row[name] = value
    return row


def _chunked(rows: Iterator[dict[str, str | None]], chunk_size: int) -> Iterator[list[dict]]:
    chunk: list[dict] = []
    for row in rows:
        chunk.append(row)
        if len(chunk) >= chunk_size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


# --------------------------------------------------------------------------
# Encoding / delimiter sniffing (simple, sample-based)
# --------------------------------------------------------------------------

_BOMS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def sniff_encoding(sample: bytes) -> str:
    """Guess the encoding of a byte sample.

    BOMs win. NUL-byte patterns suggest UTF-16 without a BOM. Otherwise
    valid UTF-8 is UTF-8, and anything else falls back to cp1252 (or
    latin-1 when the sample contains bytes cp1252 leaves undefined).
    This is a heuristic for the common cases, not a detector library.
    """
    for bom, encoding in _BOMS:
        if sample.startswith(bom):
            return encoding
    if len(sample) >= 4:
        even_nuls = sum(1 for i in range(0, min(len(sample), 4096), 2) if sample[i] == 0)
        odd_nuls = sum(1 for i in range(1, min(len(sample), 4096), 2) if sample[i] == 0)
        pairs = min(len(sample), 4096) // 2
        if pairs and odd_nuls > pairs * 0.3 and even_nuls == 0:
            return "utf-16-le"
        if pairs and even_nuls > pairs * 0.3 and odd_nuls == 0:
            return "utf-16-be"
    try:
        # final=False tolerates a multi-byte character cut by the sample.
        codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
        return "utf-8"
    except UnicodeDecodeError:
        undefined = {0x81, 0x8D, 0x8F, 0x90, 0x9D}
        return "latin-1" if undefined.intersection(sample) else "cp1252"


def sniff_delimiter(text_sample: str) -> str:
    """Guess the field delimiter of a decoded text sample."""
    try:
        return csv.Sniffer().sniff(text_sample, delimiters=",;\t|").delimiter
    except csv.Error:
        first = next((ln for ln in text_sample.splitlines() if ln.strip()), "")
        counts = {d: first.count(d) for d in ",;\t|"}
        best = max(counts, key=lambda d: counts[d])
        return best if counts[best] else ","


# --------------------------------------------------------------------------
# CSV streaming
# --------------------------------------------------------------------------

@contextmanager
def _csv_source(path, limits, *, encoding=None, delimiter=None, has_header=True):
    """Yield ``(header, row_iterator)`` for a CSV file, streaming."""
    p = _check_file(path, limits)
    with p.open("rb") as fh:
        sample = fh.read(_SAMPLE_BYTES)
    enc = encoding or sniff_encoding(sample)
    try:
        codecs.lookup(enc)
    except LookupError:
        raise BigDataError(f"unknown encoding: {enc!r}") from None
    if delimiter is not None and len(delimiter) != 1:
        raise BigDataError(f"delimiter must be a single character, got {delimiter!r}")
    delim = delimiter or sniff_delimiter(sample.decode(enc, errors="replace"))

    fh = p.open("r", encoding=enc, newline="")
    previous_field_limit = csv.field_size_limit()
    csv.field_size_limit(max(previous_field_limit, limits.max_cell_chars))
    try:
        reader = csv.reader(fh, delimiter=delim)

        def raw_rows() -> Iterator[list[str]]:
            try:
                for raw in reader:
                    if not raw:  # blank line
                        continue
                    yield raw
            except csv.Error as exc:
                if "field larger than field limit" in str(exc):
                    raise CapExceededError(
                        "max_cell_chars", limits.max_cell_chars, limits.max_cell_chars + 1
                    ) from None
                raise BigDataError(f"CSV parse error near line {reader.line_num}: {exc}") from None
            except UnicodeDecodeError as exc:
                raise BigDataError(
                    f"cannot decode {p.name} as {enc} ({exc}); pass encoding= explicitly"
                ) from None

        raw_iter = raw_rows()
        first = next(raw_iter, None)
        if first is None:
            yield [], iter(())
            return
        if has_header:
            header = _normalise_header(first, limits)
            pending: list[list[str]] = []
        else:
            header = _normalise_header([None] * len(first), limits)
            pending = [first]

        def rows() -> Iterator[dict[str, str | None]]:
            count = 0
            for raw in pending:
                count += 1
                if count > limits.max_rows:
                    raise CapExceededError("max_rows", limits.max_rows, count)
                yield _row_dict(header, raw, limits, count)
            for raw in raw_iter:
                count += 1
                if count > limits.max_rows:
                    raise CapExceededError("max_rows", limits.max_rows, count)
                yield _row_dict(header, raw, limits, count)

        yield header, rows()
    finally:
        csv.field_size_limit(previous_field_limit)
        fh.close()


def csv_header(path, *, limits: Limits | None = None, encoding=None,
               delimiter=None, has_header=True) -> list[str]:
    """Return the (normalised) header of a CSV file without reading it all."""
    with _csv_source(path, _limits(limits), encoding=encoding,
                     delimiter=delimiter, has_header=has_header) as (header, _rows):
        return header


def iter_csv_rows(path, *, limits: Limits | None = None, encoding=None,
                  delimiter=None, has_header=True) -> Iterator[dict[str, str | None]]:
    """Stream CSV rows as dicts. Missing trailing fields are ``None``;
    a row wider than the header is an explicit error, never truncated."""
    with _csv_source(path, _limits(limits), encoding=encoding,
                     delimiter=delimiter, has_header=has_header) as (_header, rows):
        yield from rows


def iter_csv_chunks(path, chunk_size: int = 1000, **kwargs) -> Iterator[list[dict]]:
    """Stream CSV rows in lists of at most ``chunk_size`` dicts."""
    yield from _chunked(iter_csv_rows(path, **kwargs), _check_chunk_size(chunk_size))


# --------------------------------------------------------------------------
# XLSX streaming (zip container + iterparse over the sheet XML)
# --------------------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _GuardedReader:
    """File wrapper that rejects DOCTYPE/ENTITY markup while streaming.

    ElementTree does not fetch external entities, but internal entities
    would be expanded by the underlying parser, so any declaration is
    refused. A literal occurrence inside CDATA is refused too (safe
    false positive).
    """

    _NEEDLES = (b"<!doctype", b"<!entity")

    def __init__(self, raw):
        self._raw = raw
        self._tail = b""

    def read(self, size: int = -1) -> bytes:
        data = self._raw.read(65536 if size is None or size < 0 else size)
        if data:
            window = (self._tail + data).lower()
            for needle in self._NEEDLES:
                if needle in window:
                    raise BigDataError("XML with DOCTYPE/ENTITY declarations is not accepted")
            self._tail = window[-16:]
        return data


def _open_zip(path, limits: Limits) -> zipfile.ZipFile:
    p = _check_file(path, limits)
    try:
        zf = zipfile.ZipFile(p)
    except zipfile.BadZipFile:
        raise BigDataError(f"not a valid XLSX (zip) file: {p.name}") from None
    total = sum(info.file_size for info in zf.infolist())
    if total > limits.max_bytes:
        zf.close()
        raise CapExceededError("max_bytes (uncompressed)", limits.max_bytes, total)
    return zf


def _read_small_xml(zf: zipfile.ZipFile, name: str) -> ET.Element:
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise BigDataError(f"XLSX is missing {name}") from None
    if info.file_size > _SMALL_XML_CAP:
        raise CapExceededError("max_bytes (workbook part)", _SMALL_XML_CAP, info.file_size)
    try:
        data = zf.read(name)
    except (KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        raise BigDataError(f"cannot read {name}: {exc}") from None
    lowered = data.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise BigDataError("XML with DOCTYPE/ENTITY declarations is not accepted")
    try:
        return SafeET.fromstring(data, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except DefusedXmlException:
        raise BigDataError("XML with DOCTYPE/ENTITY declarations is not accepted") from None
    except ET.ParseError as exc:
        raise BigDataError(f"malformed XML in {name}: {exc}") from None


def _sheet_map(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Return ``[(sheet_name, zip_member_path), ...]`` in workbook order."""
    workbook = _read_small_xml(zf, "xl/workbook.xml")
    rels = _read_small_xml(zf, "xl/_rels/workbook.xml.rels")
    targets: dict[str, str] = {}
    for rel in rels.iter():
        if _local(rel.tag) != "Relationship":
            continue
        if rel.get("TargetMode") == "External":
            continue
        rid, target = rel.get("Id"), rel.get("Target")
        if rid and target:
            if target.startswith("/"):
                targets[rid] = posixpath.normpath(target.lstrip("/"))
            else:
                targets[rid] = posixpath.normpath(posixpath.join("xl", target))
    sheets: list[tuple[str, str]] = []
    for elem in workbook.iter():
        if _local(elem.tag) != "sheet":
            continue
        name = elem.get("name") or f"Sheet{len(sheets) + 1}"
        rid = next((v for k, v in elem.attrib.items() if _local(k) == "id"), None)
        member = targets.get(rid or "")
        if member is None:
            raise BigDataError(f"sheet {name!r} has no resolvable worksheet part")
        sheets.append((name, member))
    if not sheets:
        raise BigDataError("workbook contains no sheets")
    return sheets


def xlsx_sheet_names(path, *, limits: Limits | None = None) -> list[str]:
    with _open_zip(path, _limits(limits)) as zf:
        return [name for name, _member in _sheet_map(zf)]


def _load_shared_strings(zf: zipfile.ZipFile, limits: Limits) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    strings: list[str] = []
    estimated = 0
    try:
        raw = zf.open("xl/sharedStrings.xml")
    except (KeyError, RuntimeError) as exc:
        raise BigDataError(f"cannot read shared strings: {exc}") from None
    with raw:
        try:
            for _event, elem in SafeET.iterparse(_GuardedReader(raw), events=("end",),
                                                 forbid_dtd=True, forbid_entities=True, forbid_external=True):
                if _local(elem.tag) != "si":
                    continue
                text = _rich_text(elem)
                if len(text) > limits.max_cell_chars:
                    raise CapExceededError("max_cell_chars", limits.max_cell_chars, len(text))
                strings.append(text)
                if len(strings) > limits.max_shared_strings:
                    raise CapExceededError(
                        "max_shared_strings", limits.max_shared_strings, len(strings))
                estimated += len(text) + _ENTRY_OVERHEAD
                if estimated > limits.max_memory_bytes:
                    raise CapExceededError("max_memory_bytes", limits.max_memory_bytes, estimated)
                elem.clear()
        except DefusedXmlException:
            raise BigDataError("XML with DOCTYPE/ENTITY declarations is not accepted") from None
        except ET.ParseError as exc:
            raise BigDataError(f"malformed shared-strings XML: {exc}") from None
    return strings


def _rich_text(elem: ET.Element) -> str:
    """Concatenate ``<t>`` descendants, skipping phonetic (``<rPh>``) runs."""
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        name = _local(node.tag)
        if name == "rPh":
            return
        if name == "t":
            parts.append(node.text or "")
            return
        for child in node:
            walk(child)

    walk(elem)
    return "".join(parts)


def _column_index(ref: str) -> int | None:
    """``'BC12'`` -> 54 (0-based). ``None`` when the ref has no letters."""
    index = 0
    seen = False
    for ch in ref:
        if ch.isalpha():
            seen = True
            index = index * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return index - 1 if seen else None


def _cell_value(cell: ET.Element, shared: list[str]) -> str | None:
    cell_type = cell.get("t", "n")
    value_text: str | None = None
    inline: ET.Element | None = None
    for child in cell:
        name = _local(child.tag)
        if name == "v":
            value_text = child.text
        elif name == "is":
            inline = child
        # <f> (formula) is ignored: the cached <v> is the stored value.
    if cell_type == "inlineStr":
        return _rich_text(inline) if inline is not None else None
    if value_text is None:
        return None
    if cell_type == "s":
        try:
            index = int(value_text)
        except ValueError:
            raise BigDataError(f"bad shared-string index: {value_text!r}") from None
        if not 0 <= index < len(shared):
            raise BigDataError(f"shared-string index out of range: {index}")
        return shared[index]
    if cell_type == "b":
        return "TRUE" if value_text in ("1", "true") else "FALSE"
    # "n", "str" (formula string), "e" (error text) and anything else:
    # the stored text, unchanged.
    return value_text


def _xlsx_raw_rows(zf, member, shared, limits, state) -> Iterator[list[str | None]]:
    """Yield non-blank sheet rows as value lists, streaming the sheet XML.

    Blank row elements are skipped and gaps in row numbering are not
    synthesised: rows arrive in sheet order, blanks omitted.
    ``state['dimension_width']`` is filled from the ``<dimension>`` tag
    when present, before the first row is yielded.
    """
    try:
        raw = zf.open(member)
    except (KeyError, RuntimeError) as exc:
        raise BigDataError(f"cannot read worksheet part {member}: {exc}") from None
    with raw:
        try:
            for _event, elem in SafeET.iterparse(_GuardedReader(raw), events=("end",),
                                                 forbid_dtd=True, forbid_entities=True, forbid_external=True):
                name = _local(elem.tag)
                if name == "dimension":
                    ref = elem.get("ref", "")
                    end_ref = ref.rsplit(":", 1)[-1]
                    idx = _column_index(end_ref)
                    if idx is not None:
                        state["dimension_width"] = idx + 1
                    elem.clear()
                elif name == "row":
                    values: list[str | None] = []
                    next_index = 0
                    for cell in elem:
                        if _local(cell.tag) != "c":
                            continue
                        idx = _column_index(cell.get("r", ""))
                        if idx is None:
                            idx = next_index
                        if idx >= limits.max_columns:
                            raise CapExceededError("max_columns", limits.max_columns, idx + 1)
                        while len(values) <= idx:
                            values.append(None)
                        values[idx] = _cell_value(cell, shared)
                        next_index = idx + 1
                    elem.clear()
                    if values and any(v is not None and v != "" for v in values):
                        yield values
        except DefusedXmlException:
            raise BigDataError("XML with DOCTYPE/ENTITY declarations is not accepted") from None
        except ET.ParseError as exc:
            raise BigDataError(f"malformed worksheet XML: {exc}") from None


@contextmanager
def _xlsx_source(path, limits, *, sheet=None, has_header=True):
    """Yield ``(header, row_iterator)`` for one sheet, streaming."""
    zf = _open_zip(path, limits)
    try:
        sheets = _sheet_map(zf)
        if sheet is None:
            _name, member = sheets[0]
        elif isinstance(sheet, int) and not isinstance(sheet, bool):
            if not -len(sheets) <= sheet < len(sheets):
                raise BigDataError(
                    f"sheet index {sheet} out of range; workbook has {len(sheets)} sheet(s)")
            _name, member = sheets[sheet]
        else:
            match = [m for n, m in sheets if n == sheet]
            if not match:
                available = ", ".join(repr(n) for n, _m in sheets)
                raise BigDataError(f"no sheet named {sheet!r}; available: {available}")
            member = match[0]
        shared = _load_shared_strings(zf, limits)
        state: dict[str, int] = {}
        raw_iter = _xlsx_raw_rows(zf, member, shared, limits, state)
        first = next(raw_iter, None)
        if first is None:
            yield [], iter(())
            return
        width = max(len(first), state.get("dimension_width", 0))
        if has_header:
            padded = list(first) + [None] * (width - len(first))
            header = _normalise_header(padded, limits)
            pending: list[list[str | None]] = []
        else:
            header = _normalise_header([None] * width, limits)
            pending = [first]

        def rows() -> Iterator[dict[str, str | None]]:
            count = 0
            for raw in pending:
                count += 1
                if count > limits.max_rows:
                    raise CapExceededError("max_rows", limits.max_rows, count)
                yield _row_dict(header, raw, limits, count)
            for raw in raw_iter:
                count += 1
                if count > limits.max_rows:
                    raise CapExceededError("max_rows", limits.max_rows, count)
                yield _row_dict(header, raw, limits, count)

        yield header, rows()
    finally:
        zf.close()


def xlsx_header(path, *, sheet=None, limits: Limits | None = None,
                has_header=True) -> list[str]:
    with _xlsx_source(path, _limits(limits), sheet=sheet,
                      has_header=has_header) as (header, _rows):
        return header


def iter_xlsx_rows(path, *, sheet=None, limits: Limits | None = None,
                   has_header=True) -> Iterator[dict[str, str | None]]:
    """Stream one sheet's rows as dicts (read-only; values as stored text)."""
    with _xlsx_source(path, _limits(limits), sheet=sheet,
                      has_header=has_header) as (_header, rows):
        yield from rows


def iter_xlsx_chunks(path, chunk_size: int = 1000, **kwargs) -> Iterator[list[dict]]:
    """Stream sheet rows in lists of at most ``chunk_size`` dicts."""
    yield from _chunked(iter_xlsx_rows(path, **kwargs), _check_chunk_size(chunk_size))


# --------------------------------------------------------------------------
# Single-pass summaries over any row stream
# --------------------------------------------------------------------------

def _is_null(value: Any, null_values: frozenset[str]) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    if value in null_values:
        return True
    if not value or value.isspace():
        return "" in null_values
    # Only spellings that differ by case/whitespace need normalising;
    # with the default {""} set this branch is never taken.
    if len(null_values) > 1 or "" not in null_values:
        return value.strip().lower() in null_values
    return False


def _null_set(null_values: Iterable[str] | None) -> frozenset[str]:
    if null_values is None:
        return frozenset({""})
    return frozenset(v.strip().lower() for v in null_values)


def _as_number(value: str) -> float | None:
    text = value.strip() if value[:1].isspace() or value[-1:].isspace() else value
    # Fast reject for the common non-numeric column: no float() exception.
    if not text or text[0] not in "+-.0123456789" or "_" in text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None  # 'nan' / 'inf' spellings are text, not measurements
    return number


class _ColumnAccumulator:
    __slots__ = ("count", "null_count", "counter", "numeric_count",
                 "non_numeric_count", "total", "mean", "num_min", "num_max",
                 "lex_min", "lex_max")

    def __init__(self) -> None:
        self.count = 0
        self.null_count = 0
        self.counter: dict[str, int] = {}
        self.numeric_count = 0
        self.non_numeric_count = 0
        self.total = 0.0
        self.mean = 0.0
        self.num_min: float | None = None
        self.num_max: float | None = None
        self.lex_min: str | None = None
        self.lex_max: str | None = None

    def add(self, value: Any, null_values: frozenset[str], limits: Limits,
            estimated: list[int]) -> None:
        if _is_null(value, null_values):
            self.null_count += 1
            return
        text = value if isinstance(value, str) else str(value)
        self.count += 1
        existing = self.counter.get(text)
        if existing is None:
            if len(self.counter) >= limits.max_distinct:
                raise CapExceededError("max_distinct", limits.max_distinct,
                                       len(self.counter) + 1)
            estimated[0] += len(text) + _ENTRY_OVERHEAD
            if estimated[0] > limits.max_memory_bytes:
                raise CapExceededError("max_memory_bytes", limits.max_memory_bytes,
                                       estimated[0])
            self.counter[text] = 1
        else:
            self.counter[text] = existing + 1
        if self.lex_min is None or text < self.lex_min:
            self.lex_min = text
        if self.lex_max is None or text > self.lex_max:
            self.lex_max = text
        number = _as_number(text)
        if number is None:
            self.non_numeric_count += 1
        else:
            self.numeric_count += 1
            self.total += number
            self.mean += (number - self.mean) / self.numeric_count
            if self.num_min is None or number < self.num_min:
                self.num_min = number
            if self.num_max is None or number > self.num_max:
                self.num_max = number

    def finish(self, top_k: int) -> dict[str, Any]:
        all_numeric = self.numeric_count > 0 and self.non_numeric_count == 0
        top = sorted(self.counter.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]
        return {
            "count": self.count,
            "null_count": self.null_count,
            "distinct": len(self.counter),
            "numeric_count": self.numeric_count,
            "non_numeric_count": self.non_numeric_count,
            # min/max are numeric when every non-null value is numeric,
            # otherwise lexical; numeric_* always describe the numeric subset.
            "min": self.num_min if all_numeric else self.lex_min,
            "max": self.num_max if all_numeric else self.lex_max,
            "numeric_min": self.num_min,
            "numeric_max": self.num_max,
            "sum": self.total if self.numeric_count else None,
            "mean": self.mean if self.numeric_count else None,
            "top": [{"value": value, "count": n} for value, n in top],
        }


def column_stats(rows: Iterable[Mapping[str, Any]], columns: Sequence[str] | None = None,
                 *, top_k: int = 5, null_values: Iterable[str] | None = None,
                 limits: Limits | None = None) -> dict[str, Any]:
    """One streaming pass of per-column statistics.

    Returns ``{"rows": n, "columns": {name: {...}}}`` where each column
    reports count (non-null), null_count, distinct, numeric/non-numeric
    counts, min/max, sum, mean and the ``top_k`` most frequent values
    (ties broken by value, so output is deterministic). Empty strings
    (and ``None``) are null by default; pass ``null_values`` to treat
    extra spellings such as ``"NULL"`` or ``"N/A"`` as null too.
    Distinct-value tracking is capped (``max_distinct`` per column and
    ``max_memory_bytes`` overall) with an explicit error, never a
    silent approximation.
    """
    lim = _limits(limits)
    if top_k < 0:
        raise BigDataError(f"top_k must be >= 0, got {top_k}")
    nulls = _null_set(null_values)
    accumulators: dict[str, _ColumnAccumulator] = {}
    if columns is not None:
        for name in columns:
            accumulators[name] = _ColumnAccumulator()
    estimated = [0]
    total_rows = 0
    for row in rows:
        total_rows += 1
        if total_rows > lim.max_rows:
            raise CapExceededError("max_rows", lim.max_rows, total_rows)
        if columns is None:
            for name in row:
                if name not in accumulators:
                    if len(accumulators) >= lim.max_columns:
                        raise CapExceededError("max_columns", lim.max_columns,
                                               len(accumulators) + 1)
                    # Rows before this column first appeared count as null.
                    acc = _ColumnAccumulator()
                    acc.null_count = total_rows - 1
                    accumulators[name] = acc
        for name, acc in accumulators.items():
            acc.add(row.get(name), nulls, lim, estimated)
    return {
        "rows": total_rows,
        "columns": {name: acc.finish(top_k) for name, acc in accumulators.items()},
    }


def stats_csv(path, **kwargs) -> dict[str, Any]:
    """Column stats for a CSV file, streamed. Extra kwargs go to
    :func:`column_stats` (``columns``, ``top_k``, ``null_values``) or to
    the CSV reader (``encoding``, ``delimiter``, ``has_header``, ``limits``)."""
    reader_kwargs = {k: kwargs.pop(k) for k in
                     ("encoding", "delimiter", "has_header", "limits") if k in kwargs}
    if "limits" in reader_kwargs:
        kwargs.setdefault("limits", reader_kwargs["limits"])
    return column_stats(iter_csv_rows(path, **reader_kwargs), **kwargs)


def stats_xlsx(path, **kwargs) -> dict[str, Any]:
    """Column stats for one XLSX sheet, streamed (``sheet=`` selects it)."""
    reader_kwargs = {k: kwargs.pop(k) for k in
                     ("sheet", "has_header", "limits") if k in kwargs}
    if "limits" in reader_kwargs:
        kwargs.setdefault("limits", reader_kwargs["limits"])
    return column_stats(iter_xlsx_rows(path, **reader_kwargs), **kwargs)


def _row_digest(row: Mapping[str, Any], names: Sequence[str],
                prefixes: dict[str, tuple[bytes, bytes]]) -> bytes:
    hasher = hashlib.blake2b(digest_size=16)
    for name in names:
        value = row.get(name)
        # Length-prefixed fields: ("ab", "c") and ("a", "bc") differ, and
        # None is kept distinct from "" via the marker byte in the prefix.
        prefix = prefixes.get(name)
        if prefix is None:
            encoded_name = name.encode("utf-8", "surrogatepass")
            prefix = (encoded_name + b"\x00", encoded_name + b"\x01")
            prefixes[name] = prefix
        hasher.update(prefix[0] if value is None else prefix[1])
        encoded = ("" if value is None else str(value)).encode("utf-8", "surrogatepass")
        hasher.update(len(encoded).to_bytes(8, "little"))
        hasher.update(encoded)
    return hasher.digest()


def dedupe_rows(rows: Iterable[Mapping[str, Any]],
                key_columns: Sequence[str] | None = None,
                *, limits: Limits | None = None) -> Iterator[Mapping[str, Any]]:
    """Yield the first occurrence of each row (or of each key tuple).

    Only a 16-byte hash per kept row is retained, so memory grows with
    the number of distinct rows, not their width. That hash set is
    capped by ``max_hash_entries`` / ``max_memory_bytes`` with an
    explicit error. A missing key column is an error, not a null key.
    """
    lim = _limits(limits)
    seen: set[bytes] = set()
    prefixes: dict[str, tuple[bytes, bytes]] = {}
    cached_names: list[str] | None = list(key_columns) if key_columns is not None else None
    cached_keys: frozenset | None = None
    estimated = 0
    count = 0
    for row in rows:
        count += 1
        if count > lim.max_rows:
            raise CapExceededError("max_rows", lim.max_rows, count)
        if key_columns is not None:
            missing = [c for c in key_columns if c not in row]
            if missing:
                raise BigDataError(f"key column(s) not in row: {', '.join(missing)}")
            names = cached_names
        elif cached_keys is not None and row.keys() == cached_keys:
            names = cached_names
        else:
            names = sorted(row)
            cached_names, cached_keys = names, frozenset(row)
        digest = _row_digest(row, names, prefixes)
        if digest in seen:
            continue
        if len(seen) >= lim.max_hash_entries:
            raise CapExceededError("max_hash_entries", lim.max_hash_entries, len(seen) + 1)
        estimated += 16 + _ENTRY_OVERHEAD
        if estimated > lim.max_memory_bytes:
            raise CapExceededError("max_memory_bytes", lim.max_memory_bytes, estimated)
        seen.add(digest)
        yield row


def _guard_distinct_paths(out_path, in_paths: Sequence) -> Path:
    out = Path(out_path)
    resolved_out = out.resolve()
    for in_path in in_paths:
        if Path(in_path).resolve() == resolved_out:
            raise BigDataError("output path must differ from the input path")
    if out.parent and str(out.parent) != "":
        out.parent.mkdir(parents=True, exist_ok=True)
    return out


def dedupe_csv(in_path, out_path, key_columns: Sequence[str] | None = None,
               *, limits: Limits | None = None, encoding=None, delimiter=None,
               has_header=True) -> dict[str, int]:
    """Stream a CSV to ``out_path`` keeping first occurrences only.

    Output is UTF-8, comma-delimited. Returns row counts.
    """
    lim = _limits(limits)
    out = _guard_distinct_paths(out_path, [in_path])
    rows_in = 0

    def counted(rows):
        nonlocal rows_in
        for row in rows:
            rows_in += 1
            yield row

    with _csv_source(in_path, lim, encoding=encoding, delimiter=delimiter,
                     has_header=has_header) as (header, rows):
        if key_columns is not None:
            missing = [c for c in key_columns if c not in header]
            if missing:
                raise BigDataError(f"key column(s) not in header: {', '.join(missing)}")
        rows_out = 0
        with out.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=header, extrasaction="raise")
            if header:
                writer.writeheader()
            for row in dedupe_rows(counted(rows), key_columns, limits=lim):
                writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
                rows_out += 1
    return {"rows_in": rows_in, "rows_out": rows_out,
            "duplicates_removed": rows_in - rows_out}


_AGGREGATES = ("count", "sum", "mean", "min", "max")


def groupby_summary(rows: Iterable[Mapping[str, Any]], group_by: Sequence[str],
                    aggregates: Mapping[str, Sequence[str]] | None = None,
                    *, null_values: Iterable[str] | None = None,
                    limits: Limits | None = None) -> list[dict[str, Any]]:
    """Streaming group-by: one pass, one accumulator per group.

    Each result row carries the group columns, ``count`` (rows in the
    group), and ``<column>_<agg>`` for every requested aggregate.
    ``count`` aggregates count non-null values; ``sum``/``mean``/``min``/
    ``max`` consider numeric values only and are ``None`` when a group
    has none. Results are sorted by group key (nulls first). The group
    table is capped by ``max_groups`` / ``max_memory_bytes``.
    """
    lim = _limits(limits)
    if not group_by:
        raise BigDataError("group_by must name at least one column")
    aggregates = dict(aggregates or {})
    for column, aggs in aggregates.items():
        unknown = [a for a in aggs if a not in _AGGREGATES]
        if unknown:
            raise BigDataError(
                f"unknown aggregate(s) for {column!r}: {', '.join(unknown)} "
                f"(choose from {', '.join(_AGGREGATES)})")
    nulls = _null_set(null_values)
    # key -> [row_count, {column: [non_null, numeric_n, total, mean, min, max]}]
    groups: dict[tuple, list] = {}
    estimated = 0
    total_rows = 0
    for row in rows:
        total_rows += 1
        if total_rows > lim.max_rows:
            raise CapExceededError("max_rows", lim.max_rows, total_rows)
        key = tuple(None if _is_null(row.get(c), nulls) else str(row.get(c))
                    for c in group_by)
        entry = groups.get(key)
        if entry is None:
            if len(groups) >= lim.max_groups:
                raise CapExceededError("max_groups", lim.max_groups, len(groups) + 1)
            estimated += sum(len(k or "") for k in key) + _ENTRY_OVERHEAD * (1 + len(aggregates))
            if estimated > lim.max_memory_bytes:
                raise CapExceededError("max_memory_bytes", lim.max_memory_bytes, estimated)
            entry = [0, {c: [0, 0, 0.0, 0.0, None, None] for c in aggregates}]
            groups[key] = entry
        entry[0] += 1
        for column, acc in entry[1].items():
            value = row.get(column)
            if _is_null(value, nulls):
                continue
            acc[0] += 1
            number = _as_number(value if isinstance(value, str) else str(value))
            if number is None:
                continue
            acc[1] += 1
            acc[2] += number
            acc[3] += (number - acc[3]) / acc[1]
            if acc[4] is None or number < acc[4]:
                acc[4] = number
            if acc[5] is None or number > acc[5]:
                acc[5] = number
    results: list[dict[str, Any]] = []
    for key in sorted(groups, key=lambda k: tuple((v is not None, v or "") for v in k)):
        row_count, accs = groups[key]
        out: dict[str, Any] = dict(zip(group_by, key))
        out["count"] = row_count
        for column, aggs in aggregates.items():
            non_null, numeric_n, total, mean, low, high = accs[column]
            values = {
                "count": non_null,
                "sum": total if numeric_n else None,
                "mean": mean if numeric_n else None,
                "min": low,
                "max": high,
            }
            for agg in aggs:
                out[f"{column}_{agg}"] = values[agg]
        results.append(out)
    return results


def groupby_csv(path, group_by: Sequence[str],
                aggregates: Mapping[str, Sequence[str]] | None = None, **kwargs) -> list[dict]:
    """Group-by summary of a CSV file, streamed."""
    reader_kwargs = {k: kwargs.pop(k) for k in
                     ("encoding", "delimiter", "has_header", "limits") if k in kwargs}
    if "limits" in reader_kwargs:
        kwargs.setdefault("limits", reader_kwargs["limits"])
    return groupby_summary(iter_csv_rows(path, **reader_kwargs), group_by, aggregates, **kwargs)


# --------------------------------------------------------------------------
# Hash join of two CSVs
# --------------------------------------------------------------------------

def _as_key_columns(on, left_on, right_on) -> tuple[list[str], list[str]]:
    if on is not None and (left_on is not None or right_on is not None):
        raise BigDataError("pass either on= or left_on=/right_on=, not both")
    if on is not None:
        left_on = right_on = on
    if left_on is None or right_on is None:
        raise BigDataError("join keys required: pass on= or left_on= and right_on=")
    left = [left_on] if isinstance(left_on, str) else list(left_on)
    right = [right_on] if isinstance(right_on, str) else list(right_on)
    if not left or len(left) != len(right):
        raise BigDataError("left_on and right_on must name the same number of columns")
    return left, right


def _join_key(row: Mapping[str, Any], columns: Sequence[str]) -> tuple | None:
    """Join key, or ``None`` when any part is null (null keys never match)."""
    parts = []
    for column in columns:
        value = row.get(column)
        if value is None or (isinstance(value, str) and value.strip() == ""):
            return None
        parts.append(str(value))
    return tuple(parts)


def _join_plan(left_path, right_path, left_keys, right_keys, how, lim,
               encoding, delimiter):
    """Decide the hash side and the output header. Returns a plan dict."""
    left_header = csv_header(left_path, limits=lim, encoding=encoding, delimiter=delimiter)
    right_header = csv_header(right_path, limits=lim, encoding=encoding, delimiter=delimiter)
    for side, header, keys in (("left", left_header, left_keys),
                               ("right", right_header, right_keys)):
        missing = [k for k in keys if k not in header]
        if missing:
            raise BigDataError(f"join key(s) not in {side} header: {', '.join(missing)}")
    # Inner joins hash whichever file is smaller (by bytes, a cheap
    # proxy for row count) and stream the other. A left join must
    # stream the left side, so the right side is always hashed.
    if how == "left":
        hash_side = "right"
    else:
        hash_side = "left" if Path(left_path).stat().st_size <= Path(right_path).stat().st_size \
            else "right"
    # Output columns: all left columns, then right columns except a
    # right key that duplicates the left key name. Collisions get a
    # _right suffix (repeated until unique).
    output_header = list(left_header)
    right_output: dict[str, str] = {}
    for name in right_header:
        if name in right_keys and name in left_keys:
            continue
        out_name = name
        while out_name in output_header:
            out_name += "_right"
        right_output[name] = out_name
        output_header.append(out_name)
    if len(output_header) > lim.max_columns:
        raise CapExceededError("max_columns", lim.max_columns, len(output_header))
    return {
        "left_header": left_header, "right_header": right_header,
        "hash_side": hash_side, "output_header": output_header,
        "right_output": right_output,
    }


def _join_rows(left_path, right_path, left_keys, right_keys, how, lim,
               encoding, delimiter, plan, summary) -> Iterator[dict]:
    hash_is_left = plan["hash_side"] == "left"
    hash_path, stream_path = (left_path, right_path) if hash_is_left else (right_path, left_path)
    hash_keys = left_keys if hash_is_left else right_keys
    stream_keys = right_keys if hash_is_left else left_keys

    index: dict[tuple, list[dict]] = {}
    estimated = 0
    hash_rows = 0
    for row in iter_csv_rows(hash_path, limits=lim, encoding=encoding, delimiter=delimiter):
        hash_rows += 1
        if hash_rows > lim.max_join_rows:
            raise CapExceededError("max_join_rows", lim.max_join_rows, hash_rows)
        key = _join_key(row, hash_keys)
        if key is None:
            continue
        estimated += sum(len(str(v)) for v in row.values() if v is not None) + _ENTRY_OVERHEAD
        if estimated > lim.max_memory_bytes:
            raise CapExceededError("max_memory_bytes", lim.max_memory_bytes, estimated)
        index.setdefault(key, []).append(row)
    summary["hash_side"] = plan["hash_side"]
    summary["hash_rows"] = hash_rows
    summary["left_rows" if hash_is_left else "right_rows"] = hash_rows

    right_output: dict[str, str] = plan["right_output"]
    stream_rows = 0
    output_rows = 0

    def merged(left_row, right_row) -> dict:
        out = {name: (left_row.get(name) if left_row else None)
               for name in plan["left_header"]}
        for name, out_name in right_output.items():
            out[out_name] = right_row.get(name) if right_row else None
        return out

    for row in iter_csv_rows(stream_path, limits=lim, encoding=encoding, delimiter=delimiter):
        stream_rows += 1
        key = _join_key(row, stream_keys)
        matches = index.get(key) if key is not None else None
        if matches:
            for match in matches:
                output_rows += 1
                if output_rows > lim.max_rows:
                    raise CapExceededError("max_rows", lim.max_rows, output_rows)
                yield merged(match, row) if hash_is_left else merged(row, match)
        elif how == "left":
            # Only reachable when streaming the left side.
            output_rows += 1
            if output_rows > lim.max_rows:
                raise CapExceededError("max_rows", lim.max_rows, output_rows)
            yield merged(row, None)
    summary["right_rows" if hash_is_left else "left_rows"] = stream_rows
    summary["output_rows"] = output_rows


def iter_join_csvs(left_path, right_path, *, on=None, left_on=None, right_on=None,
                   how: str = "inner", limits: Limits | None = None,
                   encoding=None, delimiter=None) -> Iterator[dict[str, str | None]]:
    """Stream a hash join of two CSVs.

    ``how`` is ``"inner"`` or ``"left"``. For inner joins the smaller
    file (by bytes) is hashed and the larger streamed; a left join
    hashes the right file. The hash side is capped by ``max_join_rows``
    and ``max_memory_bytes`` — crossing either is an explicit error,
    so an oversized join fails loudly instead of swapping. Duplicate
    keys expand many-to-many (output capped by ``max_rows``). Null or
    empty keys never match. Output columns are the left columns then
    the right columns (a shared key appears once; other name collisions
    get a ``_right`` suffix).
    """
    lim = _limits(limits)
    if how not in ("inner", "left"):
        raise BigDataError(f"how must be 'inner' or 'left', got {how!r}")
    left_keys, right_keys = _as_key_columns(on, left_on, right_on)
    plan = _join_plan(left_path, right_path, left_keys, right_keys, how, lim,
                      encoding, delimiter)
    yield from _join_rows(left_path, right_path, left_keys, right_keys, how, lim,
                          encoding, delimiter, plan, {})


def join_csvs(left_path, right_path, out_path=None, **kwargs) -> dict[str, Any]:
    """Join two CSVs (see :func:`iter_join_csvs`), optionally writing the
    result to ``out_path`` as UTF-8 CSV. Without ``out_path`` the joined
    rows are returned under ``"rows"`` (still capped by ``max_rows``).
    The summary reports both input row counts, the output count, and
    which side was hashed."""
    lim = _limits(kwargs.get("limits"))
    how = kwargs.get("how", "inner")
    if how not in ("inner", "left"):
        raise BigDataError(f"how must be 'inner' or 'left', got {how!r}")
    left_keys, right_keys = _as_key_columns(
        kwargs.get("on"), kwargs.get("left_on"), kwargs.get("right_on"))
    plan = _join_plan(left_path, right_path, left_keys, right_keys, how, lim,
                      kwargs.get("encoding"), kwargs.get("delimiter"))
    summary: dict[str, Any] = {}
    rows = _join_rows(left_path, right_path, left_keys, right_keys, how, lim,
                      kwargs.get("encoding"), kwargs.get("delimiter"), plan, summary)
    if out_path is None:
        summary["rows"] = list(rows)
        return summary
    out = _guard_distinct_paths(out_path, [left_path, right_path])
    with out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=plan["output_header"], extrasaction="raise")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
    return summary


# --------------------------------------------------------------------------
# Virtual-grid windows
# --------------------------------------------------------------------------

def _check_window(offset: int, limit: int, lim: Limits) -> None:
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise BigDataError(f"offset must be a non-negative int, got {offset!r}")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise BigDataError(f"limit must be a positive int, got {limit!r}")
    if limit > lim.max_window:
        raise CapExceededError("max_window", lim.max_window, limit)


def _window(header: list[str], rows: Iterator[dict], offset: int, limit: int,
            count_total: bool) -> dict[str, Any]:
    iterator = iter(rows)
    skipped = 0
    while skipped < offset:
        if next(iterator, None) is None:
            break
        skipped += 1
    page: list[dict] = []
    while len(page) < limit:
        row = next(iterator, None)
        if row is None:
            break
        page.append(row)
    extra = next(iterator, None)
    has_more = extra is not None
    total_rows: int | None = None
    if count_total:
        total_rows = skipped + len(page) + (1 if has_more else 0)
        for _row in iterator:
            total_rows += 1
    elif not has_more:
        total_rows = skipped + len(page)
    return {
        "header": header,
        "rows": page,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "has_more": has_more,
        # Exact when the end was reached or count_total=True; otherwise
        # None, because the rest of the file was deliberately not read.
        "total_rows": total_rows,
    }


def window_rows(rows: Iterable[Mapping[str, Any]], offset: int = 0, limit: int = 100,
                *, count_total: bool = False,
                limits: Limits | None = None) -> dict[str, Any]:
    """One page of a row stream for a virtual grid, without reading past
    the page (unless ``count_total`` asks for a full count)."""
    lim = _limits(limits)
    _check_window(offset, limit, lim)
    return _window([], iter(rows), offset, limit, count_total)


def csv_window(path, offset: int = 0, limit: int = 100, *, count_total: bool = False,
               limits: Limits | None = None, encoding=None, delimiter=None,
               has_header=True) -> dict[str, Any]:
    """One page of a CSV file: header, rows, ``has_more``, and
    ``total_rows`` when known (see :func:`window_rows`). Skipping is a
    stream scan — cost is linear in ``offset``, memory is one page."""
    lim = _limits(limits)
    _check_window(offset, limit, lim)
    with _csv_source(path, lim, encoding=encoding, delimiter=delimiter,
                     has_header=has_header) as (header, rows):
        return _window(header, rows, offset, limit, count_total)


def xlsx_window(path, offset: int = 0, limit: int = 100, *, sheet=None,
                count_total: bool = False, limits: Limits | None = None,
                has_header=True) -> dict[str, Any]:
    """One page of an XLSX sheet (see :func:`csv_window`)."""
    lim = _limits(limits)
    _check_window(offset, limit, lim)
    with _xlsx_source(path, lim, sheet=sheet, has_header=has_header) as (header, rows):
        return _window(header, rows, offset, limit, count_total)

