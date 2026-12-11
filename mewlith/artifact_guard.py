"""Verify what an agent run really produced before its final answer is shown.

Models - local or cloud - sometimes say "the deck is saved and checked" when the tool
calls failed. This module is the harness-level check that no model can talk its way past:

* ``verify_file`` opens a file cheaply and checks it is real: it exists, is not empty,
  and its bytes match its type (Office files are valid zips with their main part,
  PDFs have a header and an end marker, pictures have their signature, text decodes).
* ``Ledger`` records every file a *successful* tool call produced and every failed call.
* ``check_answer`` reads the final answer and finds claims of files or tool actions that
  no successful tool result backs up.
* ``annotate`` rewrites an answer so unverified claims are clearly marked, with the real
  errors, instead of being shown as success.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Office Open XML / OpenDocument: a zip that must contain its main part.
_ZIP_PARTS = {
    ".docx": "word/document.xml", ".docm": "word/document.xml",
    ".xlsx": "xl/workbook.xml", ".xlsm": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml", ".pptm": "ppt/presentation.xml",
    ".odt": "content.xml", ".ods": "content.xml", ".odp": "content.xml",
    ".epub": "META-INF/container.xml", ".zip": "", ".vsix": "", ".jar": "", ".apk": "",
}
_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"), ".bmp": (b"BM",), ".ico": (b"\x00\x00\x01\x00",),
    ".mp3": (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"), ".flac": (b"fLaC",), ".ogg": (b"OggS",),
    ".gz": (b"\x1f\x8b",), ".7z": (b"7z\xbc\xaf\x27\x1c",), ".sqlite": (b"SQLite format 3\x00",),
    ".db": (b"SQLite format 3\x00",),
}
_TEXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".html", ".htm", ".css", ".js", ".ts", ".py", ".xml",
         ".svg", ".yaml", ".yml", ".ini", ".cfg", ".toml", ".log", ".tex", ".bib", ".srt", ".vtt", ".rtf", ".json"}

KNOWN_EXT = tuple(sorted({*_ZIP_PARTS, *_MAGIC, *_TEXT, ".pdf", ".webp", ".wav", ".mp4", ".mov", ".m4a", ".webm",
                          ".doc", ".xls", ".ppt"}, key=len, reverse=True))

# Which tool makes a file of a given type (used in honest retry hints).
CREATOR = {".pptx": "office_create_pptx", ".docx": "office_create_docx", ".xlsx": "office_create_xlsx",
           ".pdf": "office_convert", ".png": "visual_create", ".gif": "visual_create", ".svg": "visual_create"}


@dataclass
class FileCheck:
    ok: bool
    kind: str = ""
    problem: str = ""
    bytes: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"verified": self.ok, "kind": self.kind, "problem": self.problem}


def kind_of(name: str) -> str:
    ext = Path(name).suffix.lower()
    if ext in (".pptx", ".ppt", ".odp", ".pptm"):
        return "presentation"
    if ext in (".docx", ".doc", ".odt", ".rtf", ".docm"):
        return "document"
    if ext in (".xlsx", ".xls", ".ods", ".csv", ".tsv", ".xlsm"):
        return "spreadsheet"
    if ext == ".pdf":
        return "pdf"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico"):
        return "image"
    if ext in (".mp4", ".mov", ".webm", ".mkv"):
        return "video"
    if ext in (".mp3", ".wav", ".m4a", ".ogg", ".flac"):
        return "audio"
    if ext in (".zip", ".7z", ".gz", ".tar", ".rar"):
        return "archive"
    if ext in (".md", ".markdown", ".txt", ".log"):
        return "text"
    if ext in _TEXT:
        return "code"
    return "file"


def verify_file(path: Path) -> FileCheck:
    """Cheap, read-only proof that a file is real and opens as its type. Never runs anything."""
    kind = kind_of(path.name)
    try:
        if not path.is_file():
            return FileCheck(False, kind, "the file does not exist")
        size = path.stat().st_size
    except OSError as exc:
        return FileCheck(False, kind, f"can't read it ({exc.__class__.__name__})")
    if size == 0:
        return FileCheck(False, kind, "the file is empty (0 bytes)", 0)
    ext = path.suffix.lower()
    try:
        if ext in _ZIP_PARTS:
            if not zipfile.is_zipfile(path):
                return FileCheck(False, kind, "the file is damaged: not a valid zip package", size)
            with zipfile.ZipFile(path) as z:
                names = set(z.namelist())
                need = _ZIP_PARTS[ext]
                if need and need not in names:
                    return FileCheck(False, kind, f"the file is damaged: '{need}' is missing", size)
                if size <= 200_000_000:
                    bad = z.testzip()
                    if bad:
                        return FileCheck(False, kind, f"the file is damaged: '{bad}' fails its checksum", size)
            return FileCheck(True, kind, "", size)
        with path.open("rb") as fh:
            head = fh.read(64)
            if ext == ".pdf":
                if not head.startswith(b"%PDF-"):
                    return FileCheck(False, kind, "not a PDF (no %PDF header)", size)
                fh.seek(max(0, size - 2048))
                if b"%%EOF" not in fh.read():
                    return FileCheck(False, kind, "the PDF is incomplete (no %%EOF marker)", size)
                return FileCheck(True, kind, "", size)
        if ext in _MAGIC:
            ok = any(head.startswith(m) for m in _MAGIC[ext])
            return FileCheck(ok, kind, "" if ok else f"the bytes don't look like a {ext} file", size)
        if ext in (".webp", ".wav"):
            want = b"WEBP" if ext == ".webp" else b"WAVE"
            ok = head[:4] == b"RIFF" and head[8:12] == want
            return FileCheck(ok, kind, "" if ok else f"the bytes don't look like a {ext} file", size)
        if ext in (".mp4", ".mov", ".m4a"):
            ok = head[4:8] in (b"ftyp", b"moov", b"wide", b"mdat", b"free")
            return FileCheck(ok, kind, "" if ok else "the bytes don't look like an MP4/MOV file", size)
        if ext in _TEXT:
            with path.open("rb") as fh:
                raw = fh.read(2_000_000)
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
                    return FileCheck(True, kind, "", size)
                if len(raw) == 2_000_000:  # cut mid-character at the read limit
                    return FileCheck(True, kind, "", size)
                return FileCheck(False, kind, "the text can't be decoded", size)
            if ext == ".json" and size < 2_000_000:
                try:
                    json.loads(text)
                except ValueError as exc:
                    return FileCheck(False, kind, f"invalid JSON ({getattr(exc, 'msg', exc)})", size)
            return FileCheck(True, kind, "", size)
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
        return FileCheck(False, kind, f"can't open it ({exc.__class__.__name__})", size)
    return FileCheck(True, kind, "", size)  # unknown type: exists and is non-empty


@dataclass
class Ledger:
    """What tools really did during one run."""

    files: dict[str, dict[str, Any]] = field(default_factory=dict)  # workspace-relative path -> record
    ok_tools: dict[str, int] = field(default_factory=dict)  # tool -> successful calls
    failed: list[dict[str, Any]] = field(default_factory=list)  # every failed call, in order

    def success(self, tool: str, step: int) -> None:
        self.ok_tools[tool] = self.ok_tools.get(tool, 0) + 1
        for f in self.failed:  # a later success with the same tool resolves its earlier failures
            if f["tool"] == tool:
                f["resolved"] = True

    def failure(self, tool: str, step: int, error: str, path: str = "") -> None:
        self.failed.append({"tool": tool, "step": step, "error": " ".join(str(error).split())[:300],
                            "path": path, "resolved": False})

    def add_file(self, rel: str, tool: str, step: int, check: FileCheck) -> None:
        self.files[rel] = {"path": rel, "name": Path(rel).name, "tool": tool, "step": step, **check.as_dict(),
                           "bytes": check.bytes}

    def by_name(self, name: str) -> list[dict[str, Any]]:
        n = name.replace("\\", "/").strip().lstrip("./").lower()
        base = n.rsplit("/", 1)[-1]
        exact = [f for p, f in self.files.items() if p.lower() == n]
        return exact or [f for f in self.files.values() if f["name"].lower() == base]

    def unresolved(self) -> list[dict[str, Any]]:
        return [f for f in self.failed if not f["resolved"]]


# --- reading the final answer -------------------------------------------------------------------
_EXT_RE = "|".join(re.escape(e[1:]) for e in KNOWN_EXT)
_Q = "`\"'\u201c\u201d\u2018\u2019*"
_QUOTED = re.compile("[" + _Q + "]+([^" + _Q + r"\n]{1,160}?\.(?:" + _EXT_RE + "))[" + _Q + "]+", re.I)
_BARE = re.compile(r"(?:^|(?<=[\s(\[:=>]))((?:[\w~./\\-]+ ){0,6}?[\w~./\\()-]*[\w)]\.(?:" + _EXT_RE + r"))(?=$|[\s,;:.!?)\]])",
                   re.I)
_CLAIM = re.compile(r"\b(?:creat|sav|wr[io]t|generat|made|export|convert|built|produc|render|stor|ready|done|"
                    r"finish|complet|attach|here is|here's|output|result|file|deck|document|report|spreadsheet)", re.I)
_HYPO = re.compile(r"\b(?:could|would|can|should|might|if you|want me|shall i|do you want|you can|try to|"
                   r"will be|i'll|i will|not (?:been )?(?:created|saved)|failed|couldn't|could not|unable|wasn't|was not)\b",
                   re.I)
_DONE_WORDS = re.compile(r"\b(?:checked|validated|verified|linted|reviewed)\b", re.I)
_CONVERTED = re.compile(r"\bconverted\b[^.\n]{0,40}?\bto\s+(pdf|docx|xlsx|pptx|png|html|csv|md|txt)\b", re.I)
_FAIL_WORDS = re.compile(r"\b(?:fail(?:ed|ure)?|error|couldn't|could not|unable|not (?:been )?created|did not|didn't|denied|blocked|tried|"
                         r"no such file|wasn't|was not)\b", re.I)


_DOMAIN = re.compile(r"^[\w-]+(?:\.[\w-]+)*\.(?:com|org|net|io|dev|ai|app|co|uk|gov|edu)/", re.I)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z*\-#>])|\n+", text or "") if s.strip()]


def claimed_files(text: str) -> list[tuple[str, list[str]]]:
    """(display name, candidate names) for files the answer says exist. Hypothetical mentions are skipped."""
    out: list[tuple[str, list[str]]] = []
    seen: set[str] = set()
    for sent in _sentences(text):
        if not _CLAIM.search(sent) or _HYPO.search(sent):
            continue
        found: list[tuple[str, list[str]]] = []
        for m in _QUOTED.finditer(sent):
            name = m.group(1).strip()
            found.append((name, [name]))
        if not found:
            for m in _BARE.finditer(sent):
                words = m.group(1).strip().split(" ")
                cands = [" ".join(words[i:]) for i in range(len(words))]
                after_label = sent[:m.start(1)].rstrip().endswith(":")
                shown = cands[0] if len(words) == 1 or (after_label and len(words) <= 5) else cands[-1]
                found.append((shown, cands))
        for shown, cands in found:
            key = shown.lower()
            if key not in seen and not key.startswith(("http:", "https:", "www.")) and "://" not in key \
                    and not _DOMAIN.match(key):
                seen.add(key)
                out.append((shown, cands))
    return out


@dataclass
class Verdict:
    problems: list[str] = field(default_factory=list)  # plain-language, one per unverified claim
    missing: list[str] = field(default_factory=list)  # claimed files that are not real
    tools: list[str] = field(default_factory=list)  # claimed tool actions that did not succeed
    hints: list[str] = field(default_factory=list)  # what the model should do to fix it

    @property
    def ok(self) -> bool:
        return not self.problems

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "problems": self.problems, "missing": self.missing, "tools": self.tools}


def _last_error(ledger: Ledger, tool: str) -> str:
    errs = [f["error"] for f in ledger.failed if f["tool"] == tool]
    return errs[-1] if errs else ""


def check_answer(text: str, ledger: Ledger, *, tool_names: set[str] | list[str], resolve: Any = None,
                 artifact_dir: str = "") -> Verdict:
    """Find claims in ``text`` that no successful tool result backs up.

    ``resolve(name) -> Path | None`` maps a workspace-relative name to a real path (None when it is
    outside the workspace or off limits)."""
    names = set(tool_names)
    v = Verdict()
    for shown, cands in claimed_files(text):
        rec = next((r for c in cands for r in ledger.by_name(c)), None)
        if rec is not None:
            if not rec.get("verified"):
                v.missing.append(shown)
                v.problems.append(f"'{shown}' was made but it does not open: {rec.get('problem') or 'unknown problem'}.")
            continue
        real = None
        if resolve is not None:
            for c in cands:
                try:
                    p = resolve(c)
                except Exception:
                    p = None
                if p is not None and p.is_file():
                    real = p
                    break
        if real is not None and verify_file(real).ok:
            continue  # an existing file (for example the user's upload) - mentioning it is fine
        ext = Path(shown).suffix.lower()
        err = next((f["error"] for f in reversed(ledger.failed)
                    if f.get("path") and Path(f["path"]).name.lower() == Path(shown).name.lower()), "")
        v.missing.append(shown)
        v.problems.append(f"'{shown}' does not exist: no tool created it" + (f" (error: {err})" if err else "") + ".")
        maker = CREATOR.get(ext)
        if maker and maker in names:
            where = f"{artifact_dir}/{Path(shown).name}" if artifact_dir else Path(shown).name
            v.hints.append(f"Create it first with {maker} (path='{where}'), then use exactly the path that tool reports.")
    low = (text or "").lower()
    sents = _sentences(text)
    for name in sorted(names, key=len, reverse=True):
        if "_" not in name or not re.search(r"(?<![\w])" + re.escape(name.lower()) + r"(?![\w])", low):
            continue
        sent = next((s for s in sents if name.lower() in s.lower()), "")
        if _FAIL_WORDS.search(sent) or _HYPO.search(sent):
            continue  # the answer already says this failed, or only suggests it
        if ledger.ok_tools.get(name):
            continue
        err = _last_error(ledger, name)
        v.tools.append(name)
        v.problems.append(f"{name} did not succeed" + (f": {err}" if err else " (it was never run)") + ".")
    for m in _CONVERTED.finditer(text or ""):
        sent = next((s for s in sents if m.group(0) in s), "")
        if _HYPO.search(sent) or _FAIL_WORDS.search(sent):
            continue
        ext = "." + m.group(1).lower()
        if any(f["verified"] and f["path"].lower().endswith(ext) for f in ledger.files.values()):
            continue
        if "office_convert" in v.tools:
            continue  # already reported
        v.problems.append(f"No {ext[1:].upper()} file was produced, so the conversion to {ext[1:].upper()} did not happen.")
        if "office_convert" in names:
            v.hints.append("Use office_convert on a file that exists (the path a create tool reported).")
    if _DONE_WORDS.search(text or "") and ledger.failed and not ledger.ok_tools and not _FAIL_WORDS.search(text or ""):
        v.problems.append("Every tool call in this task failed, so nothing was checked or verified.")
    return v


def annotate(text: str, verdict: Verdict, ledger: Ledger) -> str:
    """Mark unverified claims and add the real errors. The model's words are kept, never shown as fact."""
    if verdict.ok:
        return text
    keys = [m.lower() for m in verdict.missing] + [t.lower() for t in verdict.tools]
    if any("conversion" in p for p in verdict.problems):
        keys.append("convert")
    marked = []
    for line in (text or "").split("\n"):
        if line.strip() and any(k in line.lower() for k in keys):
            line = line.rstrip() + " \u26a0\ufe0f *(unverified)*"
        marked.append(line)
    head = ["> \u26a0\ufe0f **Not verified.** Mewlith checked the tool results. Parts of this answer are not true:"]
    head += [f"> - {p}" for p in verdict.problems[:8]]
    errs = ledger.unresolved()[:5]
    if errs:
        head += ["> ", "> Real errors from this task:"]
        head += [f"> - {f['tool']} (step {f['step']}): {f['error']}" for f in errs]
    head += ["> ", "> Anything marked *(unverified)* below was not confirmed by a tool. Try again, or pick another AI."]
    return "\n".join(head) + "\n\n" + "\n".join(marked)


def retry_prompt(verdict: Verdict, ledger: Ledger) -> str:
    """The corrective message sent back to the model when its answer claims work no tool did."""
    lines = ["STOP: your answer is not true. Mewlith checked the tool results:"]
    lines += [f"- {p}" for p in verdict.problems[:8]]
    made = [f"{f['path']} ({'opens' if f['verified'] else f['problem']})" for f in ledger.files.values()][:10]
    lines.append("Files that really exist from this task: " + (", ".join(made) if made else "none") + ".")
    if verdict.hints:
        lines += ["What to do:"] + [f"- {h}" for h in dict.fromkeys(verdict.hints)]
    lines.append("Fix it now with real tool calls. If it still fails, give an honest final answer that says what "
                 "failed and quotes the real error. Never claim a file or a step that a tool result did not confirm.")
    return "\n".join(lines)
