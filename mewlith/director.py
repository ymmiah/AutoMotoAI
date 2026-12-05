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
import json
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
        "narration_captions": _engines_brief(),
        "network": "none - local files only; the optional narration/caption models download only through "
                   "director_models_download (asks first, pinned SHA-256)",
        "help": None if (ff and fp) else INSTALL_FFMPEG,
    }


def _engines_brief() -> dict[str, Any]:
    """Cheap view (files only, no child process): call director_engines for the full report."""
    from mewlith import director_engines as eng

    try:
        inst = eng.installed()
        rec = eng.recommend()
    except Exception as exc:  # noqa: BLE001 - status must never fail
        return {"error": str(exc)[:200]}
    return {"kokoro_weights": inst["kokoro"]["model"], "kokoro_voices": len(inst["kokoro"]["voices"]),
            "whisper_models": [s for s, ok in inst["whisper"].items() if ok],
            "whisper_pick": rec["whisper"]["size"], "details": "director_engines"}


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


def run(script: str, args: list[str], *, timeout: int | None = None, python: str | None = None,
        extra_env: dict[str, str] | None = None) -> tuple[int | None, str]:
    """Run ``scripts/<script>`` from the bundled skill with this Python (or the engine Python the person set up).
    Returns (exit code, output)."""
    target = (SCRIPTS / script).resolve()
    if target.parent != SCRIPTS.resolve() or not target.is_file() or target.suffix != ".py":
        raise DirectorError(f"unknown Director helper: {script}")
    argv = [python or sys.executable, str(target), *[str(a) for a in args]]
    kw: dict[str, Any] = {}
    if sys.platform == "win32":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    else:
        kw["start_new_session"] = True
    try:
        env = _env()
        env.update(extra_env or {})
        proc = subprocess.Popen(argv, cwd=str(sandbox.root()), env=env, stdin=subprocess.DEVNULL,  # nosec B603 - fixed bundled script, no shell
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


def mix_audio(shotlist: str = "", timeline: str = "", audio_dir: str = "", out: str = "", music: str = "", stems: str = "",
              timeout: int | None = None, narration: str = "", narration_at: float = 0.5, platform: str = "",
              preset: str = "", duck_db: float = 12.0, duck_mode: str = "envelope") -> str:
    """VO (per shot, or one narration file) + SFX + music ducked under speech by exactly duck_db dB;
    optionally straight to a loudness target."""
    _need_ffmpeg()
    if not out:
        raise DirectorError("out: the mix file to write, such as audio/mix.wav")
    args: list[str] = []
    ins: list[Path] = []
    if shotlist or timeline or audio_dir:
        if not (shotlist and timeline and audio_dir):
            raise DirectorError("per-shot audio needs shotlist, timeline and audio_dir together")
        sl = path(shotlist, must_exist=True, outside=True, kind="shot list")
        tl = path(timeline, must_exist=True, outside=True, kind="timeline")
        ad = path(audio_dir, must_exist=True, outside=True, kind="folder")
        args += ["--shotlist", str(sl), "--timeline", str(tl), "--audio-dir", str(ad)]
        ins += [sl, tl]
    if narration:
        n = path(narration, must_exist=True, outside=True, kind="narration")
        args += ["--narration", str(n), "--narration-at", str(max(0.0, min(60.0, float(narration_at or 0))))]
        ins.append(n)
    if not args:
        raise DirectorError("give shotlist + timeline + audio_dir (per-shot voice files) or narration (one voice-over file)")
    if platform and preset:
        raise DirectorError("give platform or preset, not both")
    if platform:
        if platform not in platforms():
            raise DirectorError(f"platform must be one of {', '.join(platforms())}")
        args += ["--platform", platform]
    elif preset:
        if preset not in loudness_presets():
            raise DirectorError(f"preset must be one of {', '.join(loudness_presets())}")
        args += ["--preset", preset]
    if music:
        m = path(music, must_exist=True, outside=True, kind="music")
        args += ["--music", str(m)]
        ins.append(m)
    dst = _output(out, *ins)
    args += ["--out", str(dst)]
    if duck_mode not in ("envelope", "sidechain"):
        raise DirectorError("duck_mode: envelope (exact depth) or sidechain")
    try:
        depth = float(12.0 if duck_db is None else duck_db)
    except (TypeError, ValueError):
        raise DirectorError("duck_db: how far the music dips under speech, 0 to 30 dB") from None
    if not 0 <= depth <= 30:
        raise DirectorError("duck_db: how far the music dips under speech, 0 to 30 dB")
    args += ["--duck-db", f"{depth:g}", "--duck-mode", duck_mode]
    if stems:
        sd = path(stems, outside=True, kind="folder")
        sd.mkdir(parents=True, exist_ok=True)
        args += ["--stems", str(sd)]
    return _done(*run("mix_audio.py", args, timeout=timeout), "mix audio") + f"\nMix: {_rel(dst)}" + (
        f"\nDucking: {_rel(dst)}.ducking.json (speech spans and depth)" if music and duck_mode == "envelope" and depth else "")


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
                  grab: float = -1, timeout: int | None = None, rewrap: bool = False,
                  scale: float = 1.0, style: str = "classic") -> str:
    """Burn captions; the line breaks written in the .srt/.vtt are kept when they fit (rewrap=True wraps every cue)."""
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
    if rewrap:
        args.append("--rewrap")
    if style not in ("classic", "box"):
        raise DirectorError("style: classic or box")
    args += ["--style", style, "--scale", str(max(0.6, min(2.0, float(scale or 1.0))))]
    code, text = run("burn_captions.py", args, timeout=timeout)
    if code == 4:
        raise DirectorError("No installed font covers these characters, so nothing was burnt in (no tofu boxes). "
                            "Install the free Noto font named below and try again.\n" + text[-1500:])
    text = _done(code, text, "captions")
    _carry_timeline(v, d)
    return text


