"""Settings > AI providers > Video & media: every stage of the Director pipeline, what can do it, and the choice.

The stages follow the pipeline the bundled mewlith-director skill documents (sections/stages.md) and the
feature-tour video was made with: plan -> pictures -> clips -> voices (and consented clones) -> music and
sound effects -> captions -> edit, grade and render with FFmpeg -> brand mark -> AI-generated label.

Options come from three places, so nothing the pipeline knows is lost:
  * engines in data/engine_registry.json (licence-gated: EXCLUDE and unaccepted COND engines can be seen but
    not chosen, and inactive ones say they are not wired yet),
  * outside services in data/providers.json (made outside Mewlith from a copyable prompt pack, then imported),
  * the built-in steps (FFmpeg scripts, captions burn-in, brand mark, AI label, slow-zoom motion).
The script / edit-plan stage is the "video_script" job in mewlith/ai_tasks.py (built-in offline model first).

The global choice lives in settings ("media_engines"); a project can override it in its storyboard sidecar.
Nothing here stores a key. Detection only talks to fixed loopback addresses or the checked local settings.
"""

from __future__ import annotations

import json
import shutil
import urllib.request
from pathlib import Path
from typing import Any

SKILL = Path(__file__).resolve().parent / "skills_bundled" / "mewlith-director"

# stage id -> label, what it does, registry kinds, service kinds, built-ins, default, the source files
STAGES: dict[str, dict[str, Any]] = {
    "plan": {"label": "Script and edit plan", "hint": "Writes the lines, shots, timing and transitions as checked JSON.",
             "kinds": ("planner",), "services": (), "builtin": (), "default": "local",
             "source": "mewlith/director_storyboard.py (_draft_ai), mewlith/director_plan.py, mewlith/ai_tasks.py"},
    "image": {"label": "Pictures", "hint": "One still per shot (the first frame of its clip).",
              "kinds": ("image",), "services": ("image",), "builtin": (), "default": "flux",
              "source": "scripts/make_visuals.py, scripts/run_flux_jobs.py, data/visual_models.json#flux"},
    "video": {"label": "Clips", "hint": "Moves each picture: AI motion on a graphics card, or a slow zoom on any computer.",
              "kinds": ("video",), "services": ("video",), "builtin": ("kenburns",), "default": "auto",
              "source": "scripts/make_visuals.py (do_clips), data/visual_models.json#wan"},
    "voice": {"label": "Voices", "hint": "The narrator and speakers; the best open voice is picked per language.",
              "kinds": ("tts",), "services": ("voice",), "builtin": (), "default": "auto",
              "source": "scripts/narrate.py, data/voices.json, data/engines.json#kokoro"},
    "clone": {"label": "Voice clone (with consent)", "hint": "Only with the speaker's recorded consent (scripts/consent_gate.py).",
              "kinds": ("clone",), "services": (), "builtin": ("none",), "default": "none",
              "source": "scripts/consent_gate.py, mewlith/director.py (consent_log_output)"},
    "music": {"label": "Music", "hint": "An underscore under the voices, ducked automatically.",
              "kinds": ("music",), "services": ("music",), "builtin": ("own_music",), "default": "own_music",
              "source": "scripts/mix_audio.py, storyboard settings (music)"},
    "sfx": {"label": "Sound effects", "hint": "Spot effects and ambience.",
            "kinds": ("sfx",), "services": ("sfx",), "builtin": ("own_sfx",), "default": "own_sfx",
            "source": "scripts/mix_audio.py, sections/audio.md"},
    "captions": {"label": "Captions", "hint": "Speech to text on this computer, then burned in.",
                 "kinds": ("asr",), "services": (), "builtin": (), "default": "whisper",
                 "source": "scripts/transcribe.py, scripts/burn_captions.py, data/engines.json#whisper"},
    "render": {"label": "Edit, grade and render", "hint": "Cuts, transitions, looks, loudness and export.",
               "kinds": (), "services": (), "builtin": ("ffmpeg",), "default": "ffmpeg",
               "source": "scripts/assemble.py, colour_match.py, make_luts.py, mix_audio.py, loudnorm_2pass.py, qc_check.py"},
    "brand": {"label": "Brand mark", "hint": "Your own text mark in a corner (any script). Off unless you set one.",
              "kinds": (), "services": (), "builtin": ("brand_mark",), "default": "brand_mark",
              "source": "scripts/brand_mark.py"},
    "label": {"label": "AI-generated label", "hint": "On by default; you can switch it off. When off, no on-screen label and no AI metadata in the file.",
              "kinds": (), "services": (), "builtin": ("ai_label",), "default": "ai_label",
              "source": "scripts/ai_label.py"},
}
CHOOSABLE = ("image", "video", "voice", "clone", "music", "sfx", "captions")
LABEL_MODES = ("off", "none", "start", "always")  # off = no label and no AI metadata; none = metadata only
LABEL_HINT = ("Some platforms and laws (e.g. YouTube, TikTok, EU AI Act) require disclosing realistic AI content; "
              "you're responsible for that.")  # stages with a real choice to save

