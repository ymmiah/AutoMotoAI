"""Director mode, phase 1: the CPU-only finishing helpers of the bundled ``mewlith-director`` skill.

One instruction to a finished video is the skill's job (``load_skill("mewlith-director")``). This
module runs the parts that need no AI model and no GPU: check a shot list, make the project
folders, assemble shots, match colour and build looks, mix and normalise audio, burn captions,
add the person's own brand mark, label AI-generated media, keep the voice-consent register and run
QC. It also covers the "never lock the user in" route: a copyable prompt pack plus free-first provider
options for anything that cannot be made locally, and an import step that checks and conforms the file
the person made elsewhere (no provider is ever contacted from here and no key is handled).

Safety, in one place:

* The helpers are the skill's own scripts, always from the **bundled** copy. A user override of
  the skill in ``~/.mewlith/skills`` changes the text the agent reads, never the code that runs.
* Every path goes through ``sandbox.resolve``. URLs and option-looking values are refused, so
  ffmpeg only ever sees local files. No network calls, no model downloads.
* The child process gets ``sandbox.clean_env()`` (no tokens or keys), runs in the working root,
  has a timeout and is killed with its children when it overruns.
* Writing tools never overwrite an input file. Voice cloning itself is not here: phase 1 only
  registers, checks and logs consent (``consent_gate.py``), and a refusal is returned as a refusal.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from mewlith import apps, sandbox, skills

SKILL = "mewlith-director"
ROOT = skills.BUNDLED / SKILL
SCRIPTS = ROOT / "scripts"
TEMPLATES = ROOT / "templates"
LOOKS = ("identity", "neutral-s-curve", "teal-orange", "warm-documentary", "cool-tech", "mewlith-brand",
         "clean-commercial")
DATA = ROOT / "data"
CORNERS = ("tl", "tr", "bl", "br", "tc", "bc", "c")
_LANG = re.compile(r"^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8}){0,3}$")
_SHOT = re.compile(r"^S[0-9]{2,3}-[0-9]{2,3}$")
KINDS = ("video", "image", "voice", "music", "sfx")
PLANS = ("free", "paid", "local", "other")
REFUSED = 3  # consent_gate.py exit code: never clone this voice
DEFAULT_TIMEOUT = 1200
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
_URL = re.compile(r"^[a-z][a-z0-9+.-]*:(?://|[^\\/])", re.I)  # http://, file:, pipe:, concat: ... (not C:\)

INSTALL_FFMPEG = ("FFmpeg is not installed (or not on PATH), and Director mode needs it for this step. "
                  "Install the free build, then try again: Windows `winget install Gyan.FFmpeg`, "
                  "macOS `brew install ffmpeg`, Linux `sudo apt install ffmpeg`. "
                  "Shot-list checks and the consent register work without it.")
INSTALL_NUMPY = ("This step needs the free numpy package for colour maths. Install it into Mewlith's Python "
                 "(`pip install numpy`, or `pip install \"mewlith[director]\"`), then try again.")


class DirectorError(Exception):
    """A request Director mode refuses or cannot do; the message says what to change."""


# -- bundled data -------------------------------------------------------------------------
def _presets_data() -> dict[str, Any]:
    import json
    return json.loads((DATA / "presets.json").read_text(encoding="utf-8"))


def loudness_presets() -> tuple[str, ...]:
    d = _presets_data()
    return tuple(sorted({*d["loudness"], *d["loudness_aliases"]}))


def platforms() -> tuple[str, ...]:
    return tuple(sorted(_presets_data()["platforms"]))


def _lang(value: str) -> str:
    v = str(value or "").strip()
    if not _LANG.fullmatch(v):
        raise DirectorError("lang: a language code such as ar, bn, hi, th, ur, zh-Hans, zh-Hant, ja, ko")
    return v


def _text_ok(value: str, what: str, limit: int) -> str:
    v = str(value or "").strip()
    if not v or len(v) > limit or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise DirectorError(f"{what}: 1 to {limit} characters, no control characters (any language or script is fine)")
    return v


# -- environment ------------------------------------------------------------------------
def ffmpeg_path() -> str | None:
    return apps.detect().get("ffmpeg")


def ffprobe_path() -> str | None:
    return apps.detect().get("ffprobe")


def has_numpy() -> bool:
    return importlib.util.find_spec("numpy") is not None


def status() -> dict[str, Any]:
    """What this computer has for Director mode. Reads only."""
    skill = skills.discover().get(SKILL)
    scripts = sorted(p.name for p in SCRIPTS.glob("*.py")) if SCRIPTS.is_dir() else []
    ff, fp = ffmpeg_path(), ffprobe_path()
    return {
        "skill": SKILL, "skill_found": skill is not None,
        "skill_override": bool(skill and not skill.bundled),
        "sections": skill.sections() if skill else [],
        "scripts": scripts,
        "ffmpeg": ff, "ffprobe": fp, "numpy": has_numpy(),
        "ready": {
            "validate_shotlist": True, "init_project": True, "consent": True,
            "assemble": bool(ff and fp), "mix_audio": bool(ff and fp), "loudnorm": bool(ff and fp),
            "burn_captions": bool(ff and fp), "brand_mark": bool(ff and fp), "qc": bool(ff and fp),
            "make_luts": has_numpy(), "colour_match": bool(ff and fp and has_numpy()),
        },
        "looks": list(LOOKS),
        "network": "none - local files only, no model downloads",
        "help": None if (ff and fp) else INSTALL_FFMPEG,
    }


def _need_ffmpeg() -> None:
    if not (ffmpeg_path() and ffprobe_path()):
        raise DirectorError(INSTALL_FFMPEG)


def _need_numpy() -> None:
    if not has_numpy():
        raise DirectorError(INSTALL_NUMPY)


# -- paths ------------------------------------------------------------------------------
def path(raw: str, *, must_exist: bool = False, outside: bool = False, kind: str = "file") -> Path:
    """Map a model-supplied path into the workspace (or an allowed folder when ``outside``)."""
    text = str(raw or "").strip()
    if not text:
        raise DirectorError(f"a {kind} path is required")
    if "\x00" in text or len(text) > 1000:
        raise DirectorError("bad path")
    if _URL.match(text):
        raise DirectorError(f"'{text[:60]}' is a URL: Director mode works on local files only")
    if text.startswith("-"):
        raise DirectorError(f"'{text[:60]}' is not a file path")
    try:
        p = sandbox.resolve(text, allow_outside=outside)
    except sandbox.SandboxError as exc:
        raise DirectorError(str(exc)) from None
    if must_exist and not p.exists():
        raise DirectorError(f"{kind} not found: {text}")
    if must_exist and kind == "folder" and not p.is_dir():
        raise DirectorError(f"not a folder: {text}")
    return p


def _output(raw: str, *inputs: Path, kind: str = "output file") -> Path:
    out = path(raw, outside=True, kind=kind)
    for src in inputs:
        if src and out == src.resolve():
            raise DirectorError("the output would overwrite an input; choose a new file name")
    if out.is_dir():
        raise DirectorError(f"{raw} is a folder; give a file name")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


# -- running a bundled script -------------------------------------------------------------
def _env() -> dict[str, str]:
    env = sandbox.clean_env()
    extra = [str(Path(p).parent) for p in (ffmpeg_path(), ffprobe_path()) if p]
    if extra:  # the scripts call ffmpeg/ffprobe by name; use the same binaries apps.py found
        env["PATH"] = os.pathsep.join(dict.fromkeys([*extra, env.get("PATH", "")]))
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _timeout(value: int | None) -> int:
    try:
        return max(10, min(3600, int(value or DEFAULT_TIMEOUT)))
    except (TypeError, ValueError):
        return DEFAULT_TIMEOUT


def run(script: str, args: list[str], *, timeout: int | None = None) -> tuple[int | None, str]:
    """Run ``scripts/<script>`` from the bundled skill with this Python. Returns (exit code, output)."""
    target = (SCRIPTS / script).resolve()
    if target.parent != SCRIPTS.resolve() or not target.is_file() or target.suffix != ".py":
        raise DirectorError(f"unknown Director helper: {script}")
    argv = [sys.executable, str(target), *[str(a) for a in args]]
    kw: dict[str, Any] = {}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kw["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, cwd=str(sandbox.root()), env=_env(), stdin=subprocess.DEVNULL,  # nosec B603 - fixed bundled script, no shell
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                errors="replace", **kw)
    except OSError as exc:
        raise DirectorError(f"cannot start the Director helper: {exc}") from None
    limit = _timeout(timeout)
    try:
        out, err = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        sandbox._kill_tree(proc)
        return None, f"timed out after {limit}s - stopped. Try a shorter piece or a longer timeout."
    text = ((out or "") + ("\n" + err if err else "")).strip()
    root = str(sandbox.root().resolve())
    text = text.replace(root + os.sep, "").replace(root, ".")
    if len(text) > sandbox.MAX_OUTPUT:
        text = "[…truncated…]\n" + text[-sandbox.MAX_OUTPUT:]
    return proc.returncode, text or "(no output)"


def _done(code: int | None, text: str, what: str) -> str:
    if code != 0:
        raise DirectorError(f"{what} failed (exit {code}):\n{text[-3000:]}")
    return text


def _rel(p: Path) -> str:
    return sandbox.rel(p)


def _carry_timeline(src: Path, dst: Path) -> None:
    """Loudness, captions and the mark keep timing, so the shot timeline follows the new file (QC needs it)."""
    side = Path(str(src) + ".timeline.json")
    if side.is_file() and dst.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
        Path(str(dst) + ".timeline.json").write_bytes(side.read_bytes())


# -- read-only --------------------------------------------------------------------------
def validate_shotlist(shotlist: str, style_bible: str = "", max_seconds: float = 0) -> str:
    sl = path(shotlist, must_exist=True, kind="shot list")
    args = [str(sl)]
    if style_bible:
        args += ["--style-bible", str(path(style_bible, must_exist=True, kind="style bible"))]
    if max_seconds and float(max_seconds) > 0:
        args += ["--max-seconds", str(float(max_seconds))]
    code, text = run("validate_shotlist.py", args, timeout=60)
    if code in (0, 1):
        return ("VALID\n" if code == 0 else "INVALID - fix these and check again:\n") + text
    raise DirectorError(text)


def _consent(cmd: str, project: str, extra: list[str], *, outside: bool) -> tuple[int | None, str]:
    proj = path(project, must_exist=True, outside=outside, kind="folder")
    return run("consent_gate.py", [cmd, "--project", str(proj), *extra], timeout=60)


def consent_check(project: str, speaker: str, reference_audio: str) -> str:
    """ALLOWED or REFUSED for cloning ``speaker`` from ``reference_audio``. Never writes."""
    ref = path(reference_audio, must_exist=True, kind="reference audio")
    code, text = _consent("check", project, ["--speaker", _speaker(speaker), "--reference-audio", str(ref)],
                          outside=False)
    if code == 0:
        return text
    if code == REFUSED:
        return text + "\nREFUSED: do not clone this voice."
    raise DirectorError(text)


def consent_verify(project: str) -> str:
    code, text = _consent("verify", project, [], outside=False)
    if code in (0, 1):
        return text
    raise DirectorError(text)


def _speaker(name: str) -> str:
    s = re.sub(r"\s+", " ", str(name or "")).strip()
    if not s or len(s) > 80 or s.startswith("-"):
        raise DirectorError("speaker must be a name (up to 80 characters)")
    return s


# -- writes (approval-gated by the registry) ---------------------------------------------
def init_project(name: str, root: str = ".", mark_text: str = "", mark_logo: str = "", mark_position: str = "",
                 mark_opacity: float | None = None) -> str:
    """Create the project folders. The brand mark is the person's own and off unless mark_text/mark_logo is given."""
    if not _NAME.fullmatch(str(name or "")) or ".." in name:
        raise DirectorError("project name: letters, digits, _ . - only (no spaces), up to 80 characters")
    base = path(root or ".", outside=True, kind="folder")
    base.mkdir(parents=True, exist_ok=True)
    args = [name, "--root", str(base)]
    if mark_text:
        args += ["--mark-text", _text_ok(mark_text, "mark text", 60)]
    if mark_logo:
        args += ["--mark-logo", str(path(mark_logo, must_exist=True, outside=True, kind="logo"))]
    if mark_position:
        if mark_position not in CORNERS:
            raise DirectorError(f"mark position must be one of {', '.join(CORNERS)}")
        args += ["--mark-position", mark_position]
    if mark_opacity is not None:
        if not 0 <= float(mark_opacity) <= 1:
            raise DirectorError("mark opacity: a number from 0 to 1")
        args += ["--mark-opacity", str(float(mark_opacity))]
    text = _done(*run("init_project.py", args, timeout=60), "init project")
    proj = base / name
    copied = []
    for src, rel in (("example_shotlist.json", "script/shotlist.example.json"),
                     ("example_style_bible.json", "script/style_bible.example.json"),
                     ("consent_statement.md", "consent/CONSENT_STATEMENT_TEMPLATE.md")):
        dst = proj / rel
        if not dst.exists() and (TEMPLATES / src).is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((TEMPLATES / src).read_bytes())
            copied.append(rel)
    return text + (f"\nStarter files: {', '.join(copied)}" if copied else "")


