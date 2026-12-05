"""Director mode: pictures and motion for every shot on this computer (stills + per-clip image-to-video).

* The **models and tiers** are the skill's ``data/visual_models.json``: FLUX.1-schnell for stills and Wan2.2
  TI2V-5B for image-to-video (both Apache-2.0), as GGUF quantisations picked by GPU memory, every file pinned
  by revision and SHA-256. Downloads go through the same approval-gated, offline-aware ``director_models_download``
  as the voices (engine ``flux`` / ``wan``); FLUX.1-schnell's base files are gated on Hugging Face, so those come
  with copyable sign-in steps instead.
* :func:`pick` chooses the tier from the detected GPU (NVIDIA VRAM): ``cpu`` (Ken Burns / parallax from your own
  pictures or the copy-ready prompts), ``gpu8``, ``gpu12``, ``gpu24``.
* The work runs as the skill's ``make_visuals.py`` in a separate process (minutes per clip on an 8 GB GPU), in
  the background with progress, one job at a time; ``cancel`` stops it.
* Which Python runs it: ``MEWLITH_DIRECTOR_VISUAL_PYTHON`` (set by the person), else ``~/.mewlith/director/visual-env``
  if it exists, else the narration engine's Python. A separate environment keeps diffusers' newer transformers
  away from Indic Parler-TTS, which needs transformers 4.46.1.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from mewlith import director_engines as eng, home

PROGRESS = re.compile(r"^PROGRESS (\S+) (\S+) (\d+)/(\d+)$")
VISUAL_PIP = ('"diffusers>=0.35.1,<1" "transformers>=4.51,<5" "accelerate>=1.0" "gguf>=0.10" '
              'sentencepiece protobuf ftfy "imageio[ffmpeg]"')
_JOB: dict[str, Any] = {}
_LOCK = threading.Lock()


def visual_env() -> Path:
    return home.home() / "director" / "visual-env"


def visual_python() -> tuple[str, str]:
    explicit = (os.environ.get("MEWLITH_DIRECTOR_VISUAL_PYTHON") or "").strip()
    if explicit and Path(explicit).is_file():
        return explicit, "MEWLITH_DIRECTOR_VISUAL_PYTHON"
    venv = visual_env() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if venv.is_file():
        return str(venv), "visual environment"
    return eng.engine_python()


def pick(hw: dict[str, Any] | None = None) -> dict[str, Any]:
    """The tier for this computer, its quantisations and the reason, from the detected GPU."""
    hw = hw if hw is not None else eng._hw()
    gpu = hw.get("gpu") or {}
    vram = float(gpu.get("vram_gb") or 0) if gpu.get("kind") == "nvidia" else 0.0
    key = "gpu24" if vram >= 20 else "gpu12" if vram >= 12 else "gpu8" if vram >= 6 else "cpu"
    t = eng.visual_models()["tiers"][key]
    why = (f"NVIDIA GPU with {vram:g} GB" if vram else
           "Apple / AMD / Intel graphics: Director's image-to-video needs NVIDIA CUDA today" if gpu.get("kind") else "no NVIDIA GPU found")
    return {"tier": key, "label": t["label"], "why": why, "plan": t["why"],
            "quants": {"flux": (t.get("stills") or {}).get("quant"), "wan": (t.get("i2v") or {}).get("quant")}}


def installed(quants: dict[str, str | None]) -> dict[str, dict[str, Any]]:
    out = {}
    for engine in eng.VISUAL_ENGINES:
        q = quants.get(engine) or eng.visual_quants(engine)[0]
        plan = eng.plan_download(engine, q)
        out[engine] = {"quant": q, "ready": not plan["missing"], "missing_bytes": plan["bytes"],
                       "gated_missing": bool(plan["gated_missing"])}
    return out


def _mb(n: int) -> str:
    return f"{n / 1e9:,.1f} GB" if n >= 1e9 else f"{n / 1e6:,.0f} MB"


def install_steps() -> str:
    win, nix = r"%USERPROFILE%\.mewlith\director\visual-env", "~/.mewlith/director/visual-env"
    return "\n".join([
        "### Set up pictures and image-to-video (once, free; NVIDIA GPU)", "",
        "A separate environment, so Mewlith's own Python and the narration environment are not changed. About 4-6 GB "
        "of Python packages (PyTorch with CUDA is the big one).", "",
        "**Windows** (Command Prompt):", "",
        "```bat", f'py -3.12 -m venv "{win}"', "```", "",
        "```bat", f'"{win}\\Scripts\\python.exe" -m pip install torch --index-url https://download.pytorch.org/whl/cu128', "```", "",
        "```bat", f'"{win}\\Scripts\\python.exe" -m pip install {VISUAL_PIP}', "```", "",
        "**Linux** (macOS has no CUDA: Director uses Ken Burns motion there):", "",
        "```bash", f"python3.12 -m venv {nix}", "```", "",
        "```bash", f"{nix}/bin/python -m pip install torch --index-url https://download.pytorch.org/whl/cu128 && "
        f"{nix}/bin/python -m pip install {VISUAL_PIP}", "```", "",
        "RTX 50-series cards need the CUDA 12.8 build above (cu128). Then run `director_visuals` again."])


def status_markdown(shotlist_report: str = "") -> str:
    p = pick()
    cat = eng.visual_models()
    inst = installed(p["quants"])
    py, source = visual_python()
    lines = ["# Pictures and motion on this computer", "",
             f"- Tier: **{p['tier']}** - {p['label']} ({p['why']}). {p['plan']}",
             f"- Python for this: `{py}` ({source})"]
    for engine in eng.VISUAL_ENGINES:
        m, i = cat[engine], inst[engine]
        if engine == "flux" and not p["quants"]["flux"] or engine == "wan" and not p["quants"]["wan"]:
            continue
        lines.append(f"- {m['name']} ({m['licence']}) {i['quant']}: " + ("downloaded" if i["ready"] else f"{_mb(i['missing_bytes'])} to download"))
    for r in cat.get("measured", []):
        lines.append(f"- Measured: {r['model']} on {r['gpu']}: {r['size']}, {r['frames']} frames, {r['steps']} steps in "
                     f"{r['total_s'] / 60:.0f} min ({r['s_per_step']} s/step, peak {r['peak_vram_gb']} GB).")
    lines += ["- Every shot can always move with Ken Burns / parallax from a picture, on any computer. Pictures you can't "
              "make here: `director_prompt_pack` gives copy-ready prompts with free and paid options, then `director_import_asset`."]
    if _JOB:
        lines += ["", "Job: " + job_line()]
    if shotlist_report:
        lines += ["", "## This shot list", "", "```text", shotlist_report.strip(), "```"]
    todo = [e for e in eng.VISUAL_ENGINES if p["quants"][e] and not inst[e]["ready"]]
    if todo:
        lines += ["", "To make pictures and clips here, ask me to download (approval needed, pinned SHA-256): "
                  + ", ".join(f"`director_models_download engine={e} size={p['quants'][e]}`" for e in todo) + "."]
        if "flux" in todo and inst["flux"]["gated_missing"]:
            lines += ["", eng.manual_steps("flux", p["quants"]["flux"], only_gated=True)]
        lines += ["", install_steps()]
    return "\n".join(lines)


# -- background job ---------------------------------------------------------------------------------
def job_line() -> str:
    j = _JOB
    if not j:
        return "none"
    at = f" - {j['shot']} {j['stage']} {j['i']}/{j['n']}" if j.get("shot") else ""
    tail = f" (exit {j['code']})" if j.get("code") is not None else ""
    return f"{j['what']}: {j['state']}{at}, {int(time.time() - j['started'])} s{tail}. Log: {j['log']}"


def job() -> dict[str, Any]:
    return {k: v for k, v in _JOB.items() if k != "proc"}


def start(argv_tail: list[str], *, what: str, log: Path, cwd: Path, env: dict[str, str]) -> str:
    """Run make_visuals.py in the background (one job at a time)."""
    from mewlith import director

    with _LOCK:
        if _JOB.get("state") == "running":
            raise director.DirectorError("a picture/clip job is already running: " + job_line() + " (cancel it first)")
        py, _ = visual_python()
        script = (director.SCRIPTS / "make_visuals.py").resolve()
        log.parent.mkdir(parents=True, exist_ok=True)
        fh = log.open("w", encoding="utf-8")
        kw: dict[str, Any] = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if sys.platform == "win32" else {"start_new_session": True}  # type: ignore[attr-defined]
        proc = subprocess.Popen([py, str(script), *argv_tail, "--models-dir", str(eng.models_root())], cwd=str(cwd), env=env,  # nosec B603 - fixed bundled script, no shell
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace", **kw)
        _JOB.clear()
        _JOB.update(what=what, state="running", started=time.time(), log=str(log), proc=proc, code=None, shot="", stage="", i=0, n=0)

    def pump() -> None:
        with fh:
            for line in proc.stdout or []:
                fh.write(line)
                fh.flush()
                m = PROGRESS.match(line.strip())
                if m:
                    _JOB.update(shot=m[1], stage=m[2], i=int(m[3]), n=int(m[4]))
        code = proc.wait()
        _JOB.update(state="cancelled" if _JOB.get("cancel") else ("done" if code in (0, 5) else "error"), code=code)

    threading.Thread(target=pump, daemon=True, name="director-visuals").start()
    return job_line()


def cancel() -> str:
    from mewlith import sandbox

    proc = _JOB.get("proc")
    if not proc or _JOB.get("state") != "running":
        return "No picture/clip job is running."
    _JOB["cancel"] = True
    sandbox._kill_tree(proc)
    return "Stopped. Takes already finished are kept; the shot that was being made is not written."
