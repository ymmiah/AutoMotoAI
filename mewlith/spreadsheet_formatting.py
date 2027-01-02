"""Spreadsheet v3: bounded, declarative cell formatting and spreadsheet validation.

Formatting is metadata only: no macros, formulas as validation rules, external
links or executable style expressions. Legacy workbook rows remain unchanged.
"""
from __future__ import annotations

import math
import re
from typing import Any, Literal

from fastapi import HTTPException
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mewlith import spreadsheet_limits

COLUMN = re.compile(r"^[A-Z]{1,3}$")
CELL = re.compile(r"^([A-Z]{1,3})([1-9][0-9]{0,6})$")
COLOUR = r"^#[0-9A-Fa-f]{6}$"
FORMAT_MAP = {
    "general": "General",
    "number": "#,##0.00",
    "integer": "#,##0",
    "gbp": '"£"#,##0.00',
    "usd": '"$"#,##0.00',
    "eur": '"€"#,##0.00',
    "percent": "0.00%",
}
MAX_STYLES = 500


class CellFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bold: bool = False
    italic: bool = False
    align: Literal["left", "center", "right"] = "left"
    fill: str = Field("#FFFFFF", pattern=COLOUR)
    color: str = Field("#1E293B", pattern=COLOUR)
    number_format: Literal["general", "number", "integer", "gbp", "usd", "eur", "percent"] = "general"


class ColumnValidation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    column: str = Field(..., pattern=r"^[A-Z]{1,3}$")
    kind: Literal["list", "whole", "decimal"]
    options: list[str] = Field(default_factory=list, max_length=10)
    min_value: float | None = Field(None, ge=-1e9, le=1e9, allow_inf_nan=False)
    max_value: float | None = Field(None, ge=-1e9, le=1e9, allow_inf_nan=False)

    @model_validator(mode="after")
    def valid_definition(self):
        if self.kind == "list":
            if not self.options or self.min_value is not None or self.max_value is not None:
                raise ValueError("List validation needs choices and no numeric bounds.")
            if any(not item or len(item) > 40 or re.search(r'[,=\r\n"]', item)
                   for item in self.options):
                raise ValueError("List choices must be short, non-empty, and contain no commas or formulas.")
            if len(set(self.options)) != len(self.options) or len(",".join(self.options)) > 240:
                raise ValueError("List choices must be unique and fit inside a spreadsheet validation.")
        else:
            if self.options or self.min_value is None or self.max_value is None or self.min_value > self.max_value:
                raise ValueError("Numeric validation requires ordered min/max values.")
            if self.kind == "whole" and (not self.min_value.is_integer() or not self.max_value.is_integer()):
                raise ValueError("Whole-number validation bounds must be integers.")
        return self