def assemble(shotlist: str, clips_dir: str, out: str, audio: str = "", crf: int = 18,
             timeout: int | None = None) -> str:
    _need_ffmpeg()
    sl = path(shotlist, must_exist=True, outside=True, kind="shot list")
    clips = path(clips_dir, must_exist=True, outside=True, kind="folder")
    args = [str(sl), "--clips-dir", str(clips)]
    ins = [sl]
    if audio:
        a = path(audio, must_exist=True, outside=True, kind="audio")
        args += ["--audio", str(a)]
        ins.append(a)
    dst = _output(out, *ins)
    args += ["--out", str(dst), "--crf", str(max(0, min(40, int(crf))))]
    text = _done(*run("assemble.py", args, timeout=timeout), "assemble")
    return text + f"\nVideo: {_rel(dst)}\nTimeline: {_rel(dst)}.timeline.json"


def colour_match(ref: str, clips: list[str], outdir: str, apply: bool = True, strength: float = 0.0,
                 keep_luma: bool = False, timeout: int | None = None) -> str:
    _need_ffmpeg()
    _need_numpy()
    r = path(ref, must_exist=True, outside=True, kind="reference clip")
    if not clips or not isinstance(clips, list) or len(clips) > 200:
        raise DirectorError("clips must be a list of 1-200 video files")
    cs = [path(c, must_exist=True, outside=True, kind="clip") for c in clips]
    od = path(outdir, outside=True, kind="folder")
    od.mkdir(parents=True, exist_ok=True)
    args = ["--ref", str(r), "--clips", *map(str, cs), "--outdir", str(od)]
    if apply:
        args.append("--apply")
    if strength and 0 < float(strength) <= 1:
        args += ["--strength", str(float(strength))]
    if keep_luma:
        args.append("--keep-luma")
    return _done(*run("colour_match.py", args, timeout=timeout), "colour match") + f"\nReport: {_rel(od)}/report.json"


