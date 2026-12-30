"""Mewlith format-edit core.

Dedicated, tested edit workflows for docx, txt, md, csv, xlsx, pptx and
pdf, with honest convert-only handling for legacy doc, xls and ppt.
Originals are preserved copy-on-write with hashes; every edit is a
validated structured operation with undo/redo snapshots and
preservation checks.  Deterministic code does the work; a model may
only advise by proposing an operation that passes the same gates.
"""
from .common import (
    ASK_EXAMPLES, FORMATS, LEGACY, MODERN, AskParseError,
    ConvertOnlyError, EditError, UnsupportedError, ValidationError,
    find_placeholders, parse_plain_ask, propose_op,
    sha256, validate_op,
)
from .fixtures import build_fixture
from .handlers import apply_bytes, conversion_plan, inspect_bytes
from .session import (EditSession, convert_legacy, detect_format,
                      detect_format_info, export_check)

__version__ = "1.0.0"
__all__ = [
    "ASK_EXAMPLES", "FORMATS", "LEGACY", "MODERN", "AskParseError",
    "ConvertOnlyError", "EditError", "EditSession", "UnsupportedError",
    "ValidationError", "apply_bytes", "build_fixture", "conversion_plan",
    "convert_legacy", "detect_format", "detect_format_info", "export_check",
    "find_placeholders",
    "inspect_bytes", "parse_plain_ask", "propose_op",
    "sha256", "validate_op",
]