BUILTINS: dict[str, dict[str, str]] = {
    "kenburns": {"name": "Slow zoom (built in, any computer)", "licence": "AGPL-3.0 (Mewlith)", "run": "local"},
    "none": {"name": "Off", "licence": "", "run": "local"},
    "own_music": {"name": "Your own music file (or none)", "licence": "Yours", "run": "local"},
    "own_sfx": {"name": "Your own sound files (or none)", "licence": "Yours", "run": "local"},
    "burn_captions": {"name": "Burn-in with FFmpeg (libass)", "licence": "LGPL/GPL (FFmpeg, separate program)", "run": "local"},
    "ffmpeg": {"name": "FFmpeg (separate program)", "licence": "LGPL/GPL (separate program)", "run": "local"},
    "brand_mark": {"name": "Brand mark (built in)", "licence": "AGPL-3.0 (Mewlith)", "run": "local"},
    "ai_label": {"name": "AI-generated label (built in)", "licence": "AGPL-3.0 (Mewlith)", "run": "local"},
}
# "auto" for clips = AI motion when the graphics card can, otherwise a slow zoom
AUTO = {"video": "Best for this computer (AI motion or slow zoom)", "voice": "Best open voice for each language"}


class MediaError(ValueError):
    pass


def _registry() -> Any:
    from mewlith import director_engines

    return director_engines.registry()


def _services() -> list[dict[str, Any]]:
    try:
        return list(json.loads((SKILL / "data" / "providers.json").read_text(encoding="utf-8"))["providers"])
    except (OSError, ValueError, KeyError):
        return []


def _engine_row(eid: str, e: dict[str, Any], reg: Any) -> dict[str, Any]:
    ok, why = True, ""
    if e.get("kind") == "tts" and e.get("status") == "active" and e.get("verdict") == "INCLUDE":
        ok, why = False, "Included: used automatically for the languages it covers (pick a voice per line in Voices)"
    elif e.get("verdict") == "EXCLUDE":
        ok, why = False, "Not allowed: " + (e.get("reason") or "the licence does not allow it")
    elif e.get("status") == "retired":
        ok, why = False, "Retired: " + (e.get("note") or e.get("reason") or "no longer offered")
    elif e.get("status") != "active":
        ok, why = False, "Not wired into Mewlith yet" + (" (licence conditions apply)" if e.get("verdict") == "COND" else "")
    elif e.get("verdict") == "COND":
        ok, why = False, "Needs its licence conditions accepted first"
    return {"id": eid, "name": e.get("name", eid), "type": "engine", "run": "local", "licence": e.get("licence", ""),
            "verdict": e.get("verdict", ""), "status": e.get("status", ""), "licence_source": e.get("licence_source", ""),
            "choosable": ok, "why": why, "key": "No key: runs on this computer", "endpoint": "", "note": e.get("note", "")}


def _service_row(p: dict[str, Any]) -> dict[str, Any]:
    local = p.get("cost") == "local"
    return {"id": p["id"], "name": p.get("name", p["id"]), "type": "service", "run": "local" if local else "outside",
            "licence": p.get("commercial_short", ""), "verdict": {"yes": "OK", "no": "NO-COMMERCIAL"}.get(p.get("free_plan_commercial", ""), "CHECK"),
            "status": p.get("cost", ""), "licence_source": p.get("source", ""), "choosable": True,
            "why": "", "key": "No key in Mewlith: you sign in on their site" if not local else "No key",
            "endpoint": p.get("url", ""), "note": p.get("free_short", ""), "watermark": p.get("watermark", "")}