def make_luts(outdir: str, look: str = "all", strength: float = 0.0) -> str:
    _need_numpy()
    look = (look or "all").strip().lower()
    if look != "all" and look not in LOOKS:
        raise DirectorError(f"unknown look '{look}'. Looks: all, {', '.join(LOOKS)}")
    od = path(outdir, outside=True, kind="folder")
    od.mkdir(parents=True, exist_ok=True)
    args = ["--out", str(od), "--look", look]
    if strength and 0 < float(strength) <= 1:
        args += ["--strength", str(float(strength))]
    return _done(*run("make_luts.py", args, timeout=120), "make LUTs")


def mix_audio(shotlist: str, timeline: str, audio_dir: str, out: str, music: str = "", stems: str = "",
              timeout: int | None = None) -> str:
    _need_ffmpeg()
    sl = path(shotlist, must_exist=True, outside=True, kind="shot list")
    tl = path(timeline, must_exist=True, outside=True, kind="timeline")
    ad = path(audio_dir, must_exist=True, outside=True, kind="folder")
    args = ["--shotlist", str(sl), "--timeline", str(tl), "--audio-dir", str(ad)]
    ins = [sl, tl]
    if music:
        m = path(music, must_exist=True, outside=True, kind="music")
        args += ["--music", str(m)]
        ins.append(m)
    dst = _output(out, *ins)
    args += ["--out", str(dst)]
    if stems:
        sd = path(stems, outside=True, kind="folder")
        sd.mkdir(parents=True, exist_ok=True)
        args += ["--stems", str(sd)]
    return _done(*run("mix_audio.py", args, timeout=timeout), "mix audio") + f"\nMix: {_rel(dst)}"


