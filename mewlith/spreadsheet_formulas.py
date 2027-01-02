"""V2 offline spreadsheet calculation engine.

A bounded, purpose-written parser evaluates a conservative spreadsheet-like subset.
It never invokes Python eval/exec, OS/network APIs, UDFs, volatile functions,
external workbooks, macros or user-provided code. Original cell text is not
mutated. Intended to serve small owner-controlled workbook previews, not
financial accounting or a drop-in spreadsheet engine.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, DivisionByZero, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Any

from mewlith import spreadsheet_limits

MAX_FORMULA_LENGTH = 300
MAX_FORMULAS = 500
MAX_AST_NODES = 200
MAX_DEPTH = 60
MAX_EVAL_STEPS = 30_000
MAX_ABS = Decimal("1000000000000")
_TOKEN = re.compile(
    r'\s*(?:(?P<num>[0-9]+(?:\.[0-9]+)?)|'
    r'(?P<text>"(?:[^"]|"")*")|'
    r'(?P<word>[A-Za-z_][A-Za-z_0-9]*)|'
    r'(?P<op><>|<=|>=|[+\-*/^(),:=<>]))',
    re.ASCII,
)
_REF = re.compile(r"^([A-Za-z]+)([1-9][0-9]*)$", re.ASCII)
_FUNCTIONS = frozenset(("SUM","AVERAGE","MIN","MAX","COUNT","COUNTA","IF","IFERROR","AND","OR","NOT","ROUND","ABS","SQRT","POWER","MOD","INT","LEN","UPPER","LOWER","TRIM","CONCAT","LEFT","RIGHT","MID","SUMIF","COUNTIF","AVERAGEIF","VLOOKUP","INDEX","MATCH","YEAR","MONTH","DAY"))
_PRECEDENCE = {"=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1,
               "+": 2, "-": 2, "*": 3, "/": 3, "^": 4}


@dataclass
class FormulaError(Exception):
    code: str
    detail: str

    def __str__(self):
        return self.code


def _ref(raw: str) -> tuple[int, int]:
    m = _REF.fullmatch(raw)
    if not m:
        raise FormulaError("#NAME?", "Unknown identifier or function.")
    limits = spreadsheet_limits.get_limits()
    col = 0
    for letter in m.group(1).upper():
        col = col * 26 + ord(letter) - ord("A") + 1
        if col > limits.max_cols:
            max_col = spreadsheet_limits.col_to_letter(limits.max_cols - 1)
            raise FormulaError("#REF!", f"Cell references must be in columns A–{max_col}.")
    row = int(m.group(2))
    if not 1 <= row <= limits.max_rows:
        raise FormulaError("#REF!", f"Cell references must be in rows 1–{limits.max_rows:,}.")
    return row - 1, col - 1


def _label(row: int, col: int) -> str:
    return spreadsheet_limits.cell_label(row, col)


class Parser:
    def __init__(self, source: str):
        if not source.startswith("=") or len(source) > MAX_FORMULA_LENGTH:
            raise FormulaError("#PARSE!", "Formula must begin with = and be at most 300 characters.")
        self.tokens: list[tuple[str, str]] = []
        pos = 1
        while pos < len(source):
            if not source[pos:].strip():
                break
            match = _TOKEN.match(source, pos)
            if not match or match.end() <= pos:
                raise FormulaError("#PARSE!", "Formula contains unsupported syntax.")
            token_type = match.lastgroup
            value = match.group(token_type)
            self.tokens.append((token_type, value))
            if len(self.tokens) > MAX_AST_NODES:
                raise FormulaError("#LIMIT!", "Formula has too many tokens.")
            pos = match.end()
        self.pos = 0
        self.node_count = 0

    def peek(self) -> str | None:
        return self.tokens[self.pos][1] if self.pos < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        if self.pos >= len(self.tokens):
            raise FormulaError("#PARSE!", "Formula ended unexpectedly.")
        value = self.tokens[self.pos]
        self.pos += 1
        return value

    def expect(self, value: str):
        if self.peek() != value:
            raise FormulaError("#PARSE!", "Expected " + value + " in formula.")
        self.take()

    def node(self, *parts):
        self.node_count += 1
        if self.node_count > MAX_AST_NODES:
            raise FormulaError("#LIMIT!", "Formula exceeds complexity limit.")
        return parts

    def parse(self):
        root = self.expression(0, 0)
        if self.peek() is not None:
            raise FormulaError("#PARSE!", "Unexpected trailing formula input.")
        return root

    def expression(self, min_priority: int, depth: int):
        if depth > MAX_DEPTH:
            raise FormulaError("#LIMIT!", "Formula nesting is too deep.")
        kind, word = self.take()
        if word in ("+", "-"):
            left = self.node("unary", word, self.expression(4, depth + 1))
        elif word == "(":
            left = self.expression(0, depth + 1)
            self.expect(")")
        elif kind == "num":
            try:
                left = self.node("number", Decimal(word))
            except InvalidOperation:
                raise FormulaError("#NUM!", "Invalid numeric literal.") from None
        elif kind == "text":
            left = self.node("text", word[1:-1].replace('""', '"'))
        elif kind == "word":
            upper = word.upper()
            if self.peek() == "(":
                self.take()
                args = []
                if self.peek() != ")":
                    while True:
                        if len(args) >= 20:
                            raise FormulaError("#LIMIT!", "Too many function arguments.")
                        args.append(self.expression(0, depth + 1))
                        if self.peek() != ",":
                            break
                        self.take()
                self.expect(")")
                if upper not in _FUNCTIONS:
                    raise FormulaError("#NAME?", "Unsupported spreadsheet function.")
                if upper == "IF" and len(args) not in (2,3):
                    raise FormulaError("#PARSE!", "IF requires two or three arguments.")
                if upper != "IF" and not args:
                    raise FormulaError("#PARSE!", "Aggregate needs an argument.")
                left = self.node("call", upper, args)
            elif upper in ("TRUE", "FALSE"):
                left = self.node("bool", upper == "TRUE")
            else:
                _ref(word)  # validate early; no named ranges in v2
                left = self.node("ref", upper)
                if self.peek() == ":":
                    self.take()
                    ref_kind, finish = self.take()
                    if ref_kind != "word":
                        raise FormulaError("#PARSE!", "A range needs two cell references.")
                    _ref(finish)
                    left = self.node("range", upper, finish.upper())
        else:
            raise FormulaError("#PARSE!", "Expected a number, cell, or supported function.")
        while (symbol := self.peek()) in _PRECEDENCE and _PRECEDENCE[symbol] >= min_priority:
            self.take()
            priority = _PRECEDENCE[symbol]
            # Exponentiation is right-associative; other operators are left-associative.
            right = self.expression(priority if symbol == "^" else priority + 1, depth + 1)
            left = self.node("binary", symbol, left, right)
        return left


def _within(value: Decimal) -> Decimal:
    if not value.is_finite() or abs(value) > MAX_ABS:
        raise FormulaError("#NUM!", "Calculated value is outside the supported range.")
    return value


def _sheet_round(value: Decimal) -> Decimal:
    """Round to spreadsheet's 15 significant decimal digits.

    Applied only where spreadsheet's precision shows: presented results and comparisons.
    Intermediates keep full precision, so chained arithmetic does not drift the way
    rounding every step would (1/3*3 is 1 in spreadsheet, 0.999... at 28 digits).
    """
    if value == 0:
        return Decimal(0)
    return value.quantize(Decimal(1).scaleb(value.adjusted() - 14), rounding=ROUND_HALF_UP)


def _type_rank(value: Any) -> int:
    """spreadsheet comparison ordering across types: number < text < logical."""
    if isinstance(value, bool):
        return 2
    if isinstance(value, str):
        return 1
    return 0


def _decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(int(value))
    if value is None or value == "":
        return Decimal(0)
    if isinstance(value, (int, float)):
        return _within(Decimal(str(value)))
    raise FormulaError("#VALUE!", "An arithmetic operand is not a number.")


def _display(value: Any) -> str | bool | None:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise FormulaError("#NUM!", "Non-finite result.")
        value = _sheet_round(value)
        return format(value.normalize(), "f") if value else "0"
    return value


def _value_truth(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return False
    if isinstance(value, (Decimal, int, float)):
        return bool(value)
    raise FormulaError("#VALUE!", "IF condition must be a boolean or numeric value.")


def _range_cells(first: str, last: str) -> list[tuple[int, int]]:
    a, b = _ref(first), _ref(last)
    if a[0] > b[0] or a[1] > b[1]:
        raise FormulaError("#REF!", "Ranges must run top-left to bottom-right.")
    return [(row, col) for row in range(a[0], b[0] + 1)
            for col in range(a[1], b[1] + 1)]


def _dependencies(node: tuple) -> set[tuple[int, int]]:
    kind = node[0]
    if kind == "ref":
        return {_ref(node[1])}
    if kind == "range":
        return set(_range_cells(node[1], node[2]))
    if kind == "unary":
        return _dependencies(node[2])
    if kind == "binary":
        return _dependencies(node[2]) | _dependencies(node[3])
    if kind == "call":
        result: set[tuple[int, int]] = set()
        for arg in node[2]:
            result.update(_dependencies(arg))
        return result
    return set()


def calculate(workbook: dict[str, Any]) -> dict[str, Any]:
    """Compute limited, same-sheet formulas. Read-only; never save or execute code."""
    if workbook.get("calculation_mode", "literal") != "formulas":
        return {"mode": "literal", "formula_count": 0, "results": [], "errors": [],
                "limitations": "Legacy/literal workbooks never evaluate =-prefixed text."}
    sheets = workbook["sheets"]
    expressions: dict[tuple[int, int, int], tuple] = {}
    parsing_errors: dict[tuple[int, int, int], FormulaError] = {}
    for sheet_index, sheet in enumerate(sheets):
        for row_index, row in enumerate(sheet["rows"]):
            for col_index, raw in enumerate(row):
                if not isinstance(raw, str) or not raw.startswith("="):
                    continue
                key = (sheet_index, row_index, col_index)
                if len(expressions) + len(parsing_errors) >= MAX_FORMULAS:
                    raise FormulaError("#LIMIT!", "V2 supports at most 500 formulas per workbook.")
                try:
                    expressions[key] = Parser(raw).parse()
                except FormulaError as exc:
                    parsing_errors[key] = exc
    memo: dict[tuple[int, int, int], Any] = {}
    busy: set[tuple[int, int, int]] = set()
    steps = 0

    def evaluate_cell(key: tuple[int, int, int], depth: int) -> Any:
        nonlocal steps
        steps += 1
        if steps > MAX_EVAL_STEPS or depth > MAX_DEPTH:
            raise FormulaError("#LIMIT!", "Formula evaluation exceeded resource limits.")
        if key in memo:
            value = memo[key]
            if isinstance(value, FormulaError):
                raise value
            return value
        if key in busy:
            raise FormulaError("#CYCLE!", "Circular cell dependency detected.")
        sheet_id, row_id, col_id = key
        rows = sheets[sheet_id]["rows"]
        raw = rows[row_id][col_id] if row_id < len(rows) and col_id < len(rows[row_id]) else None
        if key not in expressions and key not in parsing_errors:
            return raw
        if key in parsing_errors:
            raise parsing_errors[key]
        busy.add(key)
        try:
            value = evaluate(expressions[key], sheet_id, depth + 1)
            memo[key] = value
            return value
        except FormulaError as exc:
            memo[key] = exc
            raise
        finally:
            busy.remove(key)

    def evaluate(node: tuple, sheet_id: int, depth: int) -> Any:
        nonlocal steps
        steps += 1
        if steps > MAX_EVAL_STEPS or depth > MAX_DEPTH:
            raise FormulaError("#LIMIT!", "Formula evaluation exceeded resource limits.")
        kind = node[0]
        if kind in ("number", "text", "bool"):
            return node[1]
        if kind == "ref":
            row_id, col_id = _ref(node[1])
            return evaluate_cell((sheet_id, row_id, col_id), depth + 1)
        if kind == "range":
            raise FormulaError("#VALUE!", "Cell ranges can only appear inside aggregate functions.")
        if kind == "unary":
            value = _decimal(evaluate(node[2], sheet_id, depth + 1))
            return _within(value if node[1] == "+" else -value)
        if kind == "binary":
            op = node[1]
            left = evaluate(node[2], sheet_id, depth + 1)
            right = evaluate(node[3], sheet_id, depth + 1)
            if op in ("=", "<>", "<", ">", "<=", ">="):
                if isinstance(left, str) and isinstance(right, str):
                    a, b = left.casefold(), right.casefold()
                elif isinstance(left, str) or isinstance(right, str):
                    # spreadsheet never coerces text in a comparison: text is never equal to a
                    # number or a logical, and ordering follows type (number < text < logical).
                    if op == "=":
                        return False
                    if op == "<>":
                        return True
                    a, b = _type_rank(left), _type_rank(right)
                else:
                    a, b = _sheet_round(_decimal(left)), _sheet_round(_decimal(right))
                return {"=": a == b, "<>": a != b, "<": a < b,
                        ">": a > b, "<=": a <= b, ">=": a >= b}[op]
            a, b = _decimal(left), _decimal(right)
            with localcontext() as ctx:
                ctx.prec = 28
                try:
                    if op == "+": return _within(a + b)
                    if op == "-": return _within(a - b)
                    if op == "*": return _within(a * b)
                    if op == "/":
                        if not b: raise FormulaError("#DIV/0!", "Cannot divide by zero.")
                        return _within(a / b)
                    if op == "^":
                        if b != b.to_integral_value() or abs(b) > 12:
                            raise FormulaError("#NUM!", "Power must use a small integer exponent.")
                        return _within(a ** int(b))
                except (InvalidOperation, OverflowError, DivisionByZero):
                    raise FormulaError("#NUM!", "Invalid numeric operation.") from None
            raise FormulaError("#PARSE!", "Unknown operator.")
        if kind == "call":
            function, args = node[1], node[2]
            if function == "IF":
                condition = evaluate(args[0], sheet_id, depth + 1)
                if _value_truth(condition):
                    return evaluate(args[1], sheet_id, depth + 1)
                return evaluate(args[2], sheet_id, depth + 1) if len(args) == 3 else False
            def ev(a): return evaluate(a, sheet_id, depth + 1)
            def rng(a):
                if a[0] != "range": raise FormulaError("#VALUE!", "A cell range is required.")
                cells = _range_cells(a[1], a[2]); r0, c0 = cells[0]
                rows = []
                for r, c in cells:
                    while len(rows) <= r - r0: rows.append([])
                    rows[r - r0].append(evaluate_cell((sheet_id, r, c), depth + 1))
                return rows
            def flat(a): return [v for row in rng(a) for v in row] if a[0] == "range" else [ev(a)]
            def num(a): return _decimal(ev(a))
            def txt(v): return "" if v is None else str(_display(v) if isinstance(v, Decimal) else v)
            if function == "IFERROR":
                if len(args) != 2: raise FormulaError("#PARSE!", "IFERROR needs two arguments.")
                try: return ev(args[0])
                except FormulaError: return ev(args[1])
            if function in ("AND", "OR"):
                vals = [_value_truth(v) for a in args for v in flat(a)]
                return all(vals) if function == "AND" else any(vals)
            if function == "NOT": return not _value_truth(ev(args[0]))
            if function == "ROUND":
                places = int(num(args[1])) if len(args) > 1 else 0
                if not -9 <= places <= 9: raise FormulaError("#NUM!", "ROUND places out of range.")
                return _within(num(args[0]).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))
            if function == "ABS": return _within(abs(num(args[0])))
            if function == "SQRT":
                v = num(args[0])
                if v < 0: raise FormulaError("#NUM!", "SQRT of a negative number.")
                return _within(v.sqrt())
            if function == "POWER":
                b = num(args[1])
                if b != b.to_integral_value() or abs(b) > 12: raise FormulaError("#NUM!", "POWER exponent must be a small integer.")
                return _within(num(args[0]) ** int(b))
            if function == "MOD":
                b = num(args[1])
                if not b: raise FormulaError("#DIV/0!", "MOD by zero.")
                return _within(num(args[0]) % b)
            if function == "INT": return _within(Decimal(int(num(args[0]).to_integral_value(rounding="ROUND_FLOOR"))))
            if function == "LEN": return Decimal(len(txt(ev(args[0]))))
            if function == "UPPER": return txt(ev(args[0])).upper()
            if function == "LOWER": return txt(ev(args[0])).lower()
            if function == "TRIM": return " ".join(txt(ev(args[0])).split())
            if function == "CONCAT": return "".join(txt(v) for a in args for v in flat(a))[:10000]
            if function in ("LEFT", "RIGHT"):
                t, n = txt(ev(args[0])), max(0, int(num(args[1])) if len(args) > 1 else 1)
                return t[:n] if function == "LEFT" else (t[-n:] if n else "")
            if function == "MID":
                t, start, n = txt(ev(args[0])), max(1, int(num(args[1]))), max(0, int(num(args[2])))
                return t[start - 1:start - 1 + n]
            if function in ("YEAR", "MONTH", "DAY"):
                import datetime as _dt
                try: d = _dt.date.fromisoformat(txt(ev(args[0]))[:10])
                except ValueError: raise FormulaError("#VALUE!", "Date must be YYYY-MM-DD text.") from None
                return Decimal(getattr(d, function.lower()))
            if function in ("SUMIF", "COUNTIF", "AVERAGEIF"):
                crit = ev(args[1])
                def match(v):
                    if isinstance(crit, str) and crit[:2] in (">=", "<=", "<>") or isinstance(crit, str) and crit[:1] in (">", "<", "="):
                        op = crit[:2] if crit[:2] in (">=", "<=", "<>") else crit[:1]; raw = crit[len(op):]
                        try: rhs = Decimal(raw); lhs = _decimal(v)
                        except Exception: lhs, rhs = txt(v).casefold(), raw.casefold()
                        return {"=": lhs == rhs, "<>": lhs != rhs, ">": lhs > rhs, "<": lhs < rhs, ">=": lhs >= rhs, "<=": lhs <= rhs}[op]
                    if isinstance(crit, str) or isinstance(v, str): return txt(v).casefold() == txt(crit).casefold()
                    return _decimal(v) == _decimal(crit)
                tested = flat(args[0])
                source = flat(args[2]) if len(args) > 2 else tested
                picked = [_decimal(source[i]) for i, v in enumerate(tested) if i < len(source) and match(v)
                          and isinstance(source[i], (Decimal, int, float)) and not isinstance(source[i], bool)]
                if function == "COUNTIF": return Decimal(sum(1 for v in tested if match(v)))
                if function == "SUMIF": return _within(sum(picked, Decimal(0)))
                if not picked: raise FormulaError("#DIV/0!", "No matching values to average.")
                return _within(sum(picked, Decimal(0)) / len(picked))
            if function == "VLOOKUP":
                needle, table, col = ev(args[0]), rng(args[1]), int(num(args[2]))
                for row in table:
                    if row and txt(row[0]).casefold() == txt(needle).casefold():
                        if not 1 <= col <= len(row): raise FormulaError("#REF!", "VLOOKUP column outside range.")
                        return row[col - 1]
                raise FormulaError("#N/A", "Value not found.")
            if function == "INDEX":
                table, r = rng(args[0]), int(num(args[1])); c = int(num(args[2])) if len(args) > 2 else 1
                if not (1 <= r <= len(table) and 1 <= c <= len(table[r - 1])): raise FormulaError("#REF!", "INDEX outside range.")
                return table[r - 1][c - 1]
            if function == "MATCH":
                needle = ev(args[0])
                for i, v in enumerate(flat(args[1]), 1):
                    if txt(v).casefold() == txt(needle).casefold(): return Decimal(i)
                raise FormulaError("#N/A", "Value not found.")
            flattened: list[Any] = []
            for argument in args:
                if argument[0] == "range":
                    for row_id, col_id in _range_cells(argument[1], argument[2]):
                        flattened.append(evaluate_cell((sheet_id, row_id, col_id), depth + 1))
                else:
                    flattened.append(evaluate(argument, sheet_id, depth + 1))
            if function == "COUNTA":
                return Decimal(sum(value is not None and value != "" for value in flattened))
            nums: list[Decimal] = []
            for value in flattened:
                if isinstance(value, bool) or value is None or value == "":
                    continue
                if isinstance(value, (Decimal, int, float)):
                    nums.append(_decimal(value))
                # Text stored in a referenced cell or range is not silently coerced.
            if function == "COUNT":
                return Decimal(len(nums))
            if function == "SUM":
                return _within(sum(nums, Decimal(0)))
            if function == "AVERAGE":
                if not nums: raise FormulaError("#DIV/0!", "No numeric values to average.")
                return _within(sum(nums, Decimal(0)) / len(nums))
            if function == "MIN":
                if not nums: raise FormulaError("#VALUE!", "MIN requires numeric data.")
                return _within(min(nums))
            if function == "MAX":
                if not nums: raise FormulaError("#VALUE!", "MAX requires numeric data.")
                return _within(max(nums))
        raise FormulaError("#NAME?", "Unsupported formula element.")

    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for key in sorted(set(expressions) | set(parsing_errors)):
        sheet_id, row, col = key
        entry: dict[str, Any] = {"sheet": sheets[sheet_id]["name"], "cell": _label(row, col)}
        try:
            entry["value"] = _display(evaluate_cell(key, 0))
            entry["dependencies"] = (
                sorted(_label(r, c) for r, c in _dependencies(expressions[key]))
                if key in expressions else []
            )
        except FormulaError as exc:
            entry["value"] = exc.code
            entry["error"] = exc.code
            errors.append({"sheet": entry["sheet"], "cell": entry["cell"],
                           "code": exc.code, "detail": exc.detail})
        results.append(entry)
    return {"mode": "formulas", "formula_count": len(results), "results": results,
            "errors": errors, "limits": {"max_formulas": MAX_FORMULAS,
                                       "max_formula_characters": MAX_FORMULA_LENGTH},
            "limitations": "Same-sheet formulas only; no external workbook links, macros, "
                           "volatile functions, named ranges or full spreadsheet compatibility. "
                           "XLSX recalculation occurs in a compatible spreadsheet application."}