def options(stage: str) -> list[dict[str, Any]]:
    """Everything that can do a stage: engines (licence-gated), built-ins and outside services."""
    meta = STAGES.get(stage)
    if meta is None:
        raise MediaError("unknown stage")
    rows: list[dict[str, Any]] = []
    if stage in AUTO:
        rows.append({"id": "auto", "name": AUTO[stage], "type": "auto", "run": "local", "licence": "", "verdict": "",
                     "status": "", "choosable": True, "why": "", "key": "", "endpoint": "", "note": ""})
    if stage == "plan":
        return rows
    reg = _registry()
    for eid in reg.engines(status=""):
        e = reg.entry(eid)
        if e.get("kind") in meta["kinds"]:
            rows.append(_engine_row(eid, e, reg))
    for b in meta["builtin"]:
        rows.append({"id": b, "type": "builtin", "verdict": "", "status": "active", "choosable": True, "why": "",
                     "key": "No key", "endpoint": "", "note": "", "licence_source": "", **BUILTINS[b]})
    for p in _services():
        if set(meta["services"]) & set(p.get("kinds") or []):
            rows.append(_service_row(p))
    return rows


def _choice_ok(stage: str, value: Any) -> str:
    if stage not in CHOOSABLE:
        raise MediaError(f"{stage}: nothing to choose")
    v = str(value or "")
    row = next((o for o in options(stage) if o["id"] == v), None)
    if row is None:
        raise MediaError(f"{stage}: unknown choice")
    if not row["choosable"]:
        raise MediaError(f"{stage}: {row['name']} - {row['why']}")
    return v


def validate(value: Any) -> dict[str, str] | None:
    """settings 'media_engines' and a project's 'engines': {stage: option id}. Licence-gated."""
    if value in (None, {}):
        return None
    if not isinstance(value, dict) or len(value) > len(CHOOSABLE):
        raise MediaError("media engines must be an object of stage: choice")
    out = {}
    for stage, v in value.items():
        if v in (None, "", "default"):
            continue
        out[str(stage)] = _choice_ok(str(stage), v)
    return out or None


def _setting(name: str) -> Any:
    try:
        from mewlith import settings

        return settings.get(name)
    except Exception:  # noqa: BLE001
        return None


def chosen(stage: str, project: dict[str, Any] | None = None) -> str:
    """The choice for a stage: the project's override, else Settings, else the default."""
    if stage == "plan":
        from mewlith import ai_tasks

        return ai_tasks.pick("video_script")[0] or "auto"
    for src in ((project or {}).get("engines"), _setting("media_engines")):
        if isinstance(src, dict) and src.get(stage):
            return str(src[stage])
    return STAGES[stage]["default"]


def label_mode(project: dict[str, Any] | None = None) -> str:
    """The AI-generated label for an export: the project's choice, else Settings, else on ('start')."""
    p = (project or {}).get("ai_label")
    if p in LABEL_MODES:
        return str(p)
    g = _setting("media_label")
    return g if g in LABEL_MODES else "start"


def clip_method(project: dict[str, Any] | None = None) -> str | None:
    """Movement for 'As in Settings': wan -> AI motion, kenburns -> slow zoom, auto. None = an outside service."""
    c = chosen("video", project)
    return {"wan": "i2v", "kenburns": "kenburns", "auto": None}.get(c, "service") if c != "auto" else None


def _get(url: str, timeout: float = 0.8) -> Any:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # nosec B310 - fixed loopback URLs or checked local settings
        return json.loads(r.read(500_000).decode("utf-8", "replace") or "null")


def detect() -> dict[str, Any]:
    """What is running on this computer: Ollama, LM Studio / llama.cpp, ComfyUI, FFmpeg. Loopback only."""
    from mewlith import local_llm

    out: dict[str, Any] = {}
    probes = {"ollama": (local_llm.ollama_url().rstrip("/") + "/api/tags"),
              "lmstudio": (local_llm.local_server_url() or "http://127.0.0.1:1234/v1").rstrip("/") + "/models",
              "comfyui": "http://127.0.0.1:8188/system_stats"}
    for name, url in probes.items():
        try:
            data = _get(url)
            n = len((data or {}).get("models") or (data or {}).get("data") or []) if isinstance(data, dict) else 0
            out[name] = {"running": True, "url": url.rsplit("/", 2)[0] if name != "lmstudio" else url.rsplit("/", 1)[0], "models": n}
        except Exception:  # noqa: BLE001 - not running is the common answer
            out[name] = {"running": False}
    out["ffmpeg"] = {"running": bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))}
    return out