def loudnorm(src: str, dst: str, preset: str = "social", timeout: int | None = None, platform: str = "") -> str:
    """Two-pass loudness. `platform` (youtube, tiktok, broadcast_eu ...) picks that platform's preset."""
    _need_ffmpeg()
    sel = ["--preset", preset]
    if platform:
        if platform not in platforms():
            raise DirectorError(f"platform must be one of {', '.join(platforms())}")
        sel = ["--platform", platform]
    elif preset not in loudness_presets():
        raise DirectorError(f"preset must be one of {', '.join(loudness_presets())}")
    s = path(src, must_exist=True, outside=True, kind="input")
    d = _output(dst, s)
    text = _done(*run("loudnorm_2pass.py", [str(s), str(d), *sel], timeout=timeout), "loudness")
    _carry_timeline(s, d)
    return text


def burn_captions(video: str, captions: str, out: str, lang: str = "", font_family: str = "",
                  grab: float = -1, timeout: int | None = None) -> str:
    _need_ffmpeg()
    v = path(video, must_exist=True, outside=True, kind="video")
    c = path(captions, must_exist=True, outside=True, kind="captions")
    if c.suffix.lower() not in (".srt", ".vtt"):
        raise DirectorError("captions must be an .srt or .vtt file")
    d = _output(out, v, c)
    args = [str(v), str(c), str(d)]
    if lang:
        args += ["--lang", _lang(lang)]
    if font_family:
        if not re.fullmatch(r"[\w .+-]{1,60}", font_family):
            raise DirectorError("font_family: a font name such as Noto Sans Bengali")
        args += ["--font-family", font_family]
    if grab is not None and float(grab) >= 0:
        args += ["--grab", str(float(grab))]
    code, text = run("burn_captions.py", args, timeout=timeout)
    if code == 4:
        raise DirectorError("No installed font covers these characters, so nothing was burnt in (no tofu boxes). "
                            "Install the free Noto font named below and try again.\n" + text[-1500:])
    text = _done(code, text, "captions")
    _carry_timeline(v, d)
    return text