def burn_text(video: str, spec: str, out: str, timeout: int | None = None) -> str:
    """Burn text and titles (a JSON list of items: text, start, end, pos, size, color, style) into a video."""
    _need_ffmpeg()
    v = path(video, must_exist=True, outside=True, kind="video")
    sp = path(spec, must_exist=True, outside=True, kind="text list")
    if sp.suffix.lower() != ".json" or sp.stat().st_size > 512 * 1024:
        raise DirectorError("the text list must be a .json file up to 512 KB")
    d = _output(out, v, sp)
    code, text = run("burn_text.py", [str(v), str(sp), str(d)], timeout=timeout)
    if code == 4:
        raise DirectorError("No installed font covers the characters in your text, so nothing was burnt in (no tofu "
                            "boxes). Install the free Noto font named below and try again.\n" + text[-1500:])
    text = _done(code, text, "text and titles")
    _carry_timeline(v, d)
    return text


def sync_check(timeline: str, shotlist: str, audio_dir: str, srt: str = "", out: str = "",
               timeout: int | None = None) -> dict[str, Any]:
    """The sync gate: voice lines inside their own shots, no overlaps, captions within 120 ms of the voice."""
    _need_ffmpeg()
    tl = path(timeline, must_exist=True, outside=True, kind="timeline")
    sl = path(shotlist, must_exist=True, outside=True, kind="shot list")
    ad = path(audio_dir, must_exist=True, outside=True, kind="folder")
    args = ["--timeline", str(tl), "--shotlist", str(sl), "--audio-dir", str(ad)]
    if srt:
        args += ["--srt", str(path(srt, must_exist=True, outside=True, kind="captions"))]
    if out:
        o = path(out, outside=True, kind="report")
        if o.suffix.lower() != ".json":
            raise DirectorError("the sync report must be a .json file")
        args += ["--out", str(o)]
    code, text = run("sync_check.py", args, timeout=timeout)
    if code not in (0, 3):
        raise DirectorError(f"the sync check failed to run (exit {code}):\n{text[-1500:]}")
    try:
        return json.loads(text[text.index("{"):])
    except ValueError as exc:
        raise DirectorError("the sync check gave no report:\n" + text[-800:]) from exc


