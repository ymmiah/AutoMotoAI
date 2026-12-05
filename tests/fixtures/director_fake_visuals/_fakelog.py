"""Shared event log for the visual-engine stand-ins (FAKE_VISUALS_LOG, one JSON object per line)."""
import json
import os


def event(**kw) -> None:
    path = os.environ.get("FAKE_VISUALS_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(kw) + "\n")