def brand_mark(src: str, dst: str, text: str = "", corner: str = "", logo: str = "", config: str = "",
               opacity: float | None = None, scale: float | None = None, lang: str = "") -> str:
    """Add the person's own mark (text in any script and/or a PNG logo). Nothing is added unless one is configured."""
    _need_ffmpeg()
    s = path(src, must_exist=True, outside=True, kind="video")
    d = _output(dst, s)
    args = [str(s), str(d)]
    if config:
        args += ["--config", str(path(config, must_exist=True, outside=True, kind="brand config"))]
    if text:
        args += ["--text", _text_ok(text, "mark text", 60)]
    if logo:
        args += ["--logo", str(path(logo, must_exist=True, outside=True, kind="logo"))]
    if corner:
        if corner not in CORNERS:
            raise DirectorError(f"corner must be one of {', '.join(CORNERS)}")
        args += ["--position", corner]
    if opacity is not None:
        if not 0 <= float(opacity) <= 1:
            raise DirectorError("opacity: a number from 0 to 1")
        args += ["--opacity", str(float(opacity))]
    if scale is not None:
        if not 0.01 <= float(scale) <= 0.5:
            raise DirectorError("scale: a number from 0.01 to 0.5")
        args += ["--scale", str(float(scale))]
    if lang:
        args += ["--lang", _lang(lang)]
    out = _done(*run("brand_mark.py", args, timeout=900), "brand mark")
    if out.startswith("SKIPPED"):
        return out  # no mark configured: nothing was written, and that is the right result
    _carry_timeline(s, d)
    return out


