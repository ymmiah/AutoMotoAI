"""``python -m automoto`` still works (it runs ``python -m mewlith``)."""

from mewlith.cli import main


def legacy_main() -> int:
    """The old ``automoto`` command: same as ``mewlith``, with a one-line hint to switch."""
    import sys

    print("Note: the 'automoto' command is now 'mewlith' (this alias keeps working for now).", file=sys.stderr)
    return main()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(legacy_main())