def motion_check(clip: str, threshold: float | None = None, timeout: int | None = 300) -> dict[str, Any]:
    """Motion score of a clip with the camera move taken out (motion_check.py): low_motion when below threshold."""
    _need_ffmpeg()
    c = path(clip, must_exist=True, outside=True, kind="clip")
    args = [str(c), "--json"] + (["--threshold", str(float(threshold))] if threshold is not None else [])
    code, text = run("motion_check.py", args, timeout=timeout)
    if code not in (0, 3):
        raise DirectorError(f"the motion check failed (exit {code}):\n{text[-800:]}")
    try:
        return json.loads(text[text.index("{"):])
    except ValueError as exc:
        raise DirectorError("the motion check gave no score:\n" + text[-800:]) from exc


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
       timeline: str = "", captions: str = "", platform: str = "") -> str:
    """Automated QC. Writes <video>.qc.json/.qc.md (and a contact sheet). A FAIL is a result, not an error."""
    _need_ffmpeg()
    v = path(video, must_exist=True, outside=True, kind="video")
    args = [str(v)]
    if captions:
        c = path(captions, must_exist=True, outside=True, kind="captions")
        if c.suffix.lower() not in (".srt", ".vtt"):
            raise DirectorError("captions must be an .srt or .vtt file")
        args += ["--captions", str(c)]
    if platform:
        if platform not in platforms():
            raise DirectorError(f"platform must be one of {', '.join(platforms())}")
        args += ["--platform", platform]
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
    from mewlith import director_engines

    allowed = director_engines.registry().clone_engines()
    if engine not in allowed:
        raise DirectorError("engine must be " + " or ".join(allowed) + " (cloning engines allowed by the licence registry)")
    o = path(output, must_exist=True, outside=True, kind="cloned clip")
    extra = ["--speaker", _speaker(speaker), "--output", str(o), "--engine", engine,
             "--watermarked", "yes" if watermarked else "no"]
    code, text = _consent("log-output", project, extra, outside=True)
    if code == REFUSED:
        return text + "\nREFUSED: not logged. Do not use this clip."
    return _done(code, text, "consent log")


# -- phase 2: narration (Kokoro) and auto-captions (faster-whisper) --------------------------------
NOT_COVERED = 5      # narrate.py: some lines have no local voice for their language/accent (options printed)
NO_ENGINE = 6        # narrate.py / transcribe.py: engine or pinned model files missing (steps printed)
SCRIPT_MISMATCH = 7  # transcribe.py: the speech does not match the script (captions still written)
ENGINE_FAILED = 8    # narrate.py / transcribe.py: the engine started but failed (message printed)
_VOICE_ID = re.compile(r"(?:(?:kokoro|canora|piper|parler):)?[A-Za-z][A-Za-z0-9_.-]{1,40}(?:#\d{1,3})?")
_ENGINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}


def _engine_run(script: str, args: list[str], timeout: int | None) -> tuple[int | None, str]:
    from mewlith import director_engines as eng

    py, _ = eng.engine_python()
    return run(script, ["--models-dir", str(eng.models_root()), *args], timeout=timeout, python=py, extra_env=_ENGINE_ENV)


def _no_engine(text: str) -> str:
    from mewlith import director_engines as eng

    return ("NOT READY - the local engine or its pinned model files are missing, so nothing was made.\n"
            + text[-1200:] + "\n\n" + eng.status_markdown())


def _script_text(text: str, limit: int) -> str:
    """Narration text in any script, line breaks kept, other control characters dropped."""
    body = "".join(c for c in str(text or "").replace("\r\n", "\n") if c == "\n" or (ord(c) >= 32 and ord(c) != 127)).strip()
    if not body or len(body) > limit:
        raise DirectorError(f"text: 1 to {limit} characters (any language or script)")
    return body


def engines() -> str:
    """Engines, downloaded models, the pick for this computer and copyable setup steps. Reads only."""
    from mewlith import director_engines as eng

    return eng.status_markdown()