def normalise_metadata(sheet: Any, rows: list[list[Any]]) -> dict[str, Any]:
    """Validate and copy only metadata explicitly supplied by the caller."""
    limits = spreadsheet_limits.get_limits()
    max_col_letter = spreadsheet_limits.col_to_letter(limits.max_cols - 1)
    fields = sheet.model_fields_set
    result: dict[str, Any] = {}
    if "cell_styles" in fields:
        for address in sheet.cell_styles:
            try:
                spreadsheet_limits.parse_cell_address(address, max_rows=limits.max_rows, max_cols=limits.max_cols)
            except ValueError:
                raise HTTPException(
                    422, f"Styles require a valid cell address within A1:{max_col_letter}{limits.max_rows}."
                ) from None
        result["cell_styles"] = {key: value.model_dump() for key, value in sheet.cell_styles.items()}
    if "freeze" in fields:
        result["freeze"] = sheet.freeze
    if "filter_enabled" in fields:
        result["filter_enabled"] = sheet.filter_enabled
    if "column_widths" in fields:
        if len(sheet.column_widths) > limits.max_cols:
            raise HTTPException(422, f"Column widths exceed the limit of {limits.max_cols} columns.")
        for key, width in sheet.column_widths.items():
            try:
                spreadsheet_limits.parse_column_label(key, max_cols=limits.max_cols)
            except ValueError:
                raise HTTPException(
                    422, f"Column widths must use A–{max_col_letter} and values from 8–48."
                ) from None
            if not isinstance(width, int) or isinstance(width, bool) or not 8 <= width <= 48:
                raise HTTPException(
                    422, f"Column widths must use A–{max_col_letter} and values from 8–48."
                )
        result["column_widths"] = dict(sheet.column_widths)
    if "validations" in fields:
        if len(sheet.validations) > limits.max_cols:
            raise HTTPException(422, f"Column validations exceed the limit of {limits.max_cols} columns.")
        seen = set()
        for rule in sheet.validations:
            if rule.column in seen:
                raise HTTPException(422, "One validation rule per column is allowed.")
            seen.add(rule.column)
            try:
                index = spreadsheet_limits.parse_column_label(rule.column, max_cols=limits.max_cols)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            for row in rows[1:]:  # First row is always the heading, not validated.
                if index >= len(row) or row[index] is None or row[index] == "":
                    continue
                value = row[index]
                if isinstance(value, str) and value.startswith("="):
                    raise HTTPException(422, f"Formulas are not permitted in validated column {rule.column}.")
                if rule.kind == "list" and str(value) not in rule.options:
                    raise HTTPException(422, f"Column {rule.column} contains a value outside its permitted list.")
                if rule.kind != "list":
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                        raise HTTPException(422, f"Column {rule.column} requires numeric values.")
                    if rule.kind == "whole" and not float(value).is_integer():
                        raise HTTPException(422, f"Column {rule.column} requires whole numbers.")
                    if not rule.min_value <= value <= rule.max_value:
                        raise HTTPException(422, f"Column {rule.column} is outside its numeric validation limits.")
        result["validations"] = [rule.model_dump() for rule in sheet.validations]
    return result


def apply_formatting(ws: Any, sheet: dict[str, Any]) -> None:
    for address, style in sheet.get("cell_styles", {}).items():
        c = ws[address]
        c.font = Font(name="Aptos", size=11, bold=style["bold"], italic=style["italic"],
                      color=style["color"][1:])
        c.fill = PatternFill("solid", fgColor=style["fill"][1:])
        c.alignment = Alignment(horizontal=style["align"], vertical="center", wrap_text=True)
        c.number_format = FORMAT_MAP[style["number_format"]]
    freeze = sheet.get("freeze")
    if freeze is not None:
        ws.freeze_panes = {"none": None, "row": "A2", "column": "B1", "both": "B2"}[freeze]
    if "filter_enabled" in sheet:
        ws.auto_filter.ref = None
        if sheet["filter_enabled"] and sheet["rows"]:
            width = max((len(row) for row in sheet["rows"]), default=1)
            if width:
                ws.auto_filter.ref = f"A1:{spreadsheet_limits.col_to_letter(width - 1)}{len(sheet['rows'])}"
    for letter, width in sheet.get("column_widths", {}).items():
        ws.column_dimensions[letter].width = width
    for rule in sheet.get("validations", []):
        kind = rule["kind"]
        if kind == "list":
            validation = DataValidation(type="list", formula1='"' + ",".join(rule["options"]) + '"',
                                        allow_blank=True)
        else:
            validation = DataValidation(type=kind, operator="between",
                                        formula1=str(rule["min_value"]), formula2=str(rule["max_value"]),
                                        allow_blank=True)
        validation.showErrorMessage = True
        validation.error = "Enter a value that meets the column rule."
        validation.errorTitle = "Invalid worksheet value"
        ws.add_data_validation(validation)
        last_row = max(len(sheet.get("rows") or ()), 100)
        validation.add(f"{rule['column']}2:{rule['column']}{last_row}")
    # Conditional highlighting, print setup and a chart from plain data.
    try:
        from openpyxl.formatting.rule import CellIsRule, ColorScaleRule, DataBarRule
        for rule in sheet.get("conditional", [])[:16]:
            rng = str(rule.get("range", ""))[:20]
            if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}:[A-Z]{1,3}[1-9][0-9]{0,6}", rng):
                continue
            kind = rule.get("kind")
            if kind == "color_scale":
                ws.conditional_formatting.add(rng, ColorScaleRule(start_type="min", start_color="F8696B", end_type="max", end_color="63BE7B"))
            elif kind == "data_bar":
                ws.conditional_formatting.add(rng, DataBarRule(start_type="min", end_type="max", color="5B9BD5"))
            elif kind == "cell_is" and rule.get("operator") in ("lessThan", "greaterThan", "equal", "notEqual"):
                ws.conditional_formatting.add(rng, CellIsRule(operator=rule["operator"], formula=[str(float(rule.get("value", 0)))],
                    fill=PatternFill("solid", fgColor="FFC7CE"), font=Font(color="9C0006")))
    except Exception:
        pass
    print_setup = sheet.get("print") or {}
    ws.page_setup.orientation = "landscape" if print_setup.get("landscape") else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "1:1"
    ws.oddHeader.center.text = str(print_setup.get("title", ""))[:80]
    ws.oddFooter.center.text = "Page &P of &N"
    chart = sheet.get("chart") or {}
    if chart.get("data") and re.fullmatch(r"[A-P][0-9]{1,3}:[A-P][0-9]{1,3}", str(chart["data"])):
        try:
            from openpyxl.chart import BarChart, LineChart, PieChart, Reference
            cls = {"bar": BarChart, "column": BarChart, "line": LineChart, "pie": PieChart}.get(chart.get("type", "column"), BarChart)
            obj = cls(); obj.title = str(chart.get("title", "Chart"))[:80]
            obj.add_data(Reference(ws, min_col=ord(chart["data"][0]) - 64, min_row=int(chart["data"].split(":")[0][1:]),
                                   max_col=ord(chart["data"].split(":")[1][0]) - 64, max_row=int(chart["data"].split(":")[1][1:])),
                         titles_from_data=True)
            ws.add_chart(obj, str(chart.get("anchor", "A12"))[:8])
        except Exception:
            pass


