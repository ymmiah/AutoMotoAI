"""Director mode, phase 2: the optional local engines for narration (Kokoro) and auto-captions (faster-whisper).

What lives here, and what does not:

* The **pins** (repo, exact revision, every file's size and SHA-256) are the skill's ``data/engines.json``.
  A download fetches ``https://huggingface.co/<repo>/resolve/<revision>/<file>`` only for files in that
  list, writes ``<file>.part``, and keeps it only when the SHA-256 matches. Nothing else is ever fetched.
* Downloads are an approval-gated tool (``director_models_download``), refused in offline mode, and run
  in the background with progress. For an offline computer the same files can be copied in by hand:
  :func:`manual_steps` prints copyable commands with the checksums to compare.
* The engines run as the skill's bundled ``narrate.py`` / ``transcribe.py`` in a separate process, with
  Hugging Face's offline switches on, so a run never touches the network once the files are there.
* Which Python runs them: ``MEWLITH_DIRECTOR_PYTHON`` (set by the person, never by the model), else the
  Director environment ``~/.mewlith/director/env`` if it exists, else Mewlith's own Python. Kokoro needs
  Python 3.10-3.12, so a newer Mewlith Python is told to use the Director environment (copyable steps).
* Hardware-aware defaults: CPU-only computers get the small Whisper models (``base``, ``tiny`` on low RAM,
  ``small`` on a strong CPU); a GPU with enough memory gets a larger one.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from mewlith import home, skills

SKILL = "mewlith-director"
DATA = skills.BUNDLED / SKILL / "data" / "engines.json"
VOICES = skills.BUNDLED / SKILL / "data" / "voices.json"
VISUALS = skills.BUNDLED / SKILL / "data" / "visual_models.json"
REGISTRY = skills.BUNDLED / SKILL / "scripts" / "_registry.py"
LEGACY_ENGINES = ("kokoro", "whisper", "canora", "piper", "parler", "wan", "flux")
LEGACY_VISUAL_ENGINES = ("wan", "flux")
_REG: list[Any] = []


def registry() -> Any:
    """The skill's stdlib-only engine registry and licence gate (``scripts/_registry.py``), loaded once by path."""
    if not _REG:
        import importlib.util

        spec = importlib.util.spec_from_file_location("mewlith_director_registry", REGISTRY)
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        _REG.append(mod)
    return _REG[0]