def models_download(engine: str, size: str = "", voices: list[str] | None = None) -> str:
    from mewlith import director_engines as eng

    if engine == "whisper" and not size:
        size = eng.recommend()["whisper"]["size"]
    if voices is not None and (not isinstance(voices, list) or len(voices) > 60
                               or not all(_VOICE_ID.fullmatch(str(v).strip()) for v in voices)):
        raise DirectorError("voices: a list of stock voice ids such as bf_emma, zofia, ro_RO-mihai-medium "
                            "(director_voices lists them)")
    try:
        job = eng.download(engine, size, [str(v) for v in voices] if voices else None)
    except eng.EngineError as exc:
        raise DirectorError(str(exc)) from None
    total = job.get("total") or 0
    size = job["job"].split(":", 1)[1] if ":" in job["job"] else size
    return (f"{engine}{' ' + size if engine in ('whisper', 'wan', 'flux') else ''}: {job['state']}"
            + (f", {total / 1e6:,.0f} MB to fetch from huggingface.co (pinned revision, SHA-256 checked per file)" if total else "")
            + (f" - {job.get('message')}" if job.get("message") else "")
            + ". Check progress with director_engines.")


def voice_options(lang: str, text: str = "", shotlist: str = "", shot: str = "") -> str:
    """Can Kokoro voice this language here? If not, the copyable lines and free-first voice options. Reads only."""
    args = ["--check"]
    if shotlist:
        args += ["--shotlist", str(path(shotlist, must_exist=True, outside=True, kind="shot list")), "--audio-dir", "audio"]
        if shot:
            if not _SHOT.fullmatch(shot):
                raise DirectorError("shot: an id such as S01-01")
            args += ["--shot", shot]
        code, out = _engine_run("narrate.py", args, 60)
    else:
        body = _script_text(text or "(your script here)", 5000)
        code, out = _engine_run("narrate.py", args + [f"--text={body}", "--lang", _lang(lang), "--out", "audio/narration.wav"], 60)
    if code in (0, NOT_COVERED):
        head = "All of this can be voiced locally (director_narrate)." if code == 0 else \
            "Some lines need another route (copy blocks below)."
        return head + "\n" + out
    raise DirectorError(out)


def voices(lang: str = "") -> str:
    """The accent picker: every language and accent, its stock voices (engine:voice), licences and honest status."""
    args = ["--voices"]
    if lang:
        args += ["--lang", _lang(lang)]
    code, out = run("narrate.py", args, timeout=60)
    if code == 0:
        return out
    raise DirectorError(out)


def narrate(out: str = "", text: str = "", lang: str = "", voice: str = "", shotlist: str = "", audio_dir: str = "",
            style_bible: str = "", shots: list[str] | None = None, speed: float = 1.0, credits: str = "",
            pronounce: str = "", timeout: int | None = None) -> str:
    """Script -> voice-over WAV with Kokoro stock voices. Languages it lacks get the copyable fallback, never a fake."""
    args: list[str] = []
    if shotlist:
        sl = path(shotlist, must_exist=True, outside=True, kind="shot list")
        ad = path(audio_dir or str(sl.parent.parent / "audio"), outside=True, kind="folder")
        ad.mkdir(parents=True, exist_ok=True)
        args += ["--shotlist", str(sl), "--audio-dir", str(ad)]
        for sid in shots or []:
            if not _SHOT.fullmatch(str(sid)):
                raise DirectorError("shots: ids such as S01-01")
            args += ["--shot", str(sid)]
        if style_bible:
            args += ["--style-bible", str(path(style_bible, must_exist=True, outside=True, kind="style bible"))]
    else:
        if not (text and lang and out):
            raise DirectorError("give text + lang + out (one narration file), or shotlist (one file per shot with a spoken line)")
        d = _output(out)
        if d.suffix.lower() != ".wav":
            raise DirectorError("out must be a .wav file")
        args += [f"--text={_script_text(text, 20000)}", "--lang", _lang(lang), "--out", str(d)]
    if voice:
        if not _VOICE_ID.fullmatch(voice.strip()):
            raise DirectorError("voice: a stock voice id such as bf_emma, piper:en_GB-alba-medium, canora:zofia or parler:Aditi "
                                "(director_voices lists them; no voice cloning in narration)")
        args += ["--voice", voice.strip()]
    if not 0.5 <= float(speed or 1.0) <= 2.0:
        raise DirectorError("speed: 0.5 to 2.0")
    args += ["--speed", str(float(speed or 1.0))]
    if credits:
        args += ["--credits", str(path(credits, outside=True, kind="credits file"))]
    if pronounce:
        args += ["--pronounce", str(path(pronounce, must_exist=True, outside=True, kind="pronunciation file"))]
    code, text_out = _engine_run("narrate.py", args, timeout)
    if code == 0:
        return text_out + "\nNext: director_mix_audio (narration or per-shot VO under the music, ducked, at the platform loudness)."
    if code == NOT_COVERED:
        return ("PARTLY DONE - lines in a language or accent with no local voice here were not voiced (nothing faked).\n"
                + text_out)
    if code == NO_ENGINE:
        return _no_engine(text_out)
    if code == ENGINE_FAILED:
        raise DirectorError("the voice engine started but failed while speaking (nothing was half-written):\n" + text_out[-3000:])
    raise DirectorError(f"narration failed (exit {code}):\n{text_out[-3000:]}")



