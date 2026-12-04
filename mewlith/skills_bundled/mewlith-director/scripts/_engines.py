"""Pinned local engines for narration (Kokoro) and auto-captions (faster-whisper): shared helpers (stdlib only).

The pins (repo, revision, every file's size and SHA-256) live in ../data/engines.json. The engine scripts
never download anything: they load the files from --models-dir and run with Hugging Face's offline
switches on, so a run works with no network once the files are there. Downloads are a separate,
approval-gated step in the app (or the copyable manual commands it prints).
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import wave
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "engines.json"
# Exit codes shared by the engine scripts. Each outcome has its own number, so a crash (Python's 1) is never
# mistaken for a result: 2 bad input, 3 consent refused (consent_gate), 4 no font (burn_captions).
NOT_COVERED = 5     # narrate.py: some lines have no local voice (the fallback options were printed)
NO_ENGINE = 6       # the Python package or the pinned model files are missing (install steps were printed)
SCRIPT_MISMATCH = 7  # transcribe.py: the speech does not match the script (captions were still written)
ENGINE_FAILED = 8   # the engine started but failed while working (message printed; nothing half-written)


def pins() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def offline_env() -> None:
    """Never let a library reach the network: the pinned files are already on disk."""
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE"):
        os.environ[k] = "1"
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def git_sha1(path: Path) -> str:
    """Git's blob id (for small files of gated repos, where the Hub publishes no SHA-256)."""
    h = hashlib.sha1(f"blob {path.stat().st_size}\0".encode(), usedforsecurity=False)
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def file_ok(path: Path, meta: dict) -> bool:
    if "sha256" in meta:
        return sha256(path) == meta["sha256"]
    return git_sha1(path) == meta["git_sha1"]


def check_files(root: Path, files: dict, *, deep: bool = False) -> list[str]:
    """Problems with the pinned files under root (missing, wrong size, or with deep=True wrong checksum)."""
    bad = []
    for rel, meta in files.items():
        p = root / rel
        if not p.is_file():
            bad.append(f"missing {rel}")
        elif p.stat().st_size != int(meta["size"]):
            bad.append(f"wrong size {rel}")
        elif deep and not file_ok(p, meta):
            bad.append(f"checksum mismatch {rel}")
    return bad


def die(msg: str, code: int = 2) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def to_floats(audio) -> list[float]:
    """A torch tensor, numpy array or plain list of samples -> list of floats."""
    if audio is None:
        return []
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu()
    if hasattr(audio, "numpy"):
        audio = audio.numpy()
    if hasattr(audio, "reshape") and hasattr(audio, "tolist"):
        audio = audio.reshape(-1).tolist()
    return [float(x) for x in audio]


def write_wav(path: Path, samples: list[float], rate: int) -> float:
    """Mono 16-bit PCM WAV. Returns the duration in seconds."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = (max(-1.0, min(1.0, s)) for s in samples)
    data = struct.pack(f"<{len(samples)}h", *(int(round(s * 32767)) for s in clipped))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)
    return len(samples) / float(rate)
