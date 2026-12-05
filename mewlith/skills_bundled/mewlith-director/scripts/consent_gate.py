#!/usr/bin/env python3
"""HARD GATE for voice cloning. No consent record = no clone. Nothing here can be skipped by a flag.

Rules enforced in code:
  * A voice may be cloned only if (a) it is the user's own voice, or (b) the speaker gave a RECORDED
    consent statement that is saved in <project>/consent/ and registered here (sha256-pinned).
  * Public figures / third parties without consent: refused (register --public-figure is rejected).
  * The reference audio used for cloning must be registered and unchanged (sha256 match).
  * Consent can expire or be revoked; revoked/expired = refused.
  * Every generated clone clip is logged (hash, engine, watermark flag, disclosure) - 'log-output'.
  * The log is append-only JSONL with a hash chain, so edits to past lines are detectable (verify).

Commands (all take --project <project folder>):
  register  --speaker NAME --relationship self|consenting-person --statement-audio FILE --reference-audio FILE
            --scope "what the clone may be used for" [--expires YYYY-MM-DD] [--statement-text "I, NAME, consent..."]
  check     --speaker NAME --reference-audio FILE            exit 0 = allowed, 3 = REFUSED
  revoke    --speaker NAME [--reason TEXT]
  log-output --speaker NAME --output FILE --engine chatterbox|openvoice --watermarked yes|no
  verify                                                       check the log hash chain
  list
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _registry  # noqa: E402 - engine registry and licence gate (stdlib only)

REFUSED = 3
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".mp4", ".mov", ".webm"}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "speaker"


class Log:
    def __init__(self, project: Path):
        self.dir = project / "consent"  # created on the first write only: check/verify/list never write
        self.path = self.dir / "CONSENT_LOG.jsonl"

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines() if x.strip()]

    def append(self, rec: dict) -> dict:
        self.dir.mkdir(parents=True, exist_ok=True)
        rows = self.read()
        rec = {**rec, "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
               "prev": rows[-1]["hash"] if rows else "0" * 64}
        rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def verify(self) -> tuple[bool, str]:
        prev = "0" * 64
        for i, r in enumerate(self.read(), 1):
            body = {k: v for k, v in r.items() if k != "hash"}
            if r.get("prev") != prev or hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest() != r.get("hash"):
                return False, f"line {i} was altered or reordered"
            prev = r["hash"]
        return True, "ok"


def state_for(rows: list[dict], speaker: str) -> dict | None:
    """Latest register record for the speaker, or None if absent/revoked."""
    cur = None
    for r in rows:
        if slug(r.get("speaker", "")) != slug(speaker):
            continue
        if r["event"] == "register":
            cur = r
        elif r["event"] == "revoke":
            cur = None
    return cur


def refuse(msg: str) -> int:
    print(f"REFUSED: {msg}", file=sys.stderr)
    print("Do NOT clone this voice. Use a stock voice (Kokoro/Piper) or get a recorded consent statement first.", file=sys.stderr)
    return REFUSED


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["register", "check", "revoke", "log-output", "verify", "list"])
    ap.add_argument("--project", required=True)
    ap.add_argument("--speaker")
    ap.add_argument("--relationship", choices=["self", "consenting-person"])
    ap.add_argument("--statement-audio"); ap.add_argument("--statement-text")
    ap.add_argument("--reference-audio"); ap.add_argument("--scope")
    ap.add_argument("--expires"); ap.add_argument("--reason", default="")
    ap.add_argument("--public-figure", action="store_true", help="declare the speaker is a public figure (always refused unless relationship=self)")
    ap.add_argument("--output"); ap.add_argument("--engine"); ap.add_argument("--watermarked", choices=["yes", "no"])
    a = ap.parse_args()
    log = Log(Path(a.project))

    if a.cmd == "verify":
        ok, msg = log.verify(); print(("CHAIN OK" if ok else "CHAIN BROKEN") + f": {msg}"); return 0 if ok else 1
    if a.cmd == "list":
        for r in log.read():
            print(r["ts"], r["event"], r.get("speaker", ""), r.get("scope", r.get("output", "")))
        return 0
    if not a.speaker:
        print("--speaker is required", file=sys.stderr); return 2

    if a.cmd == "register":
        if not (a.relationship and a.statement_audio and a.reference_audio and a.scope):
            print("register needs --relationship --statement-audio --reference-audio --scope", file=sys.stderr); return 2
        if a.public_figure and a.relationship != "self":
            return refuse("public figures cannot be cloned without verified consent from them; this tool does not accept third-party claims")
        sa, ra = Path(a.statement_audio), Path(a.reference_audio)
        for p in (sa, ra):
            if not p.is_file() or p.suffix.lower() not in AUDIO_EXT:
                return refuse(f"missing or non-audio file: {p}")
        if sa.resolve() == ra.resolve():
            return refuse("the consent statement and the reference sample must be separate recordings")
        if a.expires:
            try:
                dt.date.fromisoformat(a.expires)
            except ValueError:
                print("--expires must be YYYY-MM-DD", file=sys.stderr); return 2
        # keep copies inside the project so the evidence travels with it
        cdir = log.dir / slug(a.speaker); cdir.mkdir(parents=True, exist_ok=True)
        stmt_copy, ref_copy = cdir / f"consent_statement{sa.suffix.lower()}", cdir / f"reference_voice{ra.suffix.lower()}"
        stmt_copy.write_bytes(sa.read_bytes()); ref_copy.write_bytes(ra.read_bytes())
        rec = log.append({"event": "register", "speaker": a.speaker, "relationship": a.relationship, "scope": a.scope,
                          "expires": a.expires, "statement_file": str(stmt_copy), "statement_sha256": sha256(stmt_copy),
                          "statement_text": a.statement_text or "", "reference_file": str(ref_copy),
                          "reference_sha256": sha256(ref_copy)})
        print(f"REGISTERED consent for {a.speaker} ({a.relationship}); reference voice copy: {ref_copy}")
        print("Use THIS copy as the cloning reference. Record: " + rec["hash"][:12]); return 0

    rows = log.read()
    ok, msg = log.verify()
    if not ok:
        return refuse(f"consent log integrity check failed ({msg})")

    if a.cmd == "check":
        if not a.reference_audio:
            print("check needs --reference-audio", file=sys.stderr); return 2
        st = state_for(rows, a.speaker)
        if st is None:
            return refuse(f"no active consent record for '{a.speaker}' in {log.path}")
        if st.get("expires") and dt.date.fromisoformat(st["expires"]) < dt.date.today():
            return refuse(f"consent for '{a.speaker}' expired on {st['expires']}")
        ref = Path(a.reference_audio)
        if not ref.is_file() or sha256(ref) != st["reference_sha256"]:
            return refuse("reference audio is not the one registered under this consent (hash mismatch)")
        stmt = Path(st["statement_file"])
        if not stmt.is_file() or sha256(stmt) != st["statement_sha256"]:
            return refuse("consent statement recording is missing or was changed")
        print(f"ALLOWED: {a.speaker} - scope: {st['scope']}"); return 0

    if a.cmd == "revoke":
        log.append({"event": "revoke", "speaker": a.speaker, "reason": a.reason}); print(f"REVOKED {a.speaker}"); return 0

    if a.cmd == "log-output":
        st = state_for(rows, a.speaker)
        if st is None:
            return refuse(f"cannot log a clone output: no active consent for '{a.speaker}'")
        out = Path(a.output or "")
        if not out.is_file() or not a.engine or not a.watermarked:
            print("log-output needs --output (existing file) --engine --watermarked", file=sys.stderr); return 2
        if a.engine not in _registry.clone_engines():
            e = _registry.entry(a.engine)
            why = f"{e['name']} is {e['verdict']} ({e['licence']}): {e.get('reason', '')}" if e else "it is not in the engine registry"
            return refuse(f"cannot log a clip from engine '{a.engine}': {why} Cloning engines allowed: "
                          + ", ".join(_registry.clone_engines()))
        if a.watermarked != "yes":
            return refuse("outputs from a cloned voice must carry a watermark (Chatterbox/Perth or AudioSeal); not logged")
        log.append({"event": "output", "speaker": a.speaker, "output": str(out), "output_sha256": sha256(out),
                    "engine": a.engine, "watermarked": True, "disclosure_required": True})
        print("LOGGED. Add 'AI-generated voice of <speaker>, used with consent' to CREDITS.md and the video description."); return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