def pivot_summary(rows, group_col, value_col=None, agg="sum"):
    """Group-by summary (pivot-style) over plain rows; header row first."""
    if not rows:
        return {"headers": [], "rows": []}
    groups = {}
    for row in rows[1:]:
        key = str(row[group_col]) if group_col < len(row) and row[group_col] is not None else "(blank)"
        val = row[value_col] if value_col is not None and value_col < len(row) else None
        g = groups.setdefault(key, [])
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            g.append(float(val))
        elif agg == "count":
            g.append(1.0)
    out = []
    for key in sorted(groups):
        vals = groups[key]
        total = {"sum": sum(vals), "count": float(len(vals)),
                 "average": (sum(vals) / len(vals) if vals else 0.0),
                 "min": (min(vals) if vals else 0.0), "max": (max(vals) if vals else 0.0)}[agg]
        out.append([key, round(total, 6)])
    return {"headers": [str(rows[0][group_col]) if group_col < len(rows[0]) else "Group", agg.title()], "rows": out}



def import_cell_style(cell: Any, warnings: set[str]) -> dict[str, Any] | None:
    """Safely extract visible bounded styles; unsupported spreadsheet styles are never copied raw."""
    if not getattr(cell, "has_style", False):
        return None
    result = CellFormat().model_dump()
    result["bold"] = bool(cell.font.bold)
    result["italic"] = bool(cell.font.italic)
    if cell.alignment.horizontal in ("left", "center", "right"):
        result["align"] = cell.alignment.horizontal
    for key, obj in (("fill", cell.fill.fgColor), ("color", cell.font.color)):
        if obj is not None and obj.type == "rgb" and isinstance(obj.rgb, str) and len(obj.rgb) == 8:
            result[key] = "#" + obj.rgb[-6:].upper()
    for identifier, number_format in FORMAT_MAP.items():
        if cell.number_format == number_format:
            result["number_format"] = identifier
            break
    else:
        if cell.number_format not in ("General", "0"):
            warnings.add("Some custom spreadsheet number formats were not imported.")
    return result if result != CellFormat().model_dump() else None
