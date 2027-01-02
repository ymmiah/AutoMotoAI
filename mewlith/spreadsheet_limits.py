"""Configurable workbook dimension limits and Excel A1 address helpers for Mewlith Spreadsheets.

Replaces the legacy V1 5x100x16 hard cap with sensible, env-configurable defaults
well within Excel's real limits (1,048,576 rows x 16,384 columns) while keeping
hard safety ceilings against runaway AI output or accidental OOM.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from typing import Any

# Excel's real format limits / hard safety ceilings
CEILING_SHEETS = 255
CEILING_ROWS = 1_048_576
CEILING_COLS = 16_384
CEILING_CELLS = 20_000_000
CEILING_SAVED_BYTES = 100 * 1024 * 1024
CEILING_IMPORT_BYTES = 200 * 1024 * 1024

# Sensible defaults: large enough for real multi-sheet workbooks, bounded for safety
DEFAULT_MAX_SHEETS = 50
DEFAULT_MAX_ROWS = 100_000
DEFAULT_MAX_COLS = 256
DEFAULT_MAX_CELLS = 10_000_000
DEFAULT_MAX_SAVED_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_IMPORT_BYTES = 50 * 1024 * 1024

# Switch XLSX writers to openpyxl write_only=True streaming above this cell count
STREAM_CELL_THRESHOLD = 5_000

_COL_RE = re.compile(r"^[A-Za-z]{1,3}$", re.ASCII)
_CELL_RE = re.compile(r"^([A-Za-z]{1,3})([1-9][0-9]{0,6})$", re.ASCII)


def _env_int(name: str, default: int, *, minimum: int = 1, ceiling: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
    except ValueError:
        return default
    if val < minimum:
        return minimum
    return min(val, ceiling)


@dataclass(frozen=True)
class SpreadsheetLimits:
    max_sheets: int = DEFAULT_MAX_SHEETS
    max_rows: int = DEFAULT_MAX_ROWS
    max_cols: int = DEFAULT_MAX_COLS
    max_cells: int = DEFAULT_MAX_CELLS
    max_saved_bytes: int = DEFAULT_MAX_SAVED_BYTES
    max_import_bytes: int = DEFAULT_MAX_IMPORT_BYTES
    stream_cell_threshold: int = STREAM_CELL_THRESHOLD

    def as_dict(self) -> dict[str, int]:
        return {
            "max_sheets": self.max_sheets,
            "max_rows": self.max_rows,
            "max_cols": self.max_cols,
            "max_cells": self.max_cells,
            "max_saved_bytes": self.max_saved_bytes,
            "max_import_bytes": self.max_import_bytes,
            "stream_cell_threshold": self.stream_cell_threshold,
        }


def get_limits() -> SpreadsheetLimits:
    """Return active spreadsheet limits, honouring MEWLITH_SPREADSHEET_MAX_* env vars."""
    return SpreadsheetLimits(
        max_sheets=_env_int("MEWLITH_SPREADSHEET_MAX_SHEETS", DEFAULT_MAX_SHEETS, ceiling=CEILING_SHEETS),
        max_rows=_env_int("MEWLITH_SPREADSHEET_MAX_ROWS", DEFAULT_MAX_ROWS, ceiling=CEILING_ROWS),
        max_cols=_env_int("MEWLITH_SPREADSHEET_MAX_COLS", DEFAULT_MAX_COLS, ceiling=CEILING_COLS),
        max_cells=_env_int("MEWLITH_SPREADSHEET_MAX_CELLS", DEFAULT_MAX_CELLS, ceiling=CEILING_CELLS),
        max_saved_bytes=_env_int("MEWLITH_SPREADSHEET_MAX_SAVED_BYTES", DEFAULT_MAX_SAVED_BYTES, ceiling=CEILING_SAVED_BYTES),
        max_import_bytes=_env_int("MEWLITH_SPREADSHEET_MAX_IMPORT_BYTES", DEFAULT_MAX_IMPORT_BYTES, ceiling=CEILING_IMPORT_BYTES),
        stream_cell_threshold=_env_int("MEWLITH_SPREADSHEET_STREAM_THRESHOLD", STREAM_CELL_THRESHOLD, minimum=1, ceiling=CEILING_CELLS),
    )


def col_to_letter(col_index: int) -> str:
    """Convert a 0-based column index (0='A', 25='Z', 26='AA', 255='IV') to Excel letters."""
    if col_index < 0:
        raise ValueError(f"Invalid column index: {col_index}")
    n = col_index + 1
    chars: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def letter_to_col(label: str) -> int:
    """Convert Excel column letters ('A'..'XFD') to a 0-based column index."""
    if not isinstance(label, str) or not _COL_RE.fullmatch(label):
        raise ValueError(f"Invalid column label: {label!r}")
    col = 0
    for ch in label.upper():
        col = col * 26 + (ord(ch) - 64)
    if col < 1 or col > CEILING_COLS:
        raise ValueError(f"Column {label!r} is outside Excel's column range (A-{col_to_letter(CEILING_COLS - 1)}).")
    return col - 1


def parse_column_label(label: str, *, max_cols: int | None = None) -> int:
    """Validate a column label against active limits and return its 0-based index."""
    limit = get_limits().max_cols if max_cols is None else max_cols
    idx = letter_to_col(label)
    if idx >= limit:
        raise ValueError(f"Column {label.upper()} exceeds the configured limit of {limit} columns (A-{col_to_letter(limit - 1)}).")
    return idx


def parse_cell_address(address: str, *, max_rows: int | None = None, max_cols: int | None = None) -> tuple[int, int]:
    """Validate an A1 cell address and return (0-based row, 0-based col)."""
    if not isinstance(address, str):
        raise ValueError("Cell address must be a string.")
    m = _CELL_RE.fullmatch(address)
    if not m:
        raise ValueError(f"Invalid cell address: {address!r}")
    limits = get_limits()
    rmax = limits.max_rows if max_rows is None else max_rows
    cmax = limits.max_cols if max_cols is None else max_cols
    col = letter_to_col(m.group(1))
    row = int(m.group(2))
    if col >= cmax:
        raise ValueError(f"Cell {address} exceeds the column limit of {cmax} (A-{col_to_letter(cmax - 1)}).")
    if row < 1 or row > rmax:
        raise ValueError(f"Cell {address} exceeds the row limit of {rmax:,} (1-{rmax:,}).")
    return row - 1, col


def cell_label(row_index: int, col_index: int) -> str:
    """Convert 0-based (row, col) to an A1 cell address."""
    return f"{col_to_letter(col_index)}{row_index + 1}"


def count_workbook_cells(sheets: list[dict[str, Any]]) -> int:
    """Count total cells across all rows in all sheets."""
    return sum(sum(len(row) for row in (s.get("rows") or ())) for s in sheets)