def _pronounce():
    sys.path.insert(0, str(SCRIPTS))
    import _pronounce as mod
    return mod


def pronunciations(shotlist: str = "") -> str:
    """List built-in product words and the person's own pronunciations, or suggest names found in a shot list."""
    P = _pronounce()
    sl = str(path(shotlist, must_exist=True, outside=True, kind="shot list")) if shotlist else ""
    text = P.format_list(P.lexicon(sl or None))
    text += f"\nYour global file: {P.user_file()}"
    if sl:
        rows = P.suggest_shotlist(sl)
        text += f"\nThis project file: {P.project_path(sl)}"
        if rows:
            text += "\n\n# Suggested (not added yet)\n" + "\n".join(
                f"- {r['word']}  ({r['why']}, {r['count']}×)" for r in rows)
    return text


def pronounce(action: str, word: str = "", say: str = "", ipa: str = "", shotlist: str = "",
              scope: str = "user", voice: str = "", lang: str = "en-GB", out: str = "") -> str:
    """Add, remove or test a pronunciation. say = a respelling (NAY-oh) or IPA. scope = user (data folder) or project."""
    P = _pronounce()
    action, scope = (action or "add").strip().lower(), (scope or "user").strip().lower()
    sl = str(path(shotlist, must_exist=True, outside=True, kind="shot list")) if shotlist else ""
    if action == "add":
        if not word or not (say or ipa):
            raise DirectorError("add needs a word and say (a respelling such as NAY-oh, or IPA)")
        e = P.add(word, say, ipa=ipa, scope=scope, shotlist=sl or None)
        return (f"OK added {e.word} -> {e.hint or e.respell or e.ipa}\n"
                f"Saved in {P.store_path(scope, sl or None)} (your data, not the app). "
                f"Captions will keep the original spelling. Test it with action=test.")
    if action == "remove":
        if not word:
            raise DirectorError("remove needs a word")
        if not P.remove(word, scope=scope, shotlist=sl or None):
            if word.casefold() in P.bundled_keys():
                raise DirectorError(f"{word} is a built-in product word. To change how it is said, add an override "
                                    "with say=; it cannot be removed.")
            raise DirectorError(f"{word} is not in your {scope} list")
        return f"OK removed {word} from your {scope} list"
    if action == "test":
        if not word:
            raise DirectorError("test needs a word")
        if say or ipa:
            P.add(word, say, ipa=ipa, scope=scope, shotlist=sl or None)
        dest = out or f"audio/pronounce-{word.replace(' ', '_')[:40]}.wav"
        spoken = P.apply(word, P.lexicon(sl or None), engine=(voice.split(':', 1)[0] if ':' in voice else 'kokoro'))
        sample = word if " " in word else f"This is {word}."
        heard = narrate(out=dest, text=sample, lang=lang or "en-GB", voice=voice, shotlist=sl, timeout=120)
        return f"SPEAKS {word} as: {spoken}\n{heard}"
    raise DirectorError("action: add, remove or test")


