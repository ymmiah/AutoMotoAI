"""Tests for F-05: configurable spreadsheet limits, streaming XLSX writer, and clear truncation notes."""

from __future__ import annotations

import time
import tracemalloc
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from mewlith import office_build, sandbox, server, spreadsheet_limits, spreadsheet_workspace

AUTH = {"X-Mewlith-Token": server.SESSION_TOKEN}
API = "/api/spreadsheets"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("MEWLITH_RATE_LIMIT", "10000")
    return TestClient(server.app)


def test_excel_column_and_cell_address_helpers():
    assert spreadsheet_limits.col_to_letter(0) == "A"
    assert spreadsheet_limits.col_to_letter(25) == "Z"
    assert spreadsheet_limits.col_to_letter(26) == "AA"
    assert spreadsheet_limits.col_to_letter(49) == "AX"
    assert spreadsheet_limits.col_to_letter(255) == "IV"
    assert spreadsheet_limits.letter_to_col("A") == 0
    assert spreadsheet_limits.letter_to_col("AX") == 49
    assert spreadsheet_limits.letter_to_col("IV") == 255
    assert spreadsheet_limits.parse_cell_address("AX250") == (249, 49)
    with pytest.raises(ValueError, match="column limit"):
        spreadsheet_limits.parse_cell_address("BA1", max_cols=50)
    with pytest.raises(ValueError, match="row limit"):
        spreadsheet_limits.parse_cell_address("A501", max_rows=500)


def test_limits_configurable_via_env_and_clamped_to_safety_ceilings(client, monkeypatch):
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_SHEETS", "25")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_ROWS", "5000")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_COLS", "64")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_CELLS", "500000")

    res = client.get(API + "/limits", headers=AUTH)
    assert res.status_code == 200, res.text
    lim = res.json()["limits"]
    assert lim["max_sheets"] == 25
    assert lim["max_rows"] == 5000
    assert lim["max_cols"] == 64
    assert lim["max_cells"] == 500000

    # Absurdly huge env values are clamped to hard Excel/safety ceilings.
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_SHEETS", "99999")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_ROWS", "99999999")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_COLS", "99999")
    clamped = spreadsheet_limits.get_limits()
    assert clamped.max_sheets == spreadsheet_limits.CEILING_SHEETS
    assert clamped.max_rows == spreadsheet_limits.CEILING_ROWS
    assert clamped.max_cols == spreadsheet_limits.CEILING_COLS


def test_large_workbook_20_sheets_10k_rows_50_cols_streams_within_budget(tmp_path):
    """20 sheets, 10,000 rows, and 50 columns generate cleanly via write_only streaming."""
    ncols = 50
    header = [f"Col{c + 1}" for c in range(ncols)]
    sample_row = [f"r{c}" if c % 2 == 0 else c for c in range(ncols)]
    big_rows = [header] + [sample_row for _ in range(9_999)]
    small_rows = [header] + [sample_row for _ in range(9)]
    sheets = [{"name": "Data10k", "rows": big_rows}] + [
        {"name": f"Sheet{i}", "rows": small_rows} for i in range(2, 21)
    ]
    workbook = {"name": "LargeBench", "sheets": sheets, "calculation_mode": "literal"}

    out = tmp_path / "large_workspace.xlsx"
    tracemalloc.start()
    t0 = time.perf_counter()
    spreadsheet_workspace._write_xlsx(out, workbook)
    elapsed = time.perf_counter() - t0
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert out.is_file() and out.stat().st_size > 100_000
    # Streaming keeps peak traced allocation tiny (< 50 MB) and fast (< 45s even on slow CI).
    assert peak < 50 * 1024 * 1024, f"peak memory too high: {peak / 1024 / 1024:.1f} MB"
    assert elapsed < 45.0, f"generation too slow: {elapsed:.2f}s"

    wb = load_workbook(out, read_only=True, data_only=False)
    try:
        assert len(wb.sheetnames) == 20
        ws = wb["Data10k"]
        row_count = 0
        first_row = last_row = None
        for r in ws.iter_rows(values_only=True):
            row_count += 1
            if row_count == 1:
                first_row = r
            last_row = r
        assert row_count == 10_000
        assert first_row is not None and len(first_row) == 50
        assert first_row[0] == "Col1" and first_row[49] == "Col50"
        assert last_row is not None and last_row[0] == "r0" and last_row[49] == 49
    finally:
        wb.close()

    # Also verify office_build.create_xlsx uses streaming for large AI-generated workbooks.
    out_ai = tmp_path / "large_ai.xlsx"
    msg = office_build.create_xlsx({"sheets": sheets}, out_ai)
    assert "streamed" in msg
    assert out_ai.is_file()