def ai_label(src: str, dst: str, visible: str = "none", seconds: float = 3.0, text: str = "", lang: str = "",
             position: str = "", detail: str = "", credits: str = "") -> str:
    """Label the video as AI-generated: metadata always, an on-screen label with visible=start|always."""
    _need_ffmpeg()
    if visible not in ("none", "start", "always"):
        raise DirectorError("visible must be none, start or always")
    s = path(src, must_exist=True, outside=True, kind="video")
    d = _output(dst, s)
    args = [str(s), str(d), "--visible", visible, "--seconds", str(max(2.0, min(30.0, float(seconds))))]
    if text:
        args += ["--text", _text_ok(text, "label text", 60)]
    if lang:
        args += ["--lang", _lang(lang)]
    if position:
        if position not in ("bl", "tl", "br", "tr", "bc", "tc"):
            raise DirectorError("position must be bl, tl, br, tr, bc or tc")
        args += ["--position", position]
    if detail:
        args += ["--detail", _text_ok(detail, "detail", 200)]
    if credits:
        args += ["--credits", str(path(credits, outside=True, kind="credits file"))]
    out = _done(*run("ai_label.py", args, timeout=900), "AI label")
    _carry_timeline(s, d)
    return out


def presets(platform: str = "") -> str:
    """Loudness standards and platform presets (aspect, loudness, source tags). No ffmpeg needed."""
    if platform:
        key = str(platform).strip().lower().replace(" ", "_").replace("-", "_")
        if not re.fullmatch(r"[a-z0-9_]{1,40}", key):
            raise DirectorError("platform: a name such as youtube, tiktok, bilibili, broadcast_eu")
        return _done(*run("presets.py", ["show", key], timeout=30), "presets")
    return _done(*run("presets.py", ["list"], timeout=30), "presets")


def tts_voices(lang: str) -> str:
    """Which commercially usable open voice covers a language (or the honest 'none' answer). No ffmpeg needed."""
    return _done(*run("tts_voices.py", [_lang(lang)], timeout=30), "voice coverage")


def prompt_pack(shotlist: str, shot: str, kind: str = "video", style_bible: str = "", project_dir: str = "") -> str:
    """A copyable prompt pack for one shot plus free-first provider options. Read-only; no network."""
    if kind not in KINDS:
        raise DirectorError(f"kind must be one of {', '.join(KINDS)}")
    if not _SHOT.fullmatch(str(shot or "")):
        raise DirectorError("shot: an id such as S01-01")
    args = [str(path(shotlist, must_exist=True, outside=True, kind="shot list")), "--shot", shot, "--kind", kind]
    if style_bible:
        args += ["--style-bible", str(path(style_bible, must_exist=True, outside=True, kind="style bible"))]
    if project_dir:
        args += ["--project-dir", _text_ok(project_dir, "project folder", 200)]
    return _done(*run("prompt_pack.py", args, timeout=60), "prompt pack")