def _active() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Downloadable engines and the visual ones: from the engine registry (active entries), legacy order first;
    MEWLITH_ENGINE_REGISTRY=legacy keeps the built-in lists. Both are the same seven engines today (the
    built-in video planner, kind "planner", is gated here but downloaded by mewlith/gguf_runtime.py)."""
    r = registry()
    if r.mode() == "legacy":
        return LEGACY_ENGINES, LEGACY_VISUAL_ENGINES
    act = tuple(e for e in r.engines() if r.entry(e)["kind"] != "planner")  # the planner downloads through gguf_runtime
    order = tuple(e for e in LEGACY_ENGINES if e in act) + tuple(e for e in act if e not in LEGACY_ENGINES)
    vis = tuple(e for e in order if r.entry(e)["kind"] in ("image", "video"))
    return order, tuple(e for e in LEGACY_VISUAL_ENGINES if e in vis) + tuple(e for e in vis if e not in LEGACY_VISUAL_ENGINES)


ENGINES, VISUAL_ENGINES = _active()
SIZES = ("tiny", "base", "small", "medium", "large-v3")
_REV = re.compile(r"^[0-9a-f]{40}$")
_HEX = re.compile(r"^[0-9a-f]{64}$")
_JOBS: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()
_PY_CACHE: dict[str, dict[str, Any]] = {}
KOKORO_PIP = '"kokoro>=0.9.4,<1"'
WHISPER_PIP = '"faster-whisper>=1.1,<2" "av<19"'  # faster-whisper 1.2 passes an argument PyAV 19 removed
PIPER_PIP = '"piper-tts>=1.3,<2"'
PARLER_PIP = '"parler-tts==0.2.3" "protobuf>=7.36"'  # parler-tts pins an old protobuf; the tokenizer files need 7.x


class EngineError(Exception):
    """A request the engine manager refuses or cannot do; the message says what to change."""


def pins() -> dict[str, Any]:
    return json.loads(DATA.read_text(encoding="utf-8"))


def voices() -> dict[str, Any]:
    """The voice catalogue: languages and accents -> pinned stock voices (Kokoro, Canora, Piper, Indic Parler)."""
    return json.loads(VOICES.read_text(encoding="utf-8"))


def visual_models() -> dict[str, Any]:
    """Pinned stills (FLUX.1-schnell) and image-to-video (Wan2.2 TI2V-5B) models, with the hardware tiers."""
    return json.loads(VISUALS.read_text(encoding="utf-8"))


def visual_quants(engine: str) -> tuple[str, ...]:
    return tuple(visual_models()[engine]["quants"])


def _visual_parts(engine: str, quant: str) -> list[dict[str, Any]]:
    m = visual_models()[engine]
    if quant not in m["quants"]:
        raise EngineError(f"size for {engine} must be one of {', '.join(m['quants'])} (the GGUF quantisation; "
                          "director_visuals shows the pick for this computer)")
    parts = []
    for x in (m["base"], m["quants"][quant]):
        pt = _part(x["repo"], x["revision"], models_root() / x["id"], x["files"])
        pt["gated"] = bool(x.get("gated"))
        parts.append(pt)
    return parts


def models_root() -> Path:
    return home.home() / "director" / "models"


def env_dir() -> Path:
    return home.home() / "director" / "env"


def _env_python() -> Path:
    return env_dir() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def engine_python() -> tuple[str, str]:
    """(python executable, where it came from). The person chooses; the model cannot."""
    explicit = (os.environ.get("MEWLITH_DIRECTOR_PYTHON") or "").strip()
    if explicit and Path(explicit).is_file():
        return explicit, "MEWLITH_DIRECTOR_PYTHON"
    venv = _env_python()
    if venv.is_file():
        return str(venv), "director environment"
    return sys.executable, "Mewlith's Python"


def python_info(py: str | None = None, *, fresh: bool = False) -> dict[str, Any]:
    """Version of the engine Python and whether kokoro / faster_whisper import. Runs a short child process."""
    py = py or engine_python()[0]
    try:
        key = f"{py}:{Path(py).stat().st_mtime_ns}"
    except OSError:
        return {"python": py, "ok": False, "error": "not found"}
    if not fresh and key in _PY_CACHE:
        return dict(_PY_CACHE[key])
    probe = ("import importlib.util as u, json, sys;"
             "print(json.dumps({'version': '%d.%d.%d' % sys.version_info[:3],"
             "'kokoro': u.find_spec('kokoro') is not None, 'faster_whisper': u.find_spec('faster_whisper') is not None,"
             "'torch': u.find_spec('torch') is not None, 'spacy_en': u.find_spec('en_core_web_sm') is not None,"
             "'piper': (u.find_spec('piper_tts') or u.find_spec('piper')) is not None,"
             "'parler': u.find_spec('parler_tts') is not None}))")
    try:
        r = subprocess.run([py, "-I", "-c", probe], capture_output=True, text=True, timeout=30,  # nosec B603 - fixed probe, no shell
                           stdin=subprocess.DEVNULL)
        info = {"python": py, "ok": r.returncode == 0, **(json.loads(r.stdout) if r.returncode == 0 else {}),
                **({} if r.returncode == 0 else {"error": (r.stderr or "")[-300:]})}
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        info = {"python": py, "ok": False, "error": str(exc)[:300]}
    if info.get("version"):
        major, minor = (int(x) for x in info["version"].split(".")[:2])
        info["kokoro_python_ok"] = (3, 10) <= (major, minor) <= (3, 12)
    _PY_CACHE[key] = info
    return dict(info)


# -- hardware-aware choice --------------------------------------------------------------------
def _hw() -> dict[str, Any]:
    from mewlith import local_llm

    return local_llm._hardware_cached()


def recommend(hw: dict[str, Any] | None = None) -> dict[str, Any]:
    """Whisper size, device and precision for this computer, with the reason in plain words."""
    hw = hw if hw is not None else _hw()
    ram = float(hw.get("ram_gb") or 0)
    cores = int(hw.get("physical_cores") or hw.get("cpus") or 0)
    gpu = hw.get("gpu") or {}
    vram = float(gpu.get("vram_gb") or 0) if gpu.get("kind") == "nvidia" else 0.0
    if vram >= 10:
        size, device, ct, why = "large-v3", "cuda", "float16", f"NVIDIA GPU with {vram:g} GB"
    elif vram >= 5:
        size, device, ct, why = "medium", "cuda", "float16", f"NVIDIA GPU with {vram:g} GB"
    elif vram >= 2:
        size, device, ct, why = "small", "cuda", "int8_float16", f"NVIDIA GPU with {vram:g} GB"
    elif ram and ram < 6:
        size, device, ct, why = "tiny", "cpu", "int8", f"CPU only, {ram:g} GB RAM"
    elif ram >= 15 and cores >= 8:
        size, device, ct, why = "small", "cpu", "int8", f"CPU only, {cores} cores and {ram:g} GB RAM"
    else:
        size, device, ct, why = "base", "cpu", "int8", "CPU only" + (f", {ram:g} GB RAM" if ram else "")
    if gpu.get("kind") == "apple":
        why += " (faster-whisper has no Apple GPU support, so it runs on the CPU)"
    return {"whisper": {"size": size, "device": device, "compute_type": ct, "why": why},
            "kokoro": {"device": "cuda" if vram >= 2 else "cpu",
                       "why": "Kokoro-82M is small and runs well on a CPU" + (" (GPU used when PyTorch has CUDA)" if vram >= 2 else "")}}


# -- what is on disk ----------------------------------------------------------------------------
def gate(engine: str) -> dict[str, Any]:
    """The licence gate for a download or a run: EXCLUDE, unknown, not-wired and unaccepted COND engines are refused."""
    r = registry()
    try:
        return r.check(engine)
    except r.LicenceRefused as exc:
        raise EngineError(f"licence gate: {exc}") from None


def licence_table() -> str:
    """Every engine Director knows, with its licence verdict (from data/engine_registry.json)."""
    return registry().table_md()


def _entry(engine: str, size: str = "") -> tuple[dict[str, Any], Path, dict[str, Any]]:
    p = pins()
    if engine == "kokoro":
        k = p["kokoro"]
        return k, models_root() / k["id"], k["files"]
    if engine == "whisper":
        if size not in SIZES:
            raise EngineError(f"size must be one of {', '.join(SIZES)}")
        w = p["whisper"]["sizes"][size]
        return w, models_root() / w["id"], w["files"]
    raise EngineError("engine must be one of " + ", ".join(ENGINES))


def _ok(root: Path, files: dict[str, Any]) -> bool:
    return all((root / rel).is_file() and (root / rel).stat().st_size == int(m["size"]) for rel, m in files.items())


def installed() -> dict[str, Any]:
    p = pins()
    v = voices()["engines"]
    k, kroot, kfiles = _entry("kokoro")
    kv = sorted(n for n, m in k["voices"].items()
                if (kroot / "voices" / f"{n}.pt").is_file() and (kroot / "voices" / f"{n}.pt").stat().st_size == int(m["size"]))
    canora = sorted(n for m in v["canora"]["models"].values() for n in m["voices"]
                    if _ok(models_root() / m["id"], {r: x for r, x in m["files"].items()
                                                     if not r.startswith("voices/") or r == f"voices/{n}.pt"}))
    piper = sorted(n for n, m in v["piper"]["voices"].items() if _ok(models_root() / v["piper"]["id"], m["files"]))
    par = v["parler"]
    parler = _ok(models_root() / par["id"], par["files"]) and _ok(models_root() / par["tokenizer"]["id"], par["tokenizer"]["files"])
    return {"kokoro": {"model": _ok(kroot, kfiles), "voices": kv, "folder": str(kroot)},
            "whisper": {s: _ok(models_root() / p["whisper"]["sizes"][s]["id"], p["whisper"]["sizes"][s]["files"]) for s in SIZES},
            "canora": canora, "piper": piper, "parler": parler}


# -- download (approval-gated tool; background job) ----------------------------------------------
def _url(repo: str, revision: str, rel: str) -> str:
    if not _REV.fullmatch(revision) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise EngineError("bad pin")
    if ".." in rel.split("/") or rel.startswith("/") or not re.fullmatch(r"[A-Za-z0-9_./-]+", rel):
        raise EngineError("bad file name in the pin list")
    return f"https://huggingface.co/{repo}/resolve/{revision}/{urllib.parse.quote(rel)}"


def _check_url(url: str, repo: str, revision: str) -> None:
    u = urllib.parse.urlparse(url)
    if (u.scheme != "https" or u.hostname != "huggingface.co" or u.port not in (None, 443) or u.username
            or not u.path.startswith(f"/{repo}/resolve/{revision}/")):
        raise EngineError("download refused: not the pinned Hugging Face file")


def _fetch(url: str, dest: Path, sha: str, size: int, job: str, done_before: int, total: int) -> None:
    if not _HEX.fullmatch(sha):
        raise EngineError("bad checksum in the pin list")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    digest, got = hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": "Mewlith"})
    with urllib.request.urlopen(req, timeout=60) as r, tmp.open("wb") as fh:  # nosec B310 - pinned https host checked above
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            if _JOBS.get(job, {}).get("cancel"):
                raise EngineError("cancelled")
            fh.write(chunk)
            digest.update(chunk)
            got += len(chunk)
            if got > size + (1 << 20):
                raise EngineError(f"{dest.name} is larger than pinned; discarded")
            _JOBS[job].update(bytes=done_before + got, percent=int(100 * (done_before + got) / max(1, total)))
    if got != size or digest.hexdigest() != sha:
        tmp.unlink(missing_ok=True)
        raise EngineError(f"{dest.name} did not match the pinned SHA-256, so it was discarded")
    tmp.replace(dest)


def _part(repo: str, revision: str, root: Path, files: dict[str, Any]) -> dict[str, Any]:
    need = {rel: m for rel, m in files.items() if not ((root / rel).is_file() and (root / rel).stat().st_size == int(m["size"]))}
    return {"repo": repo, "revision": revision, "root": root, "files": files, "missing": need,
            "bytes": sum(int(m["size"]) for m in need.values())}


def _voice_parts(engine: str, want: list[str]) -> list[dict[str, Any]]:
    v = voices()["engines"]
    if engine == "parler":
        par = v["parler"]
        return [_part(par["repo"], par["revision"], models_root() / par["id"], par["files"]),
                _part(par["tokenizer"]["repo"], par["tokenizer"]["revision"], models_root() / par["tokenizer"]["id"], par["tokenizer"]["files"])]
    if engine == "canora":
        known = {n: (code, m) for code, m in v["canora"]["models"].items() for n in m["voices"]}
    else:
        known = {n: ("", m) for n, m in v["piper"]["voices"].items()}
    if not want:
        raise EngineError(f"say which {engine} voices to fetch, for example voices=[\"{sorted(known)[0]}\"] "
                          "(director_voices lists every language, accent and voice)")
    unknown = [n for n in want if n not in known]
    if unknown:
        raise EngineError(f"unknown {engine} voice(s): {', '.join(unknown)}. Stock voices only (no cloning): {', '.join(sorted(known))}")
    if engine == "piper":
        pv = v["piper"]
        files: dict[str, Any] = {}
        for n in want:
            files.update(pv["voices"][n]["files"])
        return [_part(pv["repo"], pv["revision"], models_root() / pv["id"], files)]
    parts: dict[str, dict[str, Any]] = {}
    for n in want:
        code, m = known[n]
        files = parts.setdefault(code, {"m": m, "files": {r: x for r, x in m["files"].items() if not r.startswith("voices/")}})["files"]
        files[f"voices/{n}.pt"] = m["files"][f"voices/{n}.pt"]
    return [_part(x["m"]["repo"], x["m"]["revision"], models_root() / x["m"]["id"], x["files"]) for x in parts.values()]


def plan_download(engine: str, size: str = "", voices: list[str] | None = None) -> dict[str, Any]:
    gate(engine)
    want = [str(x).split(":", 1)[-1].split("#", 1)[0] for x in (voices or [])]
    if engine in VISUAL_ENGINES:
        if not size:
            from mewlith import director_visuals

            size = director_visuals.pick()["quants"].get(engine) or visual_quants(engine)[0]
        parts = _visual_parts(engine, size)
    elif engine in ("canora", "piper", "parler"):
        parts = _voice_parts(engine, want)
    else:
        entry, root, files = _entry(engine, size)
        todo = dict(files)
        if engine == "kokoro":
            if not want:
                want = sorted({v["voice"] for v in entry["languages"].values()})
            unknown = [v for v in want if v not in entry["voices"]]
            if unknown:
                raise EngineError(f"unknown Kokoro voice(s): {', '.join(unknown)}. Stock voices only (no cloning): "
                                  f"{', '.join(sorted(entry['voices']))}")
            todo.update({f"voices/{v}.pt": entry["voices"][v] for v in want})
        parts = [_part(entry["repo"], entry["revision"], root, todo)]
    first = parts[0]
    return {"engine": engine, "size": size, "parts": parts, "root": first["root"], "repo": first["repo"],
            "revision": first["revision"], "files": first["files"],
            "missing": {k: v for pt in parts for k, v in pt["missing"].items()},
            "bytes": sum(pt["bytes"] for pt in parts), "gated": engine == "parler",
            "gated_missing": [pt for pt in parts if pt.get("gated") and pt["missing"]]}


def offline_message() -> str:
    """Why nothing is downloaded, and exactly where to switch it (the environment variable wins over Settings)."""
    env = (os.environ.get("MEWLITH_OFFLINE") or os.environ.get("AUTOMOTO_OFFLINE") or "").strip()
    where = (f"It is switched on by MEWLITH_OFFLINE={env} in your .env file (or environment), which wins over the Settings switch: "
             "set MEWLITH_OFFLINE=0 there and restart Mewlith" if env else
             "Switch it off in Settings > Offline AI > Offline only (or put MEWLITH_OFFLINE=0 in your .env file and restart Mewlith)")
    return ("Offline mode is on, so nothing is downloaded. " + where + ", ask for the download again, then switch offline mode back on: "
            "after the download everything runs with no internet. Or copy the files in by hand on any computer: "
            "the copyable commands and SHA-256 checksums are below (and in director_engines).")


def download(engine: str, size: str = "", voices: list[str] | None = None) -> dict[str, Any]:
    """Start (or report) the pinned download. Refused in offline mode and for gated repos (manual steps instead)."""
    from mewlith import local_llm

    plan = plan_download(engine, size, voices)
    job = f"{engine}:{plan['size'] or size}" if engine in ("whisper", *VISUAL_ENGINES) else engine
    if not plan["missing"]:
        return {"job": job, "state": "done", "percent": 100, "message": "already downloaded and the right size"}
    gated_note = ""
    if plan["gated_missing"]:
        gated_note = (f"{visual_models()[engine]['name']} is free (Apache-2.0), but Hugging Face asks each person to sign in and "
                      "accept its terms once, so Mewlith does not fetch that part for you. Follow these steps with your own "
                      "account:\n\n" + manual_steps(engine, plan["size"], voices, only_gated=True))
        plan["parts"] = [pt for pt in plan["parts"] if not pt.get("gated")]
        plan["bytes"] = sum(pt["bytes"] for pt in plan["parts"])
        if not plan["bytes"]:
            raise EngineError(gated_note)
    if plan["gated"]:
        raise EngineError("Indic Parler-TTS is free (Apache-2.0) but Hugging Face asks each person to sign in and accept its terms "
                          "once, so Mewlith does not fetch it for you. Follow these steps with your own account:\n\n"
                          + manual_steps(engine, size, voices))
    if local_llm.offline():
        raise EngineError(offline_message() + "\n\n" + manual_steps(engine, plan["size"], voices))
    with _LOCK:
        cur = _JOBS.get(job)
        if cur and cur.get("state") == "downloading":
            return {k: v for k, v in cur.items() if k != "cancel"}
        _JOBS[job] = {"job": job, "state": "downloading", "percent": 0, "bytes": 0, "total": plan["bytes"], "error": None}

    def run() -> None:
        done = 0
        try:
            for pt in plan["parts"]:
                for rel, m in pt["missing"].items():
                    url = _url(pt["repo"], pt["revision"], rel)
                    _check_url(url, pt["repo"], pt["revision"])
                    _fetch(url, pt["root"] / rel, m["sha256"], int(m["size"]), job, done, plan["bytes"])
                    done += int(m["size"])
                (pt["root"] / ".pin.json").write_text(json.dumps({"repo": pt["repo"], "revision": pt["revision"],
                                                                   "checked": time.strftime("%Y-%m-%d")}), encoding="utf-8")
            _JOBS[job].update(state="done", percent=100)
        except Exception as exc:  # noqa: BLE001 - shown to the person
            _JOBS[job].update(state="error", error=str(exc)[:300])

    threading.Thread(target=run, daemon=True, name=f"director-pull-{job}").start()
    out = {k: v for k, v in _JOBS[job].items() if k != "cancel"}
    return {**out, "message": gated_note} if gated_note else out


def jobs() -> list[dict[str, Any]]:
    return [{k: v for k, v in j.items() if k != "cancel"} for j in _JOBS.values()]


# -- copyable steps -------------------------------------------------------------------------------
def _mb(n: int) -> str:
    return f"{n / 1e6:,.0f} MB" if n >= 1e6 else f"{n / 1e3:,.0f} kB"


def install_steps() -> str:
    """Copyable commands to set up the Director environment with the engines (each block gets a copy button)."""
    k = next(x for x in pins()["packages"] if x["name"].startswith("en_core_web_sm"))
    spacy_url = ("https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/"
                 f"en_core_web_sm-3.8.0-py3-none-any.whl#sha256={k['sha256']}")
    pkgs = f'{KOKORO_PIP} {WHISPER_PIP} "en_core_web_sm @ {spacy_url}"'
    win_env = r"%USERPROFILE%\.mewlith\director\env"
    data = str(home.home())
    note = ("" if data.replace("\\", "/").endswith("/.mewlith") else
            f"\n(Your Mewlith data folder is `{data}`: use `{env_dir()}` instead of the folder below.)\n")
    return "\n".join([
        "### Set up the narration and captions engines (once, free)", note,
        "Kokoro needs **Python 3.10, 3.11 or 3.12**. These commands make a separate Director environment, so "
        "Mewlith's own Python is not changed. They download about 1-3 GB of Python packages (PyTorch is the big one).", "",
        "**Windows** (Command Prompt; install Python 3.12 first if `py -3.12` is missing: `winget install Python.Python.3.12`):", "",
        "```bat", f'py -3.12 -m venv "{win_env}"', "```", "",
        "```bat", f'"{win_env}\\Scripts\\python.exe" -m pip install {pkgs}', "```", "",
        "**macOS / Linux** (install Python 3.12 first if needed: `brew install python@3.12` or your package manager):", "",
        "```bash", "python3.12 -m venv ~/.mewlith/director/env", "```", "",
        "```bash", f"~/.mewlith/director/env/bin/python -m pip install {pkgs}", "```", "",
        "Captions only (any Python 3.9 or newer, also Mewlith's own):", "",
        "```bash", f"python -m pip install {WHISPER_PIP}", "```", "",
        "Japanese narration also needs `misaki[ja]`, Mandarin needs `misaki[zh]` (add them to the same pip line). "
        "With an NVIDIA GPU, faster-whisper's GPU mode also needs NVIDIA's cuBLAS and cuDNN "
        "(`python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*` in the same environment); without them captions "
        "run on the CPU automatically.", "",
        "### More languages and accents (optional, free)", "",
        "**Romanian, Ukrainian, Arabic (MSA), Mexican Spanish, Scottish and other British accents** (Piper voices; Piper "
        "is GPL-3.0 and runs as its own program):", "",
        "```bat", f'"{win_env}\\Scripts\\python.exe" -m pip install {PIPER_PIP}', "```", "",
        "```bash", f"~/.mewlith/director/env/bin/python -m pip install {PIPER_PIP}", "```", "",
        "**Polish, German, French, Spain Spanish, Portuguese (Portugal), Russian, Dutch, Turkish, Norwegian, Korean** "
        "(Canora voices) need the eSpeak NG program (GPL-3.0, run as its own program):", "",
        "```bat", "winget install --id eSpeak-NG.eSpeak-NG -e", "```", "",
        "```bash", "brew install espeak-ng    # macOS;  Linux: sudo apt install espeak-ng", "```", "",
        "**Bangla and more Hindi voices** (Indic Parler-TTS, about 1 GB of extra packages; it needs transformers 4.46.1, "
        "which Kokoro also accepts):", "",
        "```bat", f'"{win_env}\\Scripts\\python.exe" -m pip install {PARLER_PIP}', "```", "",
        "```bash", f"~/.mewlith/director/env/bin/python -m pip install {PARLER_PIP}", "```", "",
        "Then run `director_engines` again: it should say the engines are installed, and `director_voices` shows "
        "every language and accent."])


def _sum_line(rel: str, m: dict[str, Any]) -> str:
    return f"{m['sha256']}  {rel}" if "sha256" in m else f"git blob {m['git_sha1']}  {rel}"


def manual_steps(engine: str, size: str = "", voices: list[str] | None = None, *, only_gated: bool = False) -> str:
    """Copyable download commands with the pinned checksums, for a computer with offline mode on (or no app download)."""
    plan = plan_download(engine, size, voices)
    size = plan["size"] or size
    if only_gated:
        plan["parts"] = [pt for pt in plan["parts"] if pt.get("gated")]
        plan["missing"] = {k: v for pt in plan["parts"] for k, v in pt["missing"].items()}
        plan["bytes"] = sum(pt["bytes"] for pt in plan["parts"])
    lines = [f"### Copy the {engine}{' ' + size if size else ''} files in by hand ({_mb(plan['bytes'])} still missing)", "",
             "Put each file in the folder shown (keep the sub-folders), then check its checksum matches. "
             "Download on any computer and copy the folder across if this one stays offline.", ""]
    if not plan["missing"]:
        return "\n".join(lines[:1] + ["", "Nothing missing: every pinned file is there."])
    sh: list[str] = []
    ps: list[str] = []
    sums: list[str] = []
    for pt in plan["parts"]:
        if not pt["missing"]:
            continue
        root = pt["root"]
        sh.append(f'mkdir -p "{root.as_posix()}"')
        ps.append(f'New-Item -ItemType Directory -Force "{root}" | Out-Null')
        if pt.get("gated") or (plan["gated"] and pt["repo"] == plan["repo"]):
            names = " ".join(pt["missing"])
            label = "Indic Parler-TTS" if engine == "parler" else visual_models()[engine]["name"]
            lines += [f"**{label} is gated:** sign in to Hugging Face and accept the terms once at "
                      f"https://huggingface.co/{pt['repo']} (free; Apache-2.0). Then, on the computer that will download "
                      "(your own token stays with you: Mewlith never sees it):", "",
                      "```bash", 'python -m pip install -U "huggingface_hub[cli]"', "hf auth login", "```", ""]
            sh.append(f'hf download {pt["repo"]} {names} --revision {pt["revision"]} --local-dir "{root.as_posix()}"')
            ps.append(f'hf download {pt["repo"]} {names} --revision {pt["revision"]} --local-dir "{root}"')
        else:
            for rel in pt["missing"]:
                url = _url(pt["repo"], pt["revision"], rel)
                sh.append(f'curl -L --fail --create-dirs -o "{(root / rel).as_posix()}" "{url}"')
                ps.append(f'curl.exe -L --fail --create-dirs -o "{root / rel}" "{url}"')
        sums += [_sum_line(rel, m) for rel, m in pt["missing"].items()]
    lines += ["**macOS / Linux:**", "", "```bash", *sh, "```", "", "**Windows (PowerShell):**", "", "```powershell", *ps, "```", "",
              "Expected SHA-256 (compare with `shasum -a 256 <file>` or `Get-FileHash <file>`; a git blob id is checked "
              "by the narration's `--verify` run):", "", "```text", *sums, "```"]
    return "\n".join(lines)


def _local_names() -> str:
    return ", ".join(e["name"] for e in voices()["locales"].values() if e["status"] == "local")


def status_markdown() -> str:
    """Everything the person needs, in one copy-friendly report: engines, models, the pick for this computer, steps."""
    p = pins()
    inst = installed()
    rec = recommend()
    py, source = engine_python()
    info = python_info(py)
    size = rec["whisper"]["size"]
    out = ["# Narration and auto-captions on this computer", "",
           f"- Engine Python: `{py}` ({source})" + (f", Python {info['version']}" if info.get("version") else ", not usable: " + str(info.get("error", ""))[:120]),
           f"- Kokoro engine (narration, Apache-2.0): {'installed' if info.get('kokoro') else 'not installed'}"
           + ("" if info.get("kokoro_python_ok", True) else " - this Python is too new for Kokoro (needs 3.10-3.12): use the Director environment below"),
           f"- faster-whisper engine (captions, MIT): {'installed' if info.get('faster_whisper') else 'not installed'}",
           f"- Kokoro-82M weights: {'downloaded' if inst['kokoro']['model'] else 'not downloaded'}; stock voices here: "
           + (", ".join(inst["kokoro"]["voices"]) or "none"),
           "- Whisper models here: " + (", ".join(s for s, ok in inst["whisper"].items() if ok) or "none"),
           f"- Best for this computer: Whisper **{size}** on {rec['whisper']['device']} ({rec['whisper']['compute_type']}) - {rec['whisper']['why']}. "
           f"Kokoro on {rec['kokoro']['device']}.",
           f"- More voices: Piper {'installed' if info.get('piper') else 'not installed'} ({len(inst['piper'])} voice(s) here), "
           f"Canora {len(inst['canora'])} voice(s) here, Indic Parler-TTS {'ready' if inst['parler'] and info.get('parler') else 'not set up'}.",
           f"- Languages and accents spoken locally: {_local_names()}. Accents with no licensed local voice (Egyptian, "
           "Levantine, Maghrebi, Iraqi and Gulf Arabic, Canadian French) get copyable lines and free-first options instead "
           "(`director_voices` lists them all; `director_voice_options` checks a script).",
           f"- Captions: {p['whisper']['languages']}.", "",
           "Downloads are pinned: exact revision and SHA-256 per file from huggingface.co; a file that does not match is discarded. "
           "After that everything runs offline.",
           "Licence gate: every engine is checked against the engine registry before it runs or downloads "
           "(INCLUDE runs; COND only after you accept its conditions; EXCLUDE is refused). "
           + ("Registry: " + ", ".join(f"{e} {registry().entry(e)['verdict']}" for e in ENGINES) + "."
              if registry().mode() == "registry" else "Built-in engine list in use (MEWLITH_ENGINE_REGISTRY=legacy).")]
    jl = jobs()
    if jl:
        out += ["", "Downloads: " + "; ".join(f"{j['job']} {j['state']} {j.get('percent', 0)}%" + (f" ({j['error']})" if j.get("error") else "") for j in jl)]
    if not (info.get("kokoro") and info.get("faster_whisper")):
        out += ["", install_steps()]
    if not inst["kokoro"]["model"]:
        out += ["", f"Kokoro-82M: about {_mb(plan_download('kokoro')['bytes'])} with the default voice per language. "
                "Ask me to download it (`director_models_download engine=kokoro`), or copy it in:", "", manual_steps("kokoro")]
    if not inst["whisper"][size]:
        out += ["", f"Whisper {size}: about {_mb(plan_download('whisper', size)['bytes'])}. Ask me to download it "
                f"(`director_models_download engine=whisper size={size}`), or copy it in:", "", manual_steps("whisper", size)]
    return "\n".join(out)