def transcribe(media: str, out_dir: str = "captions", name: str = "", lang: str = "auto", model: str = "",
               compare: str = "", shotlist: str = "", timeout: int | None = None, align_script: str = "",
               hand_cues: bool = False, glossary: str = "", speech_spans: str = "") -> str:
    """Speech -> timed .srt/.vtt (+ words JSON) with faster-whisper; optional check against the script.
    align_script: captions in the script's own words (exact spelling), timed by the speech; hand_cues: one caption
    per script line, ' / ' = line break. glossary: brand words (one per line, 'heard => Right' fix-ups)."""
    from mewlith import director_engines as eng

    m = path(media, must_exist=True, outside=True, kind="audio or video")
    od = path(out_dir or "captions", outside=True, kind="folder")
    od.mkdir(parents=True, exist_ok=True)
    nm = name or re.sub(r"[^A-Za-z0-9_.-]", "_", m.stem)[:80] or "captions"
    if not _NAME.fullmatch(nm):
        raise DirectorError("name: letters, digits, _ . - only")
    rec = eng.recommend()["whisper"]
    size = model or rec["size"]
    if size not in eng.SIZES:
        raise DirectorError(f"model must be one of {', '.join(eng.SIZES)}")
    for ext in (".srt", ".vtt"):
        if (od / f"{nm}{ext}").resolve() == m.resolve():
            raise DirectorError("the output would overwrite an input; choose a new name")
    args = [str(m), "--out-dir", str(od), "--name", nm, "--model", size,
            "--lang", "auto" if lang in ("", "auto") else _lang(lang)]
    if not model:
        args += ["--device", rec["device"], "--compute-type", rec["compute_type"]]
    if compare:
        args += ["--compare", str(path(compare, must_exist=True, outside=True, kind="script"))]
    elif shotlist:
        args += ["--shotlist", str(path(shotlist, must_exist=True, outside=True, kind="shot list"))]
    if align_script:
        args += ["--align-script", str(path(align_script, must_exist=True, outside=True, kind="script"))]
        if hand_cues:
            args.append("--hand-cues")
    elif hand_cues:
        raise DirectorError("hand_cues needs align_script (the script with one caption per line)")
    if glossary:
        args += ["--glossary", str(path(glossary, must_exist=True, outside=True, kind="glossary"))]
    if speech_spans:
        sp = path(speech_spans, must_exist=True, outside=True, kind="speech spans")
        if sp.suffix.lower() != ".json" or sp.stat().st_size > 256 * 1024:
            raise DirectorError("speech_spans must be a .json file up to 256 KB")
        args += ["--speech-spans", str(sp)]
    code, out = _engine_run("transcribe.py", args, timeout)
    if code in (0, SCRIPT_MISMATCH):
        return (out + (f"\nPicked Whisper {size} for this computer ({rec['why']})." if not model else "")
                + f"\nNext: director_burn_captions with {nm}.srt, then director_qc with captions={_rel(od / (nm + '.srt'))}."
                + ("\nThe speech does not match the script: listen, fix the voice-over and run again." if code == SCRIPT_MISMATCH else ""))
    if code == NO_ENGINE:
        return _no_engine(out)
    if code == ENGINE_FAILED:
        raise DirectorError("faster-whisper started but failed (it also tried the CPU when the GPU failed):\n" + out[-3000:])
    raise DirectorError(f"transcription failed (exit {code}) - this is a crash, not a script mismatch:\n{out[-3000:]}")


# -- pictures and motion (stills + per-clip image-to-video) ---------------------------------------------
_STAGES = ("stills", "clips", "all")
_METHODS = ("auto", "i2v", "kenburns")


def _visual_args(shotlist: str) -> tuple[Path, list[str]]:
    sl = path(shotlist, must_exist=True, outside=True, kind="shot list")
    return sl, [str(sl), "--project", str(sl.parent.parent)]


def _shots(shots: list[str] | None) -> list[str]:
    out = [str(x).strip() for x in (shots or []) if str(x).strip()]
    if len(out) > 200 or not all(_SHOT.fullmatch(x) for x in out):
        raise DirectorError("shots: ids such as S01-01")
    return out