def test_limits_enforced_with_clear_error_messages(client, monkeypatch, tmp_path):
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_SHEETS", "3")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_ROWS", "4")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_COLS", "5")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_CELLS", "12")

    # Too many sheets
    r_sheets = client.post(API + "/save", headers=AUTH, json={
        "name": "TooManySheets",
        "sheets": [{"name": f"S{i}", "rows": [[1]]} for i in range(4)],
    })
    assert r_sheets.status_code == 422
    assert "4 worksheets" in r_sheets.text and "limit of 3" in r_sheets.text

    # Too many rows
    r_rows = client.post(API + "/save", headers=AUTH, json={
        "name": "TooManyRows",
        "sheets": [{"name": "S1", "rows": [[i] for i in range(5)]}],
    })
    assert r_rows.status_code == 422
    assert "5 rows" in r_rows.text and "limit of 4" in r_rows.text

    # Too many columns
    r_cols = client.post(API + "/save", headers=AUTH, json={
        "name": "TooManyCols",
        "sheets": [{"name": "S1", "rows": [[1, 2, 3, 4, 5, 6]]}],
    })
    assert r_cols.status_code == 422
    assert "6 columns" in r_cols.text and "limit of 5" in r_cols.text

    # Too many total cells across sheets (safety ceiling against runaway AI output)
    r_cells = client.post(API + "/save", headers=AUTH, json={
        "name": "TooManyCells",
        "sheets": [
            {"name": "S1", "rows": [[1, 2, 3, 4], [1, 2, 3, 4]]},
            {"name": "S2", "rows": [[1, 2, 3, 4], [1, 2, 3, 4]]},
        ],
    })
    assert r_cells.status_code == 422
    assert "12 total cells" in r_cells.text

    # Same clear enforcement on office_build.create_xlsx
    with pytest.raises(office_build.OfficeError, match="limit of 3"):
        office_build.create_xlsx(
            {"sheets": [{"name": f"S{i}", "rows": [[1]]} for i in range(4)]},
            tmp_path / "fail.xlsx",
        )


def test_import_reports_explicit_truncation_notes_without_silent_drops(client, monkeypatch):
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_SHEETS", "2")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_ROWS", "3")
    monkeypatch.setenv("MEWLITH_SPREADSHEET_MAX_COLS", "4")

    uploads = sandbox.default_root() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    xlsx_path = uploads / "wide.xlsx"
    wb = Workbook()
    wb.remove(wb.active)
    for s in range(3):
        ws = wb.create_sheet(f"Tab{s + 1}")
        for r in range(5):
            ws.append([f"v{r}_{c}" for c in range(6)])
    wb.save(xlsx_path)

    res = client.post(API + "/import", headers=AUTH, json={"path": "uploads/wide.xlsx"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["truncated"] is True
    assert len(body["workbook"]["sheets"]) == 2
    assert len(body["workbook"]["sheets"][0]["rows"]) == 3
    assert len(body["workbook"]["sheets"][0]["rows"][0]) == 4
    joined = " ".join(body["warnings"])
    assert "first 2 of 3 worksheets" in joined
    assert "3 of 5 rows" in joined
    assert "4 of 6 columns" in joined


def test_formulas_formatting_and_ai_work_beyond_legacy_5x100x16_cap(client):
    # 7 sheets, 120 rows, 30 columns (col AD = index 29)
    rows = [[f"H{c}" for c in range(30)]] + [
        [c + 1 if c == 29 else "" for c in range(30)] for _ in range(118)
    ]
    rows.append([""] * 29 + ["=SUM(AD2:AD119)"])
    sheets = [{"name": f"Tab{i}", "rows": [["K", "V"], ["a", i]]} for i in range(6)]
    sheets.append({
        "name": "Wide",
        "rows": rows,
        "cell_styles": {"AD120": {"bold": True, "italic": False, "align": "right",
                                  "fill": "#FFFFFF", "color": "#1E293B", "number_format": "integer"}},
        "column_widths": {"AD": 22},
    })
    book = {"name": "BeyondV1", "calculation_mode": "formulas", "sheets": sheets}

    calc = client.post(API + "/calculate", headers=AUTH, json=book)
    assert calc.status_code == 200, calc.text
    results = calc.json()["results"]
    assert len(results) == 1
    assert results[0]["sheet"] == "Wide"
    assert results[0]["cell"] == "AD120"
    assert results[0]["value"] == str(30 * 118)

    # Deterministic AI audit works on 7th sheet (index 6) beyond old le=4 cap.
    audit = client.post(API + "/ai/audit", headers=AUTH, json={"workbook": book, "sheet": 6})
    assert audit.status_code == 200, audit.text
    assert audit.json()["row_count"] == 120
    assert audit.json()["column_count"] == 30