HINTS = {
    "ollama": {"what": "Ollama runs open models on this computer.", "get": "https://ollama.com/download", "cmd": "ollama pull qwen3:4b"},
    "lmstudio": {"what": "LM Studio or llama.cpp: start the local server (OpenAI-compatible) and Mewlith finds it.",
                 "get": "https://lmstudio.ai", "cmd": "llama-server -m ./model.gguf --port 1234"},
    "comfyui": {"what": "ComfyUI is a separate app for pictures and clips. Load Wan 2.2 or FLUX.1-schnell (Apache-2.0); "
                        "Mewlith gives you the prompt for each shot and imports the result.",
                "get": "https://github.com/Comfy-Org/ComfyUI", "cmd": "python main.py --listen 127.0.0.1 --port 8188"},
    "ffmpeg": {"what": "FFmpeg cuts, mixes and exports the video.", "get": "https://ffmpeg.org/download.html",
               "cmd": "winget install Gyan.FFmpeg"},
}


def recommended(gpu: bool) -> dict[str, str]:
    """The free / local preset: everything on this computer with Apache-2.0 or MIT models."""
    return {"image": "flux", "video": "auto" if gpu else "kenburns", "voice": "auto", "clone": "none",
            "music": "own_music", "sfx": "own_sfx", "captions": "whisper"}


def catalog(project: dict[str, Any] | None = None, *, probe: bool = True) -> dict[str, Any]:
    stages = []
    for sid, meta in STAGES.items():
        stages.append({"id": sid, "label": meta["label"], "hint": meta["hint"], "source": meta["source"],
                       "choosable": sid in CHOOSABLE or sid == "plan", "default": meta["default"],
                       "chosen": chosen(sid, project), "global": chosen(sid, None),
                       "options": options(sid) if sid != "plan" else []})
    try:
        from mewlith import director_visuals as dv

        gpu = dv.pick().get("tier", "cpu") != "cpu"
    except Exception:  # noqa: BLE001
        gpu = False
    return {"stages": stages, "detect": detect() if probe else {}, "hints": HINTS, "recommended": recommended(gpu), "gpu": gpu,
            "label": {"mode": label_mode(None), "project": label_mode(project), "modes": list(LABEL_MODES), "hint": LABEL_HINT}}


def test(stage: str, option: str, keys: dict[str, str] | None = None) -> dict[str, Any]:
    """A quick, read-only check that a choice can work here (installed, running, reachable)."""
    if stage == "plan":
        from mewlith import ai_tasks

        r = ai_tasks.live_models(option, keys)
        return {"ok": bool(r.get("ok")), "message": (f"{len(r.get('models') or [])} models" if r.get("ok") else r.get("error", "not answering"))}
    row = next((o for o in options(stage) if o["id"] == option), None)
    if row is None:
        raise MediaError("unknown choice")
    if not row["choosable"]:
        return {"ok": False, "message": row["why"]}
    if row["type"] == "service":
        if option == "comfyui_local":
            d = detect()["comfyui"]
            return {"ok": d["running"], "message": "ComfyUI is running on this computer." if d["running"]
                    else "ComfyUI is not running on 127.0.0.1:8188. Start it, then test again."}
        return {"ok": True, "message": "Made on their site from the prompt pack, then imported. Nothing to connect here.", "url": row["endpoint"]}
    if option in ("ffmpeg", "burn_captions", "brand_mark", "ai_label"):
        ok = detect()["ffmpeg"]["running"]
        return {"ok": ok, "message": "FFmpeg is installed." if ok else "FFmpeg is missing: install it (see the hint)."}
    if option in ("auto", "kenburns", "none", "own_music", "own_sfx"):
        return {"ok": True, "message": "Ready: nothing to install."}
    from mewlith import director_engines

    inst: dict[str, Any] = {}
    try:
        if option in ("flux", "wan"):
            from mewlith import director_visuals as dv

            inst = dv.installed(dv.pick()["quants"]).get(option, {})
            ok = bool(inst.get("ready"))
        else:
            i = director_engines.installed()
            v = i.get(option)
            ok = bool(v.get("model") if isinstance(v, dict) and "model" in v else any(v.values()) if isinstance(v, dict) else v)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"Could not check: {type(exc).__name__}"}
    return {"ok": ok, "message": "Installed and ready." if ok else "Not downloaded yet: use Make > Set up pictures and clips, or Voices > Set up."}