def visuals(shotlist: str = "") -> str:
    """This computer's tier, the pinned models, and (with a shot list) the method each shot gets and why. Reads only
    (it writes the plan to gen/visuals.json in the project)."""
    from mewlith import director_engines as eng, director_visuals as dv

    report = ""
    if shotlist:
        _, args = _visual_args(shotlist)
        py, _ = dv.visual_python()
        code, out = run("make_visuals.py", [*args, "--stage", "plan", "--tier", dv.pick()["tier"],
                                            "--models-dir", str(eng.models_root())], timeout=120, python=py, extra_env=_ENGINE_ENV)
        if code not in (0, NOT_COVERED):
            raise DirectorError(out)
        report = out
    return dv.status_markdown(report)


def _aspect_tall(sl: Path) -> bool:
    try:
        return json.loads(sl.read_text(encoding="utf-8")).get("aspect") in ("9:16", "4:5")
    except (OSError, ValueError):
        return False


def make_visuals(shotlist: str, stage: str = "all", shots: list[str] | None = None, method: str = "auto",
                 max_frames: int = 0, draft: bool = False) -> str:
    """Start making stills and/or clips for the shot list (or the listed shots), in the background."""
    from mewlith import director_visuals as dv

    if stage not in _STAGES:
        raise DirectorError("stage: stills, clips or all")
    if method not in _METHODS:
        raise DirectorError("method: auto, i2v or kenburns")
    sl, args = _visual_args(shotlist)
    ids = _shots(shots)
    args += ["--stage", stage, "--method", method, "--tier", dv.pick()["tier"]]
    if ids:
        args += ["--shots", ",".join(ids)]
    if max_frames:
        if not 5 <= int(max_frames) <= 121:
            raise DirectorError("max_frames: 5 to 121")
        args += ["--max-frames", str(int(max_frames))]
    if draft:
        args += ["--size", "480x832" if _aspect_tall(sl) else "832x480"]  # about 3x faster per clip on an 8 GB GPU
    env = {**_env(), **_ENGINE_ENV}
    line = dv.start(args, what=f"make {stage}" + (f" for {', '.join(ids)}" if ids else ""),
                    log=sl.parent.parent / "gen" / "visuals.log", cwd=sl.parent.parent, env=env)
    return ("Started in the background: " + line + "\nCheck progress with director_visuals (an 8 GB GPU takes about "
            "20 minutes per image-to-video clip; Ken Burns clips take seconds). Clips land in gen/video/, pictures in gen/images/.")


def regenerate_clip(shotlist: str, shot: str, part: str = "clip", seed: int | None = None, prompt: str = "",
                    method: str = "auto", use_version: int = 0) -> str:
    """Make a new take of ONE shot (clip, still or both), keeping the old take in versions/; or put an old take back."""
    from mewlith import director_visuals as dv

    if not _SHOT.fullmatch(str(shot or "")):
        raise DirectorError("shot: an id such as S01-02")
    if part not in ("clip", "still", "both"):
        raise DirectorError("part: clip, still or both")
    if method not in _METHODS:
        raise DirectorError("method: auto, i2v or kenburns")
    sl, args = _visual_args(shotlist)
    args += ["--shots", shot, "--tier", dv.pick()["tier"]]
    if use_version:
        code, out = run("make_visuals.py", [*args, "--use-version", str(int(use_version))], timeout=120)
        if code != 0:
            raise DirectorError(out)
        return out
    args += ["--stage", {"clip": "clips", "still": "stills", "both": "all"}[part], "--regenerate", "--method", method]
    if seed is not None:
        args += ["--seed", str(int(seed))]
    if prompt:
        args.append("--prompt=" + _script_text(prompt, 2000).replace("\n", " "))
    env = {**_env(), **_ENGINE_ENV}
    line = dv.start(args, what=f"regenerate {part} {shot}", log=sl.parent.parent / "gen" / "visuals.log",
                    cwd=sl.parent.parent, env=env)
    return ("Started: " + line + "\nThe previous take is kept in gen/video/versions/ (pictures in gen/images/versions/); "
            "use_version=N puts an old take back.")


def visuals_cancel() -> str:
    from mewlith import director_visuals as dv

    return dv.cancel()
