"""Everyday spreadsheet parity + generic naming (no third-party product names in UI)."""
import pathlib, re
from mewlith.spreadsheet_formulas import calculate
from mewlith.spreadsheet_formatting import pivot_summary

ROOT = pathlib.Path(__file__).resolve().parents[1]

def _calc(rows):
    return calculate({"calculation_mode": "formulas",
                      "sheets": [{"name": "S", "rows": rows}]})

def test_everyday_functions():
    r = _calc([["Name", "Sales", "City"], ["Ada", 10, "London"], ["Ben", 20, "London"],
               ["Cid", 5, "York"],
               ['=SUMIF(C2:C4,"London",B2:B4)', '=COUNTIF(C2:C4,"London")', '=VLOOKUP("Ben",A2:B4,2)'],
               ["=ROUND(2.567,2)", '=IFERROR(1/0,"none")', '=CONCAT(UPPER(A2),"!")'],
               ['=INDEX(B2:B4,MATCH("Cid",A2:A4,0))', '=AVERAGEIF(B2:B4,">8")', '=YEAR("2026-12-30")'],
               ["=AND(TRUE,1<2)", "=MOD(10,3)", '=LEFT("hello",2)']])
    vals = {x["cell"]: x["value"] for x in r["results"]}
    assert r["errors"] == []
    assert vals == {"A5": "30", "B5": "2", "C5": 20, "A6": "2.57", "B6": "none",
                    "C6": "ADA!", "A7": 5, "B7": "15", "C7": "2026",
                    "A8": True, "B8": "1", "C8": "he"}

def test_pivot_summary():
    out = pivot_summary([["City", "Sales"], ["London", 10], ["London", 20], ["York", 5]], 0, 1, "sum")
    assert out["rows"] == [["London", 30.0], ["York", 5.0]]

def test_no_product_names_in_files_ui():
    banned = re.compile(r"\b(Excel|PowerPoint|Microsoft Word|Microsoft Office)\b")
    for rel in ("mewlith/web/static/document-simple.js",
                "mewlith/web/static/spreadsheet-studio.js",
                "mewlith/document_edit.py"):
        assert not banned.search((ROOT / rel).read_text(encoding="utf-8")), rel
