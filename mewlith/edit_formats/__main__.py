"""Command line: inspect, check, placeholders, ask.

Examples:
    python3 -m mewlith.edit_formats inspect report.docx
    python3 -m mewlith.edit_formats check report.docx --publish
    python3 -m mewlith.edit_formats ask report.docx 'replace "draft" with "final"' \
        --out report-final.docx
"""
from __future__ import annotations

import argparse
import json
import sys

from .common import EditError
from .session import EditSession


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="mewlith-edit")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "check", "placeholders"):
        cmd = sub.add_parser(name)
        cmd.add_argument("path")
        if name == "check":
            cmd.add_argument("--publish", action="store_true")
    ask = sub.add_parser("ask")
    ask.add_argument("path")
    ask.add_argument("ask")
    ask.add_argument("--out", required=True,
                     help="new file to write; the original is never changed")
    args = parser.parse_args(argv)
    try:
        session = EditSession.open(args.path)
        if args.command == "inspect":
            result = session.inspect()
            result.pop("text", None)
        elif args.command == "placeholders":
            result = {"placeholders": session.placeholders()}
        elif args.command == "check":
            result = session.export_check(publish=args.publish)
        else:
            applied = session.ask(args.ask)
            saved = session.save_as(args.out)
            result = {"op": applied["op"], "source": applied["source"],
                      "detail": applied["detail"],
                      "preservation": applied["preservation"],
                      "saved": saved["path"],
                      "original_hash": saved["original_hash"],
                      "hash": saved["hash"]}
    except (EditError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, default=str))
    if args.command == "check" and not result["ok"]:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