def import_asset(project: str, shot: str, file: str, kind: str, provider: str = "unknown", plan: str = "other",
                 ai_generated: bool = True, shotlist: str = "script/shotlist.json", sfx_index: int = 1,
                 music_id: str = "M1", dry_run: bool = False, timeout: int | None = None) -> str:
    """Check, conform and register a file made elsewhere: shot list + CREDITS.md updated, original kept."""
    _need_ffmpeg()
    if kind not in KINDS:
        raise DirectorError(f"kind must be one of {', '.join(KINDS)}")
    if plan not in PLANS:
        raise DirectorError(f"plan must be one of {', '.join(PLANS)}")
    if not _SHOT.fullmatch(str(shot or "")):
        raise DirectorError("shot: an id such as S01-01")
    rel_sl = str(shotlist or "script/shotlist.json").replace("\\", "/")
    if rel_sl.startswith("/") or ".." in rel_sl.split("/") or re.match(r"^[A-Za-z]:", rel_sl):
        raise DirectorError("shotlist: a path inside the project folder, such as script/shotlist.json")
    proj = path(project, must_exist=True, outside=True, kind="folder")
    f = path(file, must_exist=True, outside=True, kind="file to import")
    args = [str(proj), "--shot", shot, "--file", str(f), "--kind", kind, "--provider", _text_ok(provider or "unknown", "provider", 60),
            "--plan", plan, "--ai-generated", "yes" if ai_generated else "no", "--shotlist", rel_sl,
            "--sfx-index", str(int(sfx_index)), "--music-id", str(music_id)]
    if dry_run:
        args.append("--dry-run")
    return _done(*run("import_asset.py", args, timeout=timeout), "import")


def qc(video: str, shotlist: str = "", contact_sheet: bool = True, timeout: int | None = None,
       timeline: str = "") -> str:
    """Automated QC. Writes <video>.qc.json/.qc.md (and a contact sheet). A FAIL is a result, not an error."""
    _need_ffmpeg()
    v = path(video, must_exist=True, outside=True, kind="video")
    args = [str(v)]
    if shotlist:
        args += ["--shotlist", str(path(shotlist, must_exist=True, outside=True, kind="shot list"))]
    if timeline:
        args += ["--timeline", str(path(timeline, must_exist=True, outside=True, kind="timeline"))]
    if contact_sheet:
        args.append("--contact-sheet")
    code, text = run("qc_check.py", args, timeout=timeout)
    if code in (0, 1):
        return ("QC PASS" if code == 0 else "QC FAIL - fix and run again before delivering") + "\n" + text
    raise DirectorError(text)


def consent_register(project: str, speaker: str, relationship: str, statement_audio: str, reference_audio: str,
                     scope: str, expires: str = "", statement_text: str = "") -> str:
    if relationship not in ("self", "consenting-person"):
        raise DirectorError("relationship must be 'self' (your own voice) or 'consenting-person'")
    scope = re.sub(r"\s+", " ", scope or "").strip()
    if not scope or len(scope) > 300:
        raise DirectorError("scope: say what the cloned voice may be used for (up to 300 characters)")
    if expires and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
        raise DirectorError("expires must be YYYY-MM-DD")
    sa = path(statement_audio, must_exist=True, outside=True, kind="consent statement recording")
    ra = path(reference_audio, must_exist=True, outside=True, kind="reference voice recording")
    extra = ["--speaker", _speaker(speaker), "--relationship", relationship, "--statement-audio", str(sa),
             "--reference-audio", str(ra), "--scope", scope]
    if expires:
        extra += ["--expires", expires]
    if statement_text:
        extra += ["--statement-text", str(statement_text)[:1000]]
    code, text = _consent("register", project, extra, outside=True)
    if code == REFUSED:
        return text + "\nREFUSED: consent was not registered."
    return _done(code, text, "consent register")


def consent_log_output(project: str, speaker: str, output: str, engine: str, watermarked: bool) -> str:
    if engine not in ("chatterbox", "openvoice"):
        raise DirectorError("engine must be chatterbox or openvoice")
    o = path(output, must_exist=True, outside=True, kind="cloned clip")
    extra = ["--speaker", _speaker(speaker), "--output", str(o), "--engine", engine,
             "--watermarked", "yes" if watermarked else "no"]
    code, text = _consent("log-output", project, extra, outside=True)
    if code == REFUSED:
        return text + "\nREFUSED: not logged. Do not use this clip."
    return _done(code, text, "consent log")
