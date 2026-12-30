"""Built-in offline models: GGUF files run by a pinned llama.cpp ``llama-server``.

Nothing here asks the user to install Ollama, Python, or llama.cpp. The first download
fetches the pinned runtime (and the chosen model) from the internet. After that, chat
uses only files already on this computer.

Full Moonshot Kimi K2 is listed so the size is honest, and it is not offered as a
download: the Q4 weights are hundreds of gigabytes. Smaller Kimi variants are.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO

from mewlith import home

RUNTIME_TAG = "b12360"
RUNTIME_REPO = "https://github.com/ggml-org/llama.cpp/releases/download/b12360"
# GitHub release asset digests for llama.cpp b12360 CPU builds (13 Nov 2026).
_ASSETS: dict[tuple[str, str], tuple[str, str]] = {
    ("win32", "AMD64"): ("llama-b12360-bin-win-cpu-x64.zip",
                         "eae1726047e0eaa707b1302929d196c999b96c2f243b21aea6e93bcebacc4e17"),
    ("win32", "ARM64"): ("llama-b12360-bin-win-cpu-arm64.zip",
                         "269794d34c6d8f5c827f4558442ee28ae07b03a5daf64da8ce112ea477bef4fc"),
    ("darwin", "arm64"): ("llama-b12360-bin-macos-arm64.tar.gz",
                          "e815561e9621c606388d4538101d56fcf317cdec6ce8f2bbd1bf14f0df29925e"),
    ("darwin", "x86_64"): ("llama-b12360-bin-macos-x64.tar.gz",
                           "ed329ff7f4048dbfbc401909926a6c6f49114fc7cb7860ed9c7976fadcc11a34"),
    ("linux", "x86_64"): ("llama-b12360-bin-ubuntu-x64.tar.gz",
                          "b60dc211e4ba206bb04bbc9eb06294364c43d0aab8fc308c44a361477466ba4c"),
    ("linux", "aarch64"): ("llama-b12360-bin-ubuntu-arm64.tar.gz",
                           "a8e2783d74e3e77c4f5e31fbe88e6365c98dffbeb203a1031737121764b62a2a"),
    # Vulkan builds: GPU offload with only the graphics driver installed (NVIDIA incl. RTX 50, AMD, Intel Arc).
    # Digests from the GitHub release API for b12360 (3 Dec 2026).
    ("win32", "AMD64", "vulkan"): ("llama-b12360-bin-win-vulkan-x64.zip",
                                   "42a6f9df608b99c1c83fcaf77284a516e3f167b32a4690f4e4e364c377547055"),
    ("win32", "ARM64", "vulkan"): ("llama-b12360-bin-win-vulkan-arm64.zip",
                                   "e126f9990ae79a1c039d3d4c67bed55c1abbbc5d392a551e3385b36035f9255f"),
    ("linux", "x86_64", "vulkan"): ("llama-b12360-bin-ubuntu-vulkan-x64.tar.gz",
                                    "2133682fba36e101ec1059ee646287bd1768916d3d0479fa4d6135f40f02e309"),
    ("linux", "aarch64", "vulkan"): ("llama-b12360-bin-ubuntu-vulkan-arm64.tar.gz",
                                     "e475abf45095ebf3db483c0bfe1a7e258881dee5c1efc8ec767158653bce459c"),
    # More GPU builds from the same pinned release (digests from the GitHub release API, 11 Dec 2026).
    # The Automatic choice (offline_tune.plan) picks one per computer; the CPU build is always the last resort.
    ("win32", "AMD64", "cuda-13.5"): ("llama-b12360-bin-win-cuda-13.5-x64.zip",
                                      "aa6a78dea72b14335249175da1765fef63ae30e9d9920e8457a2783dce8654a9"),
    ("win32", "AMD64", "cuda-12.4"): ("llama-b12360-bin-win-cuda-12.4-x64.zip",
                                      "70c0a244acf39f2f3fd8975a8447884e03fd35f499bf7dc284113845e894c382"),
    ("win32", "AMD64", "rocm"): ("llama-b12360-bin-win-rocm-10.0-x64.zip",
                                 "67e52106b5c8585936d48ac4cf9e92c0bdc01784e70da287d044d6d835ca0d56"),
    ("win32", "AMD64", "sycl"): ("llama-b12360-bin-win-sycl-x64.zip",
                                 "92d0269b6d190df364d3fef3eb0361b1f32d76c38bb99b628a0b84e3e3375635"),
    ("win32", "AMD64", "openvino"): ("llama-b12360-bin-win-openvino-2026.4.1-x64.zip",
                                     "55a8ff2b1727ecc5f978695769066ee9960e73a668434cb76822803df1fb6301"),
    ("win32", "ARM64", "opencl-adreno"): ("llama-b12360-bin-win-opencl-adreno-arm64.zip",
                                          "2fdb95352bce5fd650b897e941604dd6edb1e554d3bc882d344813ed99c171be"),
    ("linux", "x86_64", "cuda-13.5"): ("llama-b12360-bin-ubuntu-cuda-13.5-x64.tar.gz",
                                       "e566d6e13019798ecea3a81c7d33783099b89d94dd4e72dfc379af5fde0566ad"),
    ("linux", "x86_64", "cuda-12.8"): ("llama-b12360-bin-ubuntu-cuda-12.8-x64.tar.gz",
                                       "1874218dad4a58b5187e01a65de1cdb68218d93a510bca59a976ccb47fafed85"),
    ("linux", "aarch64", "cuda-13.5"): ("llama-b12360-bin-ubuntu-cuda-13.5-arm64.tar.gz",
                                        "77bfa8d0966c7d7490b3dd52e7c4255613738d960c278f6b719b0c344121c305"),
    ("linux", "x86_64", "rocm"): ("llama-b12360-bin-ubuntu-rocm-10.0-x64.tar.gz",
                                  "fc3ddf64f9a5f7697754d156f36ac9efc419d7f571f7f07b3048f66bbc18d187"),
    ("linux", "x86_64", "sycl"): ("llama-b12360-bin-ubuntu-sycl-fp16-x64.tar.gz",
                                  "742708b5cc414ba3528e9ef11d14dee2b35a72d53f8c4c57e06127ab6ec510ea"),
    ("linux", "x86_64", "openvino"): ("llama-b12360-bin-ubuntu-openvino-2026.4.1-x64.tar.gz",
                                      "3532dce9d26829cee9aedaaeb6a1752c3c10086f6610ece19ffaf729043d00d2"),
}
# CUDA builds need NVIDIA's CUDA runtime DLLs/libraries next to llama-server. They are a second pinned file.
_EXTRAS: dict[tuple[str, str, str], tuple[str, str]] = {
    ("win32", "AMD64", "cuda-13.5"): ("cudart-llama-bin-win-cuda-13.5-x64.zip",
                                      "c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba"),
    ("win32", "AMD64", "cuda-12.4"): ("cudart-llama-bin-win-cuda-12.4-x64.zip",
                                      "8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6"),
    ("linux", "x86_64", "cuda-13.5"): ("cudart-llama-b12360-bin-ubuntu-cuda-13.5-x64.tar.gz",
                                       "066423c40e87fcaa01dd1631ca48376be7b04123da1b732117cd74b004046de4"),
    ("linux", "x86_64", "cuda-12.8"): ("cudart-llama-b12360-bin-ubuntu-cuda-12.8-x64.tar.gz",
                                       "be7ec0dba5eac064460b34c02e4010deb14eb8bfba95ae9b508ae4c0a1983b5f"),
    ("linux", "aarch64", "cuda-13.5"): ("cudart-llama-b12360-bin-ubuntu-cuda-13.5-arm64.tar.gz",
                                        "9e85247f3f47280d48b3ce8cbafc5e59d7eaa16375a95b811f80ae90932f92e2"),
}
_GPU_DIRS = tuple(sorted({key[2] for key in _ASSETS if len(key) == 3}))
_ID = re.compile(r"^[a-z][a-z0-9.-]{0,48}$")
_CUSTOM = re.compile(r"^custom-[a-z0-9-]{1,40}$")
_MAGIC = b"GGUF"
_MAX_GGUF = 80 * 1024 ** 3
_JOBS: dict[str, dict[str, Any]] = {}
_JOB_CONTROLS: dict[str, dict[str, threading.Event]] = {}
_LOCK = threading.Lock()
_PREWARM_STARTED = False
_PROC: subprocess.Popen[Any] | None = None
_PROC_PORT: int | None = None
_PROC_MODEL: str | None = None
_LAST_USED = 0.0
_WATCH_STARTED = False
_GEN_CANCEL = threading.Event()
_ACTIVE_RESP: Any = None
_LOAD: dict[str, Any] = {"state": "idle", "model": None, "percent": 0, "attempt": "", "note": ""}
_LAST_FAIL: dict[str, str] = {}
_SHAPES: dict[tuple[str, int], Any] = {}
_HELP_CACHE: dict[tuple[str, int], frozenset[str]] = {}


@dataclass(frozen=True)
class GGUFModel:
    id: str
    family: str
    label: str
    repo: str
    filename: str
    download_gb: float
    min_ram_gb: float
    comfort_ram_gb: float
    params: str
    tools: bool
    note: str
    license: str
    downloadable: bool = True
    score: int = 0          # quality tie-break among models of the same size (higher is better)
    draft: str = ""         # a small same-tokenizer catalog model that speeds this one up (speculative decoding)
    checked: str = ""       # date the size and licence were checked against the source repo


# Sizes are the Q4_K_M files named below (checked against the Hugging Face repos, Nov 2026).
CATALOG: tuple[GGUFModel, ...] = (
    GGUFModel(
        "kimi-k2", "Kimi", "Kimi K2 (full, about 1 trillion parameters)",
        "bartowski/moonshotai_Kimi-K2-Instruct-0905-GGUF", "",
        624, 640, 640, "~1T MoE", True,
        "Moonshot's full Kimi K2, even as Q4, is about 624 GB and is split across many files. "
        "A normal PC cannot run it. Use a smaller Kimi row instead.",
        "Modified MIT (Moonshot Kimi K2)", downloadable=False,
    ),
    GGUFModel(
        "kimi-vl-a3b", "Kimi", "Kimi-VL A3B Thinking (Q4)",
        "ggml-org/Kimi-VL-A3B-Thinking-2506-GGUF", "Kimi-VL-A3B-Thinking-2506-Q4_K_M.gguf",
        10.0, 16, 24, "16B, about 3B active", True,
        "Moonshot's open Kimi-VL model. About 16 billion parameters with about 3 billion active, "
        "quantised to Q4_K_M. Text chat works offline. This download does not include the separate "
        "image projector, so pictures are not understood.",
        "MIT (Moonshot Kimi-VL)", score=-10,
    ),
    GGUFModel(
        "kimi-k2-distill-32b", "Kimi", "Kimi K2 thinking distill, 32B (Q4)",
        "mradermacher/Qwen3-32B-Kimi-K2-Thinking-Distill-GGUF",
        "Qwen3-32B-Kimi-K2-Thinking-Distill.Q4_K_M.gguf",
        19.9, 32, 40, "32B distill", True,
        "A community distill of Kimi K2's thinking style into Qwen3 32B. It is not Moonshot's "
        "original trillion-parameter weights. Q4_K_M is about 20 GB and wants about 32 GB of memory.",
        "Community quant of a Qwen3 distill",
    ),
    GGUFModel(
        "qwen3-8b", "Qwen", "Qwen3 8B (Q4)",
        "Qwen/Qwen3-8B-GGUF", "Qwen3-8B-Q4_K_M.gguf",
        5.0, 10, 16, "8B", True,
        "Qwen's official Qwen3 8B, Q4_K_M (5.03 GB). Strong at reasoning, writing and tool steps. "
        "Fits fully on an 8 GB graphics card.",
        "Apache-2.0", score=3, checked="2026-12-03", draft="qwen3-0.6b",
    ),
    GGUFModel(
        "qwen3-4b", "Qwen", "Qwen3 4B (Q4)",
        "Qwen/Qwen3-4B-GGUF", "Qwen3-4B-Q4_K_M.gguf",
        2.5, 6, 8, "4B", True,
        "Qwen's official Qwen3 4B, Q4_K_M (2.50 GB). A capable everyday model for 8 GB laptops.",
        "Apache-2.0", score=3, checked="2026-12-03", draft="qwen3-0.6b",
    ),
    GGUFModel(
        "qwen3-0.6b", "Qwen", "Qwen3 0.6B (Q8)",
        "Qwen/Qwen3-0.6B-GGUF", "Qwen3-0.6B-Q8_0.gguf",
        0.6, 2, 4, "0.6B", True,
        "Qwen's official Qwen3 0.6B, Q8_0 (639 MB). Tiny and quick. With it downloaded, Qwen3 4B and 8B answer "
        "faster: the engine uses it to guess the next words (speculative decoding).",
        "Apache-2.0", score=1, checked="2026-12-11",
    ),
    GGUFModel(
        "qwen2.5-0.5b", "Qwen", "Qwen 2.5 0.5B Instruct (Q4)",
        "Qwen/Qwen2.5-0.5B-Instruct-GGUF", "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        0.4, 2, 4, "0.5B", True,
        "Tiny and fast. Fine for short chats. Weak at long tasks.",
        "Apache-2.0",
    ),
    GGUFModel(
        "qwen2.5-1.5b", "Qwen", "Qwen 2.5 1.5B Instruct (Q4)",
        "Qwen/Qwen2.5-1.5B-Instruct-GGUF", "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        1.1, 4, 6, "1.5B", True,
        "Small and quick. Suitable for simple writing and short tasks.",
        "Apache-2.0", draft="qwen2.5-0.5b",
    ),
    GGUFModel(
        "qwen2.5-3b", "Qwen", "Qwen 2.5 3B Instruct (Q4)",
        "Qwen/Qwen2.5-3B-Instruct-GGUF", "qwen2.5-3b-instruct-q4_k_m.gguf",
        2.0, 6, 8, "3B", True,
        "A practical everyday model on a laptop CPU.",
        "Apache-2.0", draft="qwen2.5-0.5b",
    ),
    GGUFModel(
        "qwen2.5-7b", "Qwen", "Qwen 2.5 7B Instruct (Q4)",
        "bartowski/Qwen2.5-7B-Instruct-GGUF", "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        4.7, 8, 16, "7B", True,
        "Stronger writing and tool steps. Tight on 8 GB; 16 GB is comfortable.",
        "Apache-2.0", draft="qwen2.5-0.5b",
    ),
    GGUFModel(
        "llama-3.2-1b", "Llama", "Llama 3.2 1B Instruct (Q4)",
        "bartowski/Llama-3.2-1B-Instruct-GGUF", "Llama-3.2-1B-Instruct-Q4_K_M.gguf",
        0.8, 4, 6, "1B", True,
        "Meta's small Llama 3.2. Short chats and simple tasks.",
        "Llama 3.2 Community License",
    ),
    GGUFModel(
        "llama-3.2-3b", "Llama", "Llama 3.2 3B Instruct (Q4)",
        "bartowski/Llama-3.2-3B-Instruct-GGUF", "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
        2.0, 6, 8, "3B", True,
        "A small Llama that can follow everyday instructions.",
        "Llama 3.2 Community License", draft="llama-3.2-1b",
    ),
    GGUFModel(
        "llama-3.1-8b", "Llama", "Llama 3.1 8B Instruct (Q4)",
        "bartowski/Meta-Llama-3.1-8B-Instruct-GGUF", "Meta-Llama-3.1-8B-Instruct-Q4_K_M.gguf",
        4.9, 10, 16, "8B", True,
        "A stronger general Llama. Needs about 16 GB to feel comfortable.",
        "Llama 3.1 Community License", draft="llama-3.2-1b",
    ),
    GGUFModel(
        "mistral-7b", "Mistral", "Mistral 7B Instruct v0.3 (Q4)",
        "bartowski/Mistral-7B-Instruct-v0.3-GGUF", "Mistral-7B-Instruct-v0.3-Q4_K_M.gguf",
        4.4, 8, 16, "7B", True,
        "Mistral's 7B instruct model, Q4_K_M. Solid writing on a 16 GB PC.",
        "Apache-2.0",
    ),
    GGUFModel(
        "gemma-3-1b", "Gemma", "Gemma 3 1B (Q4)",
        "bartowski/google_gemma-3-1b-it-GGUF", "google_gemma-3-1b-it-Q4_K_M.gguf",
        0.8, 4, 6, "1B", False,
        "Google's small Gemma 3. Good for short chats. Tool steps use the slower text format.",
        "Gemma Terms of Use",
    ),
    GGUFModel(
        "gemma-3-4b", "Gemma", "Gemma 3 4B (Q4)",
        "bartowski/google_gemma-3-4b-it-GGUF", "google_gemma-3-4b-it-Q4_K_M.gguf",
        3.3, 8, 12, "4B", False,
        "A larger Gemma 3. Better writing than the 1B, still no native tool calling.",
        "Gemma Terms of Use",
    ),
    GGUFModel(
        "deepseek-r1-1.5b", "DeepSeek", "DeepSeek R1 distill Qwen 1.5B (Q4)",
        "bartowski/DeepSeek-R1-Distill-Qwen-1.5B-GGUF", "DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf",
        1.1, 4, 6, "1.5B distill", True,
        "A small reasoning distill. Slower per answer because it thinks, and weaker than the 8B.",
        "MIT",
    ),
    GGUFModel(
        "deepseek-r1-8b", "DeepSeek", "DeepSeek R1 distill Llama 8B (Q4)",
        "bartowski/DeepSeek-R1-Distill-Llama-8B-GGUF", "DeepSeek-R1-Distill-Llama-8B-Q4_K_M.gguf",
        4.9, 10, 16, "8B distill", True,
        "A stronger reasoning distill. Expect slower answers on a CPU.",
        "MIT",
    ),
    GGUFModel(
        "phi-3.5-mini", "Phi", "Phi-3.5 mini Instruct (Q4)",
        "bartowski/Phi-3.5-mini-instruct-GGUF", "Phi-3.5-mini-instruct-Q4_K_M.gguf",
        2.4, 6, 8, "3.8B", True,
        "Microsoft's small Phi-3.5. A good fit for an 8 GB laptop.",
        "MIT",
    ),
    GGUFModel(
        "phi-4-mini", "Phi", "Phi-4 mini Instruct (Q4)",
        "bartowski/microsoft_Phi-4-mini-instruct-GGUF", "microsoft_Phi-4-mini-instruct-Q4_K_M.gguf",
        2.5, 6, 8, "3.8B", True,
        "Microsoft's newer small Phi. Similar size to Phi-3.5 mini.",
        "MIT",
    ),
)


def by_id(model_id: str) -> GGUFModel | None:
    for model in CATALOG:
        if model.id == model_id:
            return model
    return None


def valid_id(model_id: str) -> bool:
    if not isinstance(model_id, str) or ".." in model_id or "/" in model_id or "\\" in model_id:
        return False
    if not _ID.match(model_id):
        return False
    return by_id(model_id) is not None or bool(_CUSTOM.match(model_id))


def models_dir() -> Path:
    path = home.home() / "models" / "gguf"
    path.mkdir(parents=True, exist_ok=True)
    return path


def runtime_dir() -> Path:
    path = home.base() / "llama" / RUNTIME_TAG
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path() -> Path:
    return models_dir() / "index.json"


def _load_index() -> dict[str, Any]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save_index(data: dict[str, Any]) -> None:
    path = _index_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _selected() -> str | None:
    try:
        from mewlith import settings

        value = settings.get("gguf_model")
    except Exception:
        return None
    return value if isinstance(value, str) and valid_id(value) else None


def _installed_path(model_id: str) -> Path | None:
    entry = _load_index().get(model_id)
    if isinstance(entry, dict) and entry.get("file"):
        path = models_dir() / str(entry["file"])
        if path.is_file() and _inside(path, models_dir()):
            return path
    model = by_id(model_id)
    if model and model.filename:
        path = models_dir() / model.filename
        if path.is_file():
            return path
    return None


def installed_ids() -> list[str]:
    found = []
    for model in CATALOG:
        if model.downloadable and _installed_path(model.id):
            found.append(model.id)
    for key, entry in _load_index().items():
        if key in found or not _CUSTOM.match(key):
            continue
        if isinstance(entry, dict) and _installed_path(key):
            found.append(key)
    return found


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _free_gb() -> float | None:
    try:
        return shutil.disk_usage(models_dir()).free / 1024 ** 3
    except OSError:
        return None


def assess(model: GGUFModel, hw: dict[str, Any], *, free_gb: float | None = None,
           installed: bool = False) -> dict[str, Any]:
    """Whether this computer can run (and, if needed, download) the model."""
    if not model.downloadable:
        return {"can_run": False, "can_download": False, "reason": model.note}
    reasons: list[str] = []
    can_run = True
    ram = hw.get("ram_gb")
    if ram is None:
        reasons.append(
            f"This computer's memory size could not be read. {model.label} needs about "
            f"{model.min_ram_gb:.0f} GB. Download it only if you have that much."
        )
    elif ram + 0.6 < model.min_ram_gb:
        can_run = False
        reasons.append(
            f"This computer has about {ram:.0f} GB of memory. {model.label} needs about "
            f"{model.min_ram_gb:.0f} GB, so it would stall instead of answering."
        )
    elif model.comfort_ram_gb and ram + 0.6 < model.comfort_ram_gb:
        reasons.append(
            f"It can run in about {ram:.0f} GB, but {model.comfort_ram_gb:.0f} GB would be more "
            "comfortable. Answers will be slower."
        )
    can_download = can_run or installed
    if not installed and free_gb is not None and free_gb < model.download_gb + 0.5:
        can_download = False
        reasons.append(
            f"The file is about {model.download_gb:g} GB and this disk has about {free_gb:.0f} GB free."
        )
    if not reasons and can_run:
        reasons.append(f"About {model.download_gb:g} GB on disk and {model.min_ram_gb:.0f} GB of memory.")
    return {"can_run": can_run, "can_download": can_download and model.downloadable,
            "reason": " ".join(reasons)}


def fit_note(row: dict[str, Any], hw: dict[str, Any], *, best: bool = False) -> str:
    """One honest line on how this model will run here (shown under the model name)."""
    if not row.get("downloadable"):
        return ""
    gpu = hw.get("gpu") or {}
    vram = float((gpu.get("vram_gb") or 0) if isinstance(gpu, dict) else 0)
    ram = float(hw.get("ram_gb") or 0)
    size = float(row.get("download_gb") or 0)
    if not row.get("can_run"):
        return "Too big for this computer."
    bits = []
    if best:
        bits.append("Best for this computer.")
    if vram and size + 1.2 <= vram:
        bits.append(f"Fits fully in the {vram:.0f} GB graphics memory, so answers are fast.")
    elif vram:
        bits.append(f"Larger than the {vram:.0f} GB graphics memory: part runs on the CPU, so it is slower.")
    elif ram and ram + 0.6 < float(row.get("comfort_ram_gb") or 0):
        bits.append("Runs on the CPU here and will be slow.")
    else:
        bits.append("Runs on the CPU.")
    if row.get("id") == "kimi-vl-a3b":
        bits.append("Pick it only if you need its thinking style; this download cannot read images.")
    if not row.get("tools"):
        bits.append("No native tool calling.")
    return " ".join(bits)


def recommend(hw: dict[str, Any] | None = None) -> dict[str, Any]:
    from mewlith import local_llm

    hw = hw or local_llm._hardware_cached()
    free = _free_gb()
    present = set(installed_ids())
    rows = []
    runnable_tools: list[GGUFModel] = []
    for model in CATALOG:
        fit = assess(model, hw, free_gb=free, installed=model.id in present)
        row = {**asdict(model), **fit, "installed": model.id in present,
               "bytes": (_installed_path(model.id).stat().st_size if model.id in present else None)}
        rows.append(row)
        if model.downloadable and model.tools and fit["can_run"]:
            runnable_tools.append(model)
    ram = hw.get("ram_gb") or 0
    comfortable = [model for model in runnable_tools if ram + 0.6 >= model.comfort_ram_gb] or runnable_tools
    gpu_info = hw.get("gpu") if isinstance(hw.get("gpu"), dict) else {}
    vram_gb = float((gpu_info or {}).get("vram_gb") or 0)
    if vram_gb >= 2 and (gpu_info or {}).get("kind") != "apple":
        # a graphics card: the best pick is the largest model that fits fully in its memory (fast), not the
        # largest that fits in RAM (which would spill onto the CPU and run much slower)
        on_card = [model for model in comfortable if model.download_gb + 1.2 <= vram_gb]
        comfortable = on_card or comfortable
    best = max(comfortable, key=lambda model: (model.min_ram_gb, model.score, model.id)).id if comfortable else None
    if best is None:
        for row in rows:
            if row["downloadable"] and row["can_run"]:
                best = row["id"]
                break
    for row in rows:
        row["fit_note"] = fit_note(row, hw, best=row["id"] == best)
    gpu = hw.get("gpu") or {}
    vram = (gpu.get("vram_gb") or 0) if isinstance(gpu, dict) else 0
    if best:
        where = (f"a {gpu.get('name') or 'graphics card'} with about {vram:.0f} GB, so models that fit there answer fast"
                 if vram else "no graphics card the engine can use, so models run on the CPU")
        why = (f"This computer has about {ram:.0f} GB of memory and {where}. " if ram else
               "Memory size could not be read. ") + "No Ollama install is required."
    else:
        why = "No curated model fits the memory that could be read on this computer."
    return {"best": best, "why": why, "hardware": hw, "free_gb": None if free is None else round(free, 1),
            "models": rows}


def _machine_key() -> str:
    machine = platform.machine()
    if machine in ("AMD64", "x86_64", "x64"):
        machine = "AMD64" if sys.platform == "win32" else "x86_64"
    if machine in ("ARM64", "aarch64") and sys.platform == "win32":
        machine = "ARM64"
    if machine == "arm64" and sys.platform == "linux":
        machine = "aarch64"
    return machine


def _choice() -> tuple[str, str]:
    """Settings > Offline AI > Processor (auto / gpu / cpu) and the Advanced backend (auto, cuda, vulkan...).

    ``MEWLITH_LLAMA_PROCESSOR`` / ``MEWLITH_LLAMA_BACKEND`` override them (support and CI)."""
    from mewlith import settings

    proc = (os.environ.get("MEWLITH_LLAMA_PROCESSOR") or settings.get("offline_processor") or "auto").strip().lower()
    back = (os.environ.get("MEWLITH_LLAMA_BACKEND") or settings.get("offline_backend") or "auto").strip().lower()
    return proc, back


def _memory_path() -> Path:
    return runtime_dir() / "backend.json"


def _fingerprint(hw: dict[str, Any]) -> str:
    gpu = hw.get("gpu") if isinstance(hw.get("gpu"), dict) else {}
    return "|".join([RUNTIME_TAG, str((gpu or {}).get("name") or ""), str((gpu or {}).get("driver") or "")])


def backend_memory(hw: dict[str, Any] | None = None) -> dict[str, Any]:
    """Which engine build worked (and which failed) on this computer. Forgotten when the GPU or driver changes."""
    hw = hw or _hw()
    try:
        data = json.loads(_memory_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("fingerprint") != _fingerprint(hw):
        return {}
    return data


def _remember_backend(hw: dict[str, Any], worked: str | None, failed: list[str]) -> None:
    old = backend_memory(hw)
    bad = sorted((set(old.get("failed") or []) | set(failed)) - {worked} - {"cpu"})
    data = {"fingerprint": _fingerprint(hw), "last_good": worked or old.get("last_good"), "failed": bad,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    try:
        _memory_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError:
        pass


def plan_backends(hw: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The engine builds this computer will try, best first (see offline_tune.plan)."""
    from mewlith.offline_tune import plan

    hw = hw or _hw()
    proc, back = _choice()
    mem = backend_memory(hw)
    return plan(hw, sys.platform, _machine_key(), _ASSETS, processor=proc, backend=back,
                last_good=mem.get("last_good"), failed=mem.get("failed") or [])


def _asset() -> tuple[str, str]:
    steps = plan_backends()
    if not steps:
        raise ValueError(
            f"No built-in engine build is published for {sys.platform} {platform.machine()}. "
            "You can still import a GGUF file and point LOCAL_LLM_URL at a llama.cpp server you start yourself."
        )
    return _ASSETS[steps[0]["key"]]


def _key_of(asset: str) -> tuple | None:
    for key, (name, _digest) in _ASSETS.items():
        if name == asset:
            return key
    return None


def _asset_dir(asset: str) -> Path:
    """Where one engine build is unpacked. GPU builds get their own folder; the CPU build keeps the old place."""
    key = _key_of(asset)
    if key is not None and len(key) == 3:
        path = runtime_dir() / key[2]
        path.mkdir(parents=True, exist_ok=True)
        return path
    return runtime_dir()



def speed_diagnostics() -> dict[str, Any]:
    """How fast the built-in offline engine can answer: acceleration backend, GPU offload and the
    speculative-decoding draft model, plus a plain hint when replies will be slower than they could be."""
    running = _PROC is not None and _PROC.poll() is None
    backend = str((_LOAD.get("run_backend") if running else "") or (_LOAD.get("backend") if running else "") or "")
    if not backend:
        try:
            backend = str(backend_memory().get("last_good") or "")
            if not backend:
                steps = plan_backends()
                backend = str(steps[0]["backend"]) if steps else ""
        except Exception:  # noqa: BLE001 - diagnostics must never fail
            backend = ""
    model_id = str(_LOAD.get("model") or _selected() or "")
    model = by_id(model_id) if model_id else None
    layers = int(_LOAD.get("gpu_layers") or 0) if running else None
    on_cpu = (backend == "cpu") or (running and layers == 0)
    draft_id = model.draft if model is not None and model.draft else ""
    draft_available = bool(draft_id and _installed_path(draft_id))
    draft_setting = (os.environ.get("MEWLITH_LLAMA_DRAFT") or "").strip().lower()
    draft_active = bool(running and _LOAD.get("draft_active"))
    hints: list[str] = []
    command = ""
    if on_cpu:
        hints.append("The offline engine is using the CPU, so replies are much slower than on the GPU. "
                     "In Settings > Offline AI set Processor to GPU (or Automatic) and pick a GPU engine build "
                     "(CUDA or Vulkan), then send a message to reload the model.")
    if draft_id and not draft_active:
        if not draft_available:
            hints.append(f"The small draft model {draft_id} is not downloaded. Speculative decoding is optional "
                         "and off by default; download it in Settings > Offline AI if you want to try it.")
        elif draft_setting not in ("1", "on", "true", "yes"):
            hints.append(f"The draft model {draft_id} is downloaded but speculative decoding is off "
                         "(it is opt-in because it can be slower on some GPUs). Set MEWLITH_LLAMA_DRAFT=1 "
                         "and reload the model to turn it on.")
            command = "MEWLITH_LLAMA_DRAFT=1"
    return {
        "running": running,
        "backend": backend or None,
        "backend_label": str(_LOAD.get("backend_label") or "") or None,
        "gpu_offload": (not on_cpu) if (running or backend) else None,
        "gpu_layers": layers,
        "model": model_id or None,
        "draft_model": draft_id or None,
        "draft_available": draft_available,
        "draft_active": draft_active,
        "hints": hints,
        "command": command,
    }


def runtime_status() -> dict[str, Any]:
    try:
        asset, digest = _asset()
        supported = True
    except ValueError as exc:
        asset, digest, supported = "", "", False
        message = str(exc)
    else:
        message = ""
    binary = _find_binary(_asset_dir(asset)) if asset else _find_binary(runtime_dir())
    cpu_binary = _find_binary(runtime_dir())
    running = _PROC is not None and _PROC.poll() is None
    from mewlith.offline_tune import BACKENDS, backend_label, tune

    shown = binary or cpu_binary
    label = backend_label(str(shown), tune(_hw())) if shown else ""
    if running and _LOAD.get("backend"):
        label = str(_LOAD.get("backend_label") or label)
    try:
        steps = [step["backend"] for step in plan_backends()]
    except Exception:  # noqa: BLE001 - status must never fail
        steps = []
    proc, back = _choice()
    from mewlith import brand

    return {"tag": RUNTIME_TAG, "engine_name": brand.ENGINE_NAME, "installed": binary is not None, "running": running,
            "binary": str(binary) if binary else None, "cpu_binary": str(cpu_binary) if cpu_binary else None,
            "asset": asset, "sha256": digest, "backend": label, "plan": steps,
            "processor": proc, "backend_choice": back, "backends": BACKENDS,
            "last_good": backend_memory().get("last_good"),
            "supported": supported, "message": message, "port": _PROC_PORT if running else None,
            "load": load_state(), "speed": _speed_safe()}


def _find_binary(root: Path) -> Path | None:
    name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    if not root.is_dir():
        return None
    skip = {root / tag for tag in _GPU_DIRS} if root == runtime_dir() else set()
    for path in root.rglob(name):
        if any(_inside(path, other) for other in skip):
            continue
        if path.is_file() and _inside(path, root):
            return path
    return None


def supported_flags(binary: Path) -> frozenset[str] | None:
    """Option names this llama-server build accepts, read once from its ``--help``. None if unreadable."""
    try:
        key = (str(binary), binary.stat().st_mtime_ns)
    except OSError:
        return None
    if key in _HELP_CACHE:
        return _HELP_CACHE[key]
    options: dict[str, Any] = {"capture_output": True, "text": True, "timeout": 20, "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        out = subprocess.run([str(binary), "--help"], check=False, **options)  # nosec B603 - our pinned binary
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    text = (out.stdout or "") + (out.stderr or "")
    found = frozenset(re.findall(r"(?<![\w-])(--?[a-z][a-z0-9-]*)", text))
    if "--ctx-size" not in found and "-c" not in found:
        return None
    _HELP_CACHE[key] = found
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pinned_https(url: str) -> None:
    """Only the pinned llama.cpp release and Hugging Face catalog files may be fetched."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Model downloads only use HTTPS.")
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if ".." in path.split("/"):
        raise ValueError("That download path is not allowed.")
    github = host == "github.com" and path.startswith(f"/ggml-org/llama.cpp/releases/download/{RUNTIME_TAG}/")
    hugging = host == "huggingface.co" and "/resolve/main/" in path
    if not (github or hugging):
        raise ValueError("That download is not from the pinned engine or model host.")


def _loopback_http(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.username or parsed.password:
        raise ValueError("The built-in engine only answers on this computer.")


class _NoLocalRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _local_open(target: str | urllib.request.Request, *, timeout: float):
    _loopback_http(target.full_url if isinstance(target, urllib.request.Request) else target)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoLocalRedirect())
    return opener.open(target, timeout=timeout)


_RETRYABLE_HTTP = {429, 500, 502, 503, 504}
_DOWNLOAD_MAX_WAIT_S = 60.0  # a longer Retry-After is reported, not slept through
_sleep = time.sleep  # tests replace this


class DownloadBusy(ValueError):
    """The download host asked for a wait longer than Mewlith will sleep through."""

    def __init__(self, code: int, wait_s: float, attempts: int) -> None:
        self.code, self.wait_s, self.attempts = code, wait_s, attempts
        minutes = max(1, round(wait_s / 60))
        super().__init__(
            f"The download host is busy (HTTP {code}) and asked Mewlith to wait about "
            f"{minutes} minute{'s' if minutes != 1 else ''} before retrying. Nothing was "
            "downloaded and no API key is needed. Press Download again after that wait.")


class DownloadCancelled(ValueError):
    """User cancelled the active model download."""


class DownloadPaused(ValueError):
    """User paused the active model download (partial file kept for resume)."""


def _download_attempts() -> int:
    try:
        return max(1, min(6, int(os.environ.get("MEWLITH_DOWNLOAD_ATTEMPTS") or 4)))
    except ValueError:
        return 4


def _stall_timeout_s() -> float:
    try:
        return max(2.0, float(os.environ.get("MEWLITH_DOWNLOAD_STALL_S") or 15.0))
    except ValueError:
        return 15.0


def _retry_after_s(headers: Any) -> float | None:
    """Retry-After as seconds (delta-seconds or HTTP-date), or None when absent/unreadable."""
    raw = None
    try:
        raw = headers.get("Retry-After") if headers is not None else None
    except Exception:  # noqa: BLE001 - an odd header must not break the download
        raw = None
    if not raw:
        return None
    raw = str(raw).strip()
    if raw.isdigit():
        return float(raw)
    try:
        from datetime import datetime, timezone
        from email.utils import parsedate_to_datetime

        when = parsedate_to_datetime(raw)
        if when is None:
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _job_control(job: str) -> dict[str, threading.Event]:
    with _LOCK:
        ctrl = _JOB_CONTROLS.get(job)
        if ctrl is None:
            ctrl = {"cancel": threading.Event(), "pause": threading.Event()}
            _JOB_CONTROLS[job] = ctrl
        return ctrl


def cancel_download(job_id: str) -> dict[str, Any]:
    """Cancel an in-progress or paused model download and remove its partial file."""
    ctrl = _job_control(job_id)
    ctrl["cancel"].set()
    ctrl["pause"].clear()
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            job.update(state="cancelled", message="Download cancelled.", speed_bps=0, eta_s=None)
    model = by_id(job_id)
    if model is not None:
        part = (models_dir() / model.filename).with_suffix(".gguf.part")
        part.unlink(missing_ok=True)
    return {"ok": True, "id": job_id, "state": "cancelled"}


def pause_download(job_id: str) -> dict[str, Any]:
    """Pause an in-progress model download while keeping the partial file for Range resume."""
    ctrl = _job_control(job_id)
    ctrl["pause"].set()
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is not None and job.get("state") == "downloading":
            job.update(state="paused", message="Paused. Press Resume to continue from where it left off.",
                       speed_bps=0, eta_s=None)
    return {"ok": True, "id": job_id, "state": "paused"}


def resume_download(job_id: str) -> dict[str, Any]:
    """Resume a paused or errored model download from its .part file."""
    ctrl = _job_control(job_id)
    ctrl["pause"].clear()
    ctrl["cancel"].clear()
    return pull(job_id)


_ORIG_URLOPEN = urllib.request.urlopen


def _download_client():
    import httpx

    return httpx.Client(
        follow_redirects=True,
        timeout=httpx.Timeout(connect=15.0, read=20.0, write=15.0, pool=15.0),
        headers={"User-Agent": "Mewlith"},
    )


def _use_httpx_download() -> bool:
    if urllib.request.urlopen is not _ORIG_URLOPEN:
        return False
    try:
        import httpx  # noqa: F401
        return True
    except ImportError:
        return False


def _download(url: str, dest: Path, *, expected: str | None, job: str, gguf: bool = False) -> None:
    """Fetch one pinned file with HTTP Range resume, 64 KB streaming, 15 s stall detection,
    speed/ETA tracking, and pause/cancel support.

    Uses httpx.Client in production (with automatic urllib fallback when httpx is absent or
    monkeypatched in unit tests). Partial files (.part) are preserved across transient retries
    and pauses so a drop at 76% resumes from 76% instead of restarting from 0.
    """
    _pinned_https(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    attempts = _download_attempts()
    stall_s = _stall_timeout_s()
    ctrl = _job_control(job)
    ctrl["cancel"].clear()
    ctrl["pause"].clear()
    use_httpx = _use_httpx_download()
    httpx_err_cls: tuple[type[BaseException], ...] = ()
    if use_httpx:
        import httpx

        httpx_err_cls = (httpx.HTTPError,)

    for attempt in range(1, attempts + 1):
        if ctrl["cancel"].is_set():
            tmp.unlink(missing_ok=True)
            raise DownloadCancelled("Download cancelled.")
        if ctrl["pause"].is_set():
            raise DownloadPaused("Download paused.")
        existing = tmp.stat().st_size if tmp.exists() else 0
        req_headers: dict[str, str] = {"User-Agent": "Mewlith"}
        if existing > 0:
            req_headers["Range"] = f"bytes={existing}-"
        try:
            if use_httpx:
                with _download_client() as client:
                    with client.stream("GET", url, headers=req_headers) as response:
                        status = response.status_code
                        if status == 416 and existing > 0:
                            tmp.unlink(missing_ok=True)
                            existing = 0
                            continue
                        if status >= 400:
                            retry_after = _retry_after_s(response.headers)
                            if status not in _RETRYABLE_HTTP:
                                raise urllib.error.HTTPError(url, status, f"HTTP {status}", response.headers, None)
                            if retry_after is not None and retry_after > _DOWNLOAD_MAX_WAIT_S:
                                raise DownloadBusy(status, retry_after, attempt)
                            if attempt >= attempts:
                                raise urllib.error.HTTPError(url, status, f"HTTP {status}", response.headers, None)
                            wait = retry_after if retry_after is not None else float(2 ** attempt)
                            _download_wait(job, status, wait, attempt, attempts, resumed_bytes=existing)
                            continue
                        resumed = (status == 206 and existing > 0)
                        content_len = int(response.headers.get("Content-Length") or 0)
                        total = 0
                        cr = response.headers.get("Content-Range") or ""
                        if "/" in cr:
                            tail = cr.rsplit("/", 1)[-1].strip()
                            if tail.isdigit():
                                total = int(tail)
                        if not total:
                            total = (existing + content_len) if resumed and content_len else content_len
                        done = existing if resumed else 0
                        mode = "ab" if resumed else "wb"
                        t_win = time.monotonic()
                        bytes_win = 0
                        speed_bps = 0.0
                        last_progress = t_win
                        with tmp.open(mode) as handle:
                            for chunk in response.iter_bytes(chunk_size=65536):
                                if ctrl["cancel"].is_set():
                                    # Unlink only after the .part handle is closed (Windows locks open files).
                                    raise DownloadCancelled("Download cancelled.")
                                if ctrl["pause"].is_set():
                                    raise DownloadPaused("Download paused.")
                                now = time.monotonic()
                                if not chunk:
                                    if now - last_progress > stall_s:
                                        raise TimeoutError("Download stalled.")
                                    continue
                                handle.write(chunk)
                                done += len(chunk)
                                bytes_win += len(chunk)
                                last_progress = now
                                dt = now - t_win
                                if dt >= 0.35:
                                    inst = bytes_win / dt
                                    speed_bps = inst if speed_bps <= 0 else (0.7 * speed_bps + 0.3 * inst)
                                    t_win = now
                                    bytes_win = 0
                                eta_s = int((total - done) / speed_bps) if (total and speed_bps > 1024 and done < total) else None
                                if job in _JOBS:
                                    _JOBS[job].update(
                                        state="downloading",
                                        bytes=done,
                                        total_bytes=total,
                                        speed_bps=int(speed_bps),
                                        eta_s=eta_s,
                                        message="",
                                        percent=min(99, int(100 * done / total)) if total else 0,
                                    )
            else:
                request = urllib.request.Request(url, headers=req_headers)
                with urllib.request.urlopen(request, timeout=20) as response:  # nosec B310 - HTTPS host checked above
                    status = int(getattr(response, "status", 200) or 200)
                    resumed = (status == 206 and existing > 0)
                    content_len = int(response.headers.get("Content-Length") or 0)
                    total = (existing + content_len) if resumed and content_len else content_len
                    done = existing if resumed else 0
                    mode = "ab" if resumed else "wb"
                    t_win = time.monotonic()
                    bytes_win = 0
                    speed_bps = 0.0
                    with tmp.open(mode) as handle:
                        while True:
                            if ctrl["cancel"].is_set():
                                # Unlink only after the .part handle is closed (Windows locks open files).
                                raise DownloadCancelled("Download cancelled.")
                            if ctrl["pause"].is_set():
                                raise DownloadPaused("Download paused.")
                            chunk = response.read(65536)
                            if not chunk:
                                break
                            handle.write(chunk)
                            done += len(chunk)
                            bytes_win += len(chunk)
                            now = time.monotonic()
                            dt = now - t_win
                            if dt >= 0.35:
                                inst = bytes_win / dt
                                speed_bps = inst if speed_bps <= 0 else (0.7 * speed_bps + 0.3 * inst)
                                t_win = now
                                bytes_win = 0
                            eta_s = int((total - done) / speed_bps) if (total and speed_bps > 1024 and done < total) else None
                            if job in _JOBS:
                                _JOBS[job].update(
                                    state="downloading",
                                    bytes=done,
                                    total_bytes=total,
                                    speed_bps=int(speed_bps),
                                    eta_s=eta_s,
                                    message="",
                                    percent=min(99, int(100 * done / total)) if total else 0,
                                )
            if total and done != total:
                raise ConnectionError("The download was incomplete. Reconnecting to resume...")
            if expected:
                actual = _sha256(tmp)
                if actual != expected:
                    tmp.unlink(missing_ok=True)
                    raise ConnectionError("The download did not match the pinned checksum, so it was discarded.")
            if gguf:
                with tmp.open("rb") as handle:
                    bad_magic = done < 32 or handle.read(4) != _MAGIC
                if bad_magic:
                    # Windows cannot delete a file that is still open, so unlink after closing it.
                    tmp.unlink(missing_ok=True)
                    raise ValueError("The download is not a usable GGUF file. Try the model's source page.")
            tmp.replace(dest)
            if job in _JOBS:
                _JOBS[job].update(message="", attempt=attempt, speed_bps=0, eta_s=0)
            return
        except DownloadCancelled:
            # The streaming handles are closed by now, so the partial file can be removed on Windows too.
            tmp.unlink(missing_ok=True)
            raise
        except DownloadPaused:
            raise
        except urllib.error.HTTPError as exc:
            retry_after = _retry_after_s(exc.headers)
            if exc.code not in _RETRYABLE_HTTP:
                raise
            if retry_after is not None and retry_after > _DOWNLOAD_MAX_WAIT_S:
                raise DownloadBusy(exc.code, retry_after, attempt) from exc
            if attempt >= attempts:
                raise
            wait = retry_after if retry_after is not None else float(2 ** attempt)
            _download_wait(job, exc.code, wait, attempt, attempts, resumed_bytes=existing)
        except (*httpx_err_cls, urllib.error.URLError, ConnectionError, TimeoutError, http.client.IncompleteRead) as exc:
            if attempt >= attempts:
                if isinstance(exc, ConnectionError):
                    tmp.unlink(missing_ok=True)
                    raise ValueError(str(exc)) from exc
                raise
            cur_bytes = tmp.stat().st_size if tmp.exists() else 0
            _download_wait(job, None, float(2 ** attempt), attempt, attempts, resumed_bytes=cur_bytes)


def _download_wait(job: str, code: int | None, wait: float, attempt: int, attempts: int,
                   *, resumed_bytes: int = 0) -> None:
    why = f"the download host is busy (HTTP {code})" if code else "the connection stalled or dropped"
    resume_note = f" from {resumed_bytes / 1_048_576:.1f} MB" if resumed_bytes > 0 else ""
    if job in _JOBS:
        _JOBS[job].update(
            state="downloading", attempt=attempt + 1, retry_in_s=round(wait, 1), speed_bps=0, eta_s=None,
            message=(f"Reconnecting{resume_note} in {wait:.0f}s because {why} "
                     f"(attempt {attempt + 1} of {attempts})."))
    _sleep(wait)


def _member_target(dest: Path, name: str) -> Path:
    if not name or name.startswith(("/", "\\")) or ".." in Path(name).parts:
        raise ValueError("The engine archive contained an unsafe path.")
    target = (dest / name).resolve()
    if not _inside(target, dest):
        raise ValueError("The engine archive contained an unsafe path.")
    return target


def _safe_extract(archive: Path, dest: Path) -> None:
    """Extract pinned archives without writing outside dest or creating filesystem links."""
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                target = _member_target(dest, info.filename)
                if info.is_dir() or info.filename.endswith("/"):
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
        return
    with tarfile.open(archive, "r:gz") as tf:
        members: dict[Path, tarfile.TarInfo] = {}
        aliases: dict[Path, Path] = {}
        # The pinned Unix builds include same-directory SONAME aliases. Materialise these
        # as ordinary files. Never create a symlink, follow a directory alias or use a
        # target outside the current archive.
        library_name = re.compile(r"lib[A-Za-z0-9_.-]+(?:\.so(?:\.[0-9]+)*|\.dylib)")
        for member in tf:
            target = _member_target(dest, member.name)
            if target in members:
                raise ValueError("The engine archive contained a duplicate entry.")
            members[target] = member
            if member.issym():
                if not library_name.fullmatch(target.name) or not library_name.fullmatch(member.linkname):
                    raise ValueError("The engine archive contained an unsupported link.")
                aliases[target] = target.with_name(member.linkname)
            elif not (member.isdir() or member.isfile()):
                raise ValueError("The engine archive contained an unexpected entry.")

        sources: dict[Path, Path] = {}
        for target, source in aliases.items():
            seen = {target}
            while source in aliases:
                if source in seen:
                    raise ValueError("The engine archive contained a circular library alias.")
                seen.add(source)
                source = aliases[source]
            if source not in members or not members[source].isfile():
                raise ValueError("The engine archive library alias had no regular source file.")
            sources[target] = source

        def write_file(target: Path, member: tarfile.TarInfo) -> None:
            src = tf.extractfile(member)
            if src is None:
                raise ValueError("The engine archive entry could not be read.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with src, target.open("wb") as out:
                shutil.copyfileobj(src, out)

        runners = {}
        for target, member in members.items():
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                if target.name == "llama-server":
                    runners[target] = member
                else:
                    write_file(target, member)
        for target, source in sources.items():
            shutil.copyfile(source, target)
        # Do not expose a runnable path until its dependencies are in place.
        for target, member in runners.items():
            write_file(target, member)


def ensure_runtime(key: tuple | None = None, *, allow_download: bool = True) -> dict[str, Any]:
    """Download one pinned llama.cpp build once (the best one for this PC, or ``key``), plus its CUDA runtime."""
    if key is not None:
        if key not in _ASSETS:
            raise ValueError("That engine build is not published for this computer.")
        name, digest = _ASSETS[key]
        target = _asset_dir(name)
        binary = _find_binary(target)
        if binary is not None:
            return {"binary": str(binary), "cpu_binary": str(_find_binary(runtime_dir()) or ""), "installed": True,
                    "downloaded": False, "asset": name}
        current = {"asset": name, "sha256": digest, "supported": True, "installed": False,
                   "cpu_binary": str(_find_binary(runtime_dir()) or "") or None}
    else:
        current = runtime_status()
        if current["installed"]:
            return {**current, "downloaded": False}
        if not current["supported"]:
            raise ValueError(current["message"])
    if not allow_download:
        if key is None and current.get("cpu_binary"):
            return {**current, "binary": current["cpu_binary"], "installed": True, "downloaded": False}
        raise FileNotFoundError("The offline engine build is not installed.")
    name, digest = current["asset"], current["sha256"]
    target = _asset_dir(name)
    extra = _EXTRAS.get(_key_of(name) or ())  # type: ignore[arg-type]
    _JOBS["runtime"] = {"id": "runtime", "state": "downloading", "percent": 0, "error": None, "asset": name}
    try:
        for part, part_digest in ([(name, digest)] + ([extra] if extra else [])):
            archive = target / part
            _download(f"{RUNTIME_REPO}/{part}", archive, expected=part_digest, job="runtime")
            _safe_extract(archive, target)
            archive.unlink(missing_ok=True)
    except Exception as exc:
        if isinstance(exc, urllib.error.HTTPError) and exc.code in _RETRYABLE_HTTP:
            exc = ValueError(
                f"The engine download host is still busy (HTTP {exc.code}) after automatic retries. "
                "Wait a minute, then try again. No API key is needed.")
        _JOBS["runtime"] = {"id": "runtime", "state": "error", "percent": 0, "error": str(exc)[:300]}
        if key is None and current.get("cpu_binary") and target != runtime_dir():
            # the GPU build could not be fetched (offline?): keep using the CPU build already here
            return {**current, "binary": current["cpu_binary"], "installed": True, "downloaded": False,
                    "message": f"The GPU engine could not be downloaded ({str(exc)[:120]}). Using the CPU engine."}
        raise exc
    binary = _find_binary(target)
    if binary is None:
        raise ValueError("The engine archive did not contain llama-server.")
    if sys.platform != "win32":
        binary.chmod(binary.stat().st_mode | 0o755)
    _JOBS["runtime"] = {"id": "runtime", "state": "done", "percent": 100, "error": None}
    if key is not None:
        return {"binary": str(binary), "cpu_binary": str(_find_binary(runtime_dir()) or ""), "installed": True,
                "downloaded": True, "asset": name}
    return {**runtime_status(), "downloaded": True}


def _record(model_id: str, filename: str, *, label: str, family: str, source: str) -> None:
    data = _load_index()
    data[model_id] = {"file": filename, "label": label, "family": family, "source": source}
    _save_index(data)


def pull(model_id: str) -> dict[str, Any]:
    model = by_id(model_id)
    if model is None or not model.downloadable:
        raise ValueError("That model is not in the downloadable catalog.")
    if _installed_path(model.id):
        return {"id": model.id, "state": "done", "percent": 100}
    fit = assess(model, _hw(), free_gb=_free_gb(), installed=False)
    if not fit["can_download"]:
        raise ValueError(fit["reason"])
    with _LOCK:
        job = _JOBS.get(model.id)
        if job and job.get("state") == "downloading":
            return dict(job)
        _JOBS[model.id] = {"id": model.id, "state": "downloading", "percent": 0, "error": None}

    def run() -> None:
        dest = models_dir() / model.filename
        url = f"https://huggingface.co/{model.repo}/resolve/main/{model.filename}?download=true"
        try:
            _download(url, dest, expected=None, job=model.id, gguf=True)
            _record(model.id, model.filename, label=model.label, family=model.family, source=model.repo)
            _JOBS[model.id] = {"id": model.id, "state": "done", "percent": 100, "error": None}
        except urllib.error.HTTPError as exc:
            message = ("The model download host is still busy (HTTP 429) after automatic retries. "
                       "Wait a minute, then press Download to retry. "
                       "No API key is needed.") if exc.code == 429 else str(exc)[:300]
            _JOBS[model.id] = {"id": model.id, "state": "error", "percent": 0, "error": message}
        except DownloadCancelled:
            _JOBS[model.id] = {"id": model.id, "state": "cancelled", "percent": 0, "error": None,
                               "message": "Download cancelled."}
        except DownloadPaused:
            cur = _JOBS.get(model.id) or {}
            _JOBS[model.id] = {**cur, "id": model.id, "state": "paused", "error": None, "speed_bps": 0, "eta_s": None,
                               "message": "Paused. Press Resume to continue."}
        except Exception as exc:  # noqa: BLE001 - shown to the user
            _JOBS[model.id] = {"id": model.id, "state": "error", "percent": 0, "error": str(exc)[:300]}

    threading.Thread(target=run, daemon=True, name=f"gguf-pull-{model.id}").start()
    return dict(_JOBS[model.id])


def _hw() -> dict[str, Any]:
    from mewlith import local_llm

    return local_llm._hardware_cached()


def _slug(name: str) -> str:
    stem = Path(name).stem.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")[:40] or "model"
    return f"custom-{slug}"


def import_file(source: Path, *, label: str | None = None) -> dict[str, Any]:
    path = Path(source).expanduser()
    if path.suffix.lower() != ".gguf":
        raise ValueError("Import a file that ends in .gguf.")
    if not path.is_file():
        raise ValueError("That path is not a file.")
    if path.stat().st_size < 32 or path.stat().st_size > _MAX_GGUF:
        raise ValueError("That file is not a usable GGUF size.")
    with path.open("rb") as handle:
        if handle.read(4) != _MAGIC:
            raise ValueError("That file does not start with the GGUF marker, so it was not imported.")
    model_id = _slug(path.name)
    dest_name = f"{model_id}.gguf"
    dest = models_dir() / dest_name
    if _inside(path, models_dir()):
        dest = path
        dest_name = path.name
    else:
        shutil.copy2(path, dest)
    _record(model_id, dest_name, label=label or path.stem, family="Custom", source="import")
    return {"id": model_id, "file": dest_name, "label": label or path.stem}


def import_stream(handle: BinaryIO, filename: str) -> dict[str, Any]:
    if not filename or not filename.lower().endswith(".gguf"):
        raise ValueError("Choose a .gguf file.")
    model_id = _slug(filename)
    dest = models_dir() / f"{model_id}.gguf"
    tmp = dest.with_suffix(".part")
    size = 0
    try:
        with tmp.open("wb") as out:
            first = handle.read(4)
            if first != _MAGIC:
                raise ValueError("That file does not start with the GGUF marker, so it was not imported.")
            out.write(first)
            size = 4
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > _MAX_GGUF:
                    raise ValueError("That file is larger than 80 GB, so it was not imported.")
                out.write(chunk)
        tmp.replace(dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    _record(model_id, dest.name, label=Path(filename).stem, family="Custom", source="upload")
    return {"id": model_id, "file": dest.name, "bytes": size}


def delete(model_id: str) -> dict[str, Any]:
    path = _installed_path(model_id)
    if path is None or not _inside(path, models_dir()):
        raise ValueError("That model is not downloaded.")
    if _PROC_MODEL and Path(_PROC_MODEL).resolve() == path.resolve():
        stop()
    path.unlink()
    data = _load_index()
    data.pop(model_id, None)
    _save_index(data)
    if _selected() == model_id:
        from mewlith import settings

        settings.update({"gguf_model": None})
    return {"ok": True, "id": model_id}


def use(model_id: str) -> dict[str, Any]:
    path = _installed_path(model_id)
    if path is None:
        raise ValueError("Download the model before switching to it.")
    model = by_id(model_id)
    hw = _hw()
    if model:
        fit = assess(model, hw, installed=True)
        if not fit["can_run"]:
            raise ValueError(fit["reason"])
    from mewlith import settings

    settings.update({"gguf_model": model_id})
    if _PROC_MODEL != str(path):
        stop()
    return {"id": model_id, "selected": True}


def legacy_duplicates() -> list[dict[str, Any]]:
    """GGUF files left in the AutoMoto-era ``~/.automoto/models/gguf`` that are byte-for-byte the same size and name
    as a file Mewlith already has. Only listed: deleting needs the user's OK (``delete_legacy_duplicates``)."""
    from mewlith import legacy

    old = legacy.old_data_dir() / "models" / "gguf"
    if not old.is_dir():
        return []
    try:
        if old.resolve() == models_dir().resolve():
            return []
    except OSError:
        return []
    found = []
    for path in sorted(old.glob("*.gguf")):
        twin = models_dir() / path.name
        try:
            if path.is_file() and not path.is_symlink() and twin.is_file() and path.stat().st_size == twin.stat().st_size:
                found.append({"name": path.name, "path": str(path), "bytes": path.stat().st_size})
        except OSError:
            continue
    return found


def delete_legacy_duplicates(confirm: bool = False) -> dict[str, Any]:
    """Delete only the duplicates listed above, and only with ``confirm=True`` (the user pressed the button)."""
    if not confirm:
        raise ValueError("Confirm first: this deletes the old AutoMoto copies of models you already have.")
    from mewlith import legacy

    old = legacy.old_data_dir() / "models" / "gguf"
    freed, removed = 0, []
    kept = []
    for item in legacy_duplicates():
        path = Path(item["path"])
        if not _inside(path, old):
            continue
        twin = models_dir() / path.name
        try:  # only a true duplicate: same bytes, checked by SHA-256 right before deleting
            same = twin.is_file() and _sha256(path) == _sha256(twin)
        except OSError:
            same = False
        if not same:
            kept.append(item["name"])
            continue
        freed += item["bytes"]
        path.unlink(missing_ok=True)
        removed.append(item["name"])
    return {"ok": True, "removed": removed, "kept": kept, "freed_gb": round(freed / 1024 ** 3, 1)}


def jobs() -> dict[str, Any]:
    return {key: dict(value) for key, value in _JOBS.items()}


def catalog_view() -> dict[str, Any]:
    rec = recommend()
    custom = []
    index = _load_index()
    for model_id in installed_ids():
        if by_id(model_id):
            continue
        entry = index.get(model_id) or {}
        path = _installed_path(model_id)
        custom.append({"id": model_id, "family": "Custom", "label": entry.get("label") or model_id,
                       "download_gb": round((path.stat().st_size if path else 0) / 1024 ** 3, 2),
                       "min_ram_gb": None, "note": "Imported GGUF file.", "license": "The file you supplied",
                       "downloadable": False, "installed": True, "can_run": True, "can_download": False,
                       "reason": "Imported from this computer. Mewlith cannot promise it will fit in memory.",
                       "bytes": path.stat().st_size if path else 0})
    from mewlith.offline_tune import tune

    for row in rec.get("models") or []:
        row["recommended"] = row.get("id") == rec.get("best")
    dupes = legacy_duplicates()
    return {**rec, "custom": custom, "selected": _selected(), "runtime": runtime_status(),
            "jobs": jobs(), "tune": tune(rec.get("hardware") or {}),
            "legacy_duplicates": {"files": [d["name"] for d in dupes],
                                  "gb": round(sum(d["bytes"] for d in dupes) / 1024 ** 3, 1)}}


def server_url() -> str | None:
    if _PROC is not None and _PROC.poll() is None and _PROC_PORT:
        return f"http://127.0.0.1:{_PROC_PORT}/v1"
    return None


def active_filename() -> str | None:
    if _PROC is not None and _PROC.poll() is None and _PROC_MODEL:
        return Path(_PROC_MODEL).name
    selected = _selected()
    path = _installed_path(selected) if selected else None
    return path.name if path else None


def ready() -> bool:
    return _installed_path(_selected() or "") is not None


def build_command(binary: Path, model: Path, port: int, ctx: int, *, spec: dict[str, Any] | None = None,
                  supported: frozenset[str] | None = None) -> list[str]:
    """Loopback-only llama-server command, tuned for this PC. ``ctx`` is the context window."""
    from mewlith.offline_tune import command_flags, offload_with_binary, tune

    tuned = dict(spec or tune(_hw()))
    if not offload_with_binary(str(binary), tuned):
        tuned["gpu_layers"] = 0
    flags = command_flags(tuned, context=ctx, supported=supported)
    if (supported is None or "--reasoning-budget" in supported) and "--reasoning-budget" not in flags:
        flags.extend(["--reasoning-budget", "0"])
    return [str(binary), "-m", str(model), "--host", "127.0.0.1", "--port", str(port), *flags]


def _context(hw: dict[str, Any]) -> int:
    from mewlith.offline_tune import tune

    return int(tune(hw)["context"])


def touch() -> None:
    """Remember that the loaded model was just used, so idle unload waits."""
    global _LAST_USED
    _LAST_USED = time.monotonic()


def idle_seconds() -> float:
    raw = os.environ.get("MEWLITH_LLAMA_IDLE_S", "")
    try:
        return float(raw) if raw else 600.0
    except ValueError:
        return 600.0


def unload_if_idle(now: float | None = None) -> bool:
    """Stop llama-server after it has sat unused, so a 16 GB PC gets its memory back."""
    moment = time.monotonic() if now is None else now
    if _PROC is None or _PROC.poll() is not None or not _LAST_USED:
        return False
    if moment - _LAST_USED < idle_seconds():
        return False
    stop()
    return True


def _ensure_watcher() -> None:
    global _WATCH_STARTED
    if _WATCH_STARTED:
        return
    _WATCH_STARTED = True

    def loop() -> None:
        while True:
            time.sleep(15)
            try:
                unload_if_idle()
            except Exception:
                continue

    threading.Thread(target=loop, name="mewlith-llama-idle", daemon=True).start()


def begin_generation() -> None:
    _GEN_CANCEL.clear()


def cancel_generation() -> None:
    """Stop the current token stream. The loaded model stays warm."""
    _GEN_CANCEL.set()
    response = _ACTIVE_RESP
    if response is not None:
        try:
            response.close()
        except Exception:
            pass


def generation_cancelled() -> bool:
    return _GEN_CANCEL.is_set()


def sse_parts_from_line(line: str) -> tuple[str | None, str | None]:
    """Return (content_token, reasoning_token) from an OpenAI-style SSE line."""
    text = (line or "").strip()
    if not text.startswith("data:"):
        return None, None
    data = text[5:].strip()
    if not data or data == "[DONE]":
        return None, None
    try:
        payload = json.loads(data)
    except json.JSONDecodeError:
        return None, None
    choices = payload.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return None, None
    delta = choices[0].get("delta") or choices[0].get("message") or {}
    content = delta.get("content")
    reasoning = delta.get("reasoning_content")
    return (
        content if isinstance(content, str) and content else None,
        reasoning if isinstance(reasoning, str) and reasoning else None,
    )


def token_from_sse(line: str) -> str | None:
    """One content token from an OpenAI-style server-sent event, or None."""
    content, _ = sse_parts_from_line(line)
    return content


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def stop() -> None:
    global _PROC, _PROC_PORT, _PROC_MODEL
    proc = _PROC
    _PROC = None
    _PROC_PORT = None
    _PROC_MODEL = None
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def engine_log_path() -> Path:
    """llama-server's own output, so a failed load can say why (it used to go to DEVNULL)."""
    path = home.base() / "logs" / "llama-server.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _log_tail(path: Path, lines: int = 6) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    keep = [ln.strip() for ln in text.splitlines() if ln.strip()]
    errors = [ln for ln in keep if re.search(r"error|failed|unable|out of memory|invalid", ln, re.I)]
    return " | ".join((errors or keep)[-lines:])[:400]


def _read_log(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-20000:]
    except OSError:
        return ""


def _cause_of(why: str) -> str:
    """The cause _start_once recorded for its last failure (or one read from the reason text)."""
    from mewlith.engine_fit import explain_failure

    return str(_LAST_FAIL.pop("cause", "") or explain_failure(None, why)[0])


def load_state() -> dict[str, Any]:
    return {k: v for k, v in _LOAD.items() if not k.startswith("_")}


_FATAL_LOG_RE = re.compile(
    r"(?:CUDA error|out of memory|cudaMalloc failed|ggml_cuda|failed to load model|"
    r"error loading model|invalid argument|unknown argument|unrecognized option|"
    r"Segmentation fault|Access violation)",
    re.IGNORECASE,
)


def _load_timeout(*, gpu: bool = True) -> float:
    raw = os.environ.get("MEWLITH_LLAMA_LOAD_S", "")
    default = 45.0 if gpu else 90.0
    try:
        return max(10.0, float(raw)) if raw else default
    except ValueError:
        return default


def _label(model_id: str) -> str:
    model = by_id(model_id)
    if model:
        return model.label
    entry = _load_index().get(model_id) or {}
    return str(entry.get("label") or model_id)


def _start_once(binary: Path, model: Path, spec: dict[str, Any], attempt: str) -> tuple[str | None, str]:
    """Start llama-server once and wait for /health. Returns (url, "") or (None, why it failed, in plain words)."""
    global _PROC, _PROC_PORT, _PROC_MODEL
    from mewlith.engine_fit import explain_failure

    _LAST_FAIL.clear()
    port = _free_port()
    command = build_command(binary, model, port, int(spec["context"]), spec=spec,
                            supported=supported_flags(binary))
    if command[command.index("--host") + 1] != "127.0.0.1":
        raise ValueError("The engine must listen on this computer only.")
    log_path = engine_log_path()
    log = log_path.open("w", encoding="utf-8", errors="replace")
    log.write(f"# Mewlith {attempt}: {' '.join(command[1:])}\n")
    log.flush()
    options: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": subprocess.STDOUT}
    if os.name == "nt":
        options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        options["start_new_session"] = True
    try:
        _PROC = subprocess.Popen(command, **options)  # nosec B603 - pinned binary, loopback only
    except OSError as exc:
        log.close()
        return None, f"could not start the engine: {exc}"
    _PROC_PORT = port
    _PROC_MODEL = str(model)
    url = f"http://127.0.0.1:{port}/v1"
    health = f"http://127.0.0.1:{port}/health"
    _loopback_http(health)
    started = time.monotonic()
    deadline = started + _load_timeout()
    size = max(model.stat().st_size, 1) if model.exists() else 1
    try:
        while time.monotonic() < deadline:
            code = _PROC.poll()
            if code is not None:
                _PROC = None
                _PROC_PORT = None
                _PROC_MODEL = None
                log.flush()
                cause, why = explain_failure(code, _read_log(log_path), backend=str(spec.get("backend") or ""),
                                             plan=spec.get("fit_plan"))
                _LAST_FAIL["cause"] = cause
                return None, why
            # rough progress: a CPU reads about 0.5 GB/s from an SSD, plus warm-up
            elapsed = time.monotonic() - started
            _LOAD["percent"] = min(95, int(100 * elapsed / max(4.0, size / 5e8 + 4)))
            try:
                with _local_open(health, timeout=2) as response:
                    if response.status == 200:
                        _LOAD["gpu_layers"] = int(spec.get("gpu_layers") or 0)
                        _LOAD["draft_active"] = bool(spec.get("draft_model"))
                        _LOAD["run_backend"] = str(spec.get("backend") or "")
                        return url, ""
            except urllib.error.HTTPError as exc:
                if exc.code != 503:  # 503 = still loading the model
                    time.sleep(0.4)
                else:
                    time.sleep(0.5)
            except (urllib.error.URLError, OSError, TimeoutError):
                time.sleep(0.5)
        stop()
        cause, why = explain_failure(None, "", timeout_s=_load_timeout())
        _LAST_FAIL["cause"] = cause
        return None, why
    finally:
        log.close()


def _draft_for(model_id: str, hw: dict[str, Any]) -> str:
    """A small same-family model to speed up answers (speculative decoding), when it is already downloaded.

    Only used with enough memory for both, and never for imported files (their tokenizer is unknown).
    ``MEWLITH_LLAMA_DRAFT=0`` turns it off."""
    if (os.environ.get("MEWLITH_LLAMA_DRAFT") or "").strip().lower() in ("0", "off", "false", "no"):
        return ""
    model = by_id(model_id)
    if model is None or not model.draft:
        return ""
    try:
        ram = float(hw.get("ram_gb") or 0)
    except (TypeError, ValueError):
        ram = 0.0
    if ram and ram < model.comfort_ram_gb:
        return ""
    path = _installed_path(model.draft)
    return str(path) if path else ""


def _shape(model: Path) -> Any:
    from mewlith.engine_fit import gguf_shape

    try:
        key = (str(model), int(model.stat().st_mtime))
    except OSError:
        return None
    if key not in _SHAPES:
        _SHAPES[key] = gguf_shape(model)
    return _SHAPES[key]


def _free_memory(hw: dict[str, Any]) -> dict[str, float]:
    """Free RAM and graphics memory right now (GiB). Apple and Adreno share RAM with the GPU."""
    from mewlith.engine_fit import free_ram_gb, free_vram_gb

    gpu = hw.get("gpu") if isinstance(hw.get("gpu"), dict) else {}
    try:
        total = float(hw.get("ram_gb") or 0)
    except (TypeError, ValueError):
        total = 0.0
    ram = free_ram_gb() or total * 0.6
    if (gpu or {}).get("kind") in {"apple", "adreno"}:
        vram = ram * 0.75
    else:
        vram = free_vram_gb(gpu) if gpu else 0.0
    return {"ram_free_gb": ram, "vram_free_gb": vram, "ram_total_gb": total}


def fit_plan(step: dict[str, Any], tuned: dict[str, Any], model: Path, hw: dict[str, Any],
             mem: dict[str, float] | None = None) -> dict[str, Any]:
    """engine_fit.plan_fit for this model, build and the memory free right now."""
    from mewlith.engine_fit import plan_fit

    mem = mem or _free_memory(hw)
    try:
        model_gb = model.stat().st_size / 1024 ** 3
    except OSError:
        model_gb = 0.0
    return plan_fit(model_gb=model_gb, shape=_shape(model), context=int(tuned.get("context") or 4096),
                    kv_type=str(tuned.get("kv_type") or "f16"), gpu=bool(step["gpu"]),
                    vram_free_gb=float(mem.get("vram_free_gb") or 0), ram_free_gb=float(mem.get("ram_free_gb") or 0),
                    ram_total_gb=float(mem.get("ram_total_gb") or 0))


def _spec_for(step: dict[str, Any], tuned: dict[str, Any], model: Path, hw: dict[str, Any],
              mem: dict[str, float] | None = None) -> dict[str, Any]:
    spec = dict(tuned)
    gpu = hw.get("gpu") if isinstance(hw.get("gpu"), dict) else {}
    spec["backend"] = step["backend"]
    spec["gpu_layers"] = 999 if step["gpu"] else 0
    spec["vram_gb"] = (gpu or {}).get("vram_gb") or 0
    try:
        spec["model_gb"] = model.stat().st_size / 1024 ** 3
    except OSError:
        spec["model_gb"] = 0
    # Auto-fit: a context window and GPU layers that fit the memory free right now (partial offload when the
    # whole model does not fit on the card). On a build with --fit, llama.cpp then places the layers exactly.
    plan = fit_plan(step, tuned, model, hw, mem)
    spec["fit_plan"] = plan
    spec["context"] = int(plan["context"])
    if step["gpu"]:
        spec["gpu_layers"] = int(plan["gpu_layers"]) if plan["offload"] != "cpu" else 0
    # Speculative decoding is opt-in (MEWLITH_LLAMA_DRAFT=1). Measured with Qwen2.5-3B + the 0.5B draft:
    # RTX 5060 CUDA 148 -> 93 tok/s, Vulkan 150 -> 57-67 tok/s, and on an 8-core CPU between +14% and -45%
    # depending on load. One fast model on the GPU beats a model plus a draft for these sizes.
    if (os.environ.get("MEWLITH_LLAMA_DRAFT") or "").strip().lower() not in ("1", "on", "true", "yes"):
        spec["draft_model"] = ""
    return spec


def ensure_running(model_id: str | None = None, *, allow_download: bool = True) -> str:
    """Start llama-server for the selected model (or ``model_id``). Returns the OpenAI-compatible base URL.

    Engine builds are tried best first for this computer (offline_tune.plan: e.g. CUDA, then Vulkan, then the
    CPU build). A GPU build that will not download or start is skipped and remembered, so the next start goes
    straight to the build that worked. On the CPU build the model is tried with the settings tuned for this PC,
    then with safe settings (no flash attention, f16 KV cache, 4k context), and then the smaller downloaded models
    are tried for this session only. The choice in Settings is not changed, and ``load_state()["note"]`` says what
    happened so the chat can tell the user.
    """
    from mewlith.engine_fit import action_for
    from mewlith.offline_tune import BACKENDS, safe_spec, tune

    def get_runtime(key: tuple | None = None) -> dict[str, Any]:
        if not allow_download:
            return ensure_runtime(key, allow_download=False)
        return ensure_runtime(key) if key is not None else ensure_runtime()

    wanted = model_id or _selected()
    model = _installed_path(wanted or "")
    if model is None:
        raise ValueError("Choose a downloaded model in Settings > Offline AI first.")
    if _PROC is not None and _PROC.poll() is None and _PROC_PORT and _PROC_MODEL:
        if _PROC_MODEL == str(model) or (model_id is None and _LOAD.get("fallback_for") == str(model)):
            _LOAD["load_seconds"] = 0.0  # already warm: this reply pays no load time
            return f"http://127.0.0.1:{_PROC_PORT}/v1"
    _LOAD["_started_at"] = time.monotonic()
    stop()
    _LOAD.pop("failure_code", None)
    hw = _hw()
    tuned = tune(hw)
    tuned["context"] = _context(hw)
    tuned["cache_reuse"] = 256
    tuned["draft_model"] = _draft_for(str(wanted), hw)
    mem = _free_memory(hw)
    steps = plan_backends(hw)
    first_gpu = next((s for s in steps if s.get("gpu")), None) if steps else None
    preflight = fit_plan(first_gpu or {"backend": "cpu", "gpu": False}, tuned, model, hw, mem)
    size = model.stat().st_size
    smaller = []
    for other in installed_ids():
        path = _installed_path(other)
        if other != wanted and path is not None and path.stat().st_size < size:
            smaller.append((other, path))
    smaller.sort(key=lambda entry: entry[1].stat().st_size)
    if model_id is not None and not allow_download:
        smaller.clear()
    fit_error = ""
    if not preflight["fits"]:
        fit_error = (
            f"{_label(str(wanted))} is too large for this computer right now: it needs about {preflight['need_gb']:.1f} GB "
            f"and there are {preflight['ram_free_gb']:.1f} GB of RAM and {preflight['vram_free_gb']:.1f} GB of graphics "
            "memory free."
        )
        # An explicit Test must still report the requested model. For ordinary
        # chat, go straight to a downloaded fallback if it fits the CPU.
        cpu_fit = {"backend": "cpu", "gpu": False}
        fallback_tune = safe_spec(tuned)
        smaller = [(other, path) for other, path in smaller
                   if fit_plan(cpu_fit, fallback_tune, path, hw, mem)["fits"]]
        if model_id is not None or not smaller:
            _LOAD.update({"state": "error", "percent": 0, "fit": preflight, "failure_code": "model_too_large"})
            raise ValueError(f"{fit_error} Close other apps and try again, or choose a smaller model in Settings > Offline AI.")
        steps = [step for step in steps if not step["gpu"]]
    if not steps:
        get_runtime()
        steps = [{"backend": "cpu", "key": None, "gpu": False, "why": "only build"}]
    failures: list[str] = []
    causes: list[str] = []
    tried: list[str] = []
    gpu_failed: list[str] = []
    _LOAD.update({"state": "loading", "model": wanted, "percent": 0, "note": "", "fallback_for": None,
                  "backend": None, "backend_label": None})
    cpu_info: dict[str, Any] | None = None
    for step in steps:
        label = BACKENDS.get(step["backend"], step["backend"])
        _LOAD.update({"attempt": label, "percent": 0})
        try:
            info = get_runtime(step["key"])
        except Exception as exc:  # noqa: BLE001 - try the next build
            if not allow_download and isinstance(exc, FileNotFoundError):
                tried.append(label)
                continue
            failures.append(f"{label}: could not get this build ({str(exc)[:120]})")
            tried.append(label)
            if step["gpu"]:
                gpu_failed.append(step["backend"])
            continue
        binary = Path(info.get("binary") or "")
        if not binary.is_file():
            failures.append(f"{label}: {info.get('message') or 'not available on this computer'}")
            tried.append(label)
            continue
        if not step["gpu"]:
            cpu_info = info
            break
        spec = _spec_for(step, tuned, model, hw, mem)
        _LOAD["fit"] = spec.get("fit_plan")
        url, why = _start_once(binary, model, spec, f"{label}, tuned settings")
        if url:
            return _started(url, wanted, wanted, step, label, hw, gpu_failed, note="")
        cause = _cause_of(why)
        causes.append(cause)
        if cause == "memory" and int(spec.get("gpu_layers") or 0):
            # the estimate was too hopeful (another app grabbed graphics memory): half the layers on the card
            layers = int((spec.get("fit_plan") or {}).get("layers") or 32)
            half = dict(spec, fit=False, gpu_layers=max(1, min(int(spec["gpu_layers"]), layers) // 2),
                        context=min(int(spec["context"]), 4096))
            url, why2 = _start_once(binary, model, half, f"{label}, {half['gpu_layers']} layers on the GPU")
            if url:
                return _started(url, wanted, wanted, step, label, hw, gpu_failed,
                                note=f"Part of the model runs on the CPU because graphics memory was short ({why}).")
            causes.append(_cause_of(why2))
        failures.append(f"{label}: {why}")
        tried.append(label)
        gpu_failed.append(step["backend"])
    if cpu_info is None:
        _remember_backend(hw, None, gpu_failed)
        _LOAD.update({"state": "error", "percent": 0})
        if not allow_download:
            _LOAD["failure_code"] = next((c for c in causes if c != "unknown"),
                                         "engine_startup" if failures else "engine_missing")
        todo = action_for(causes) if causes else (
            "install the offline engine from Settings > Offline AI"
        )
        raise ValueError(
            f"The built-in engine could not start on this computer. Tried {'; '.join(failures) or 'nothing'}. "
            f"What to do: {todo}. "
            f"Engine log: {engine_log_path()}."
        )
    cpu_step = {"backend": "cpu", "key": None, "gpu": False}
    cpu_label = BACKENDS["cpu"]
    binary = Path(cpu_info.get("binary") or "")
    cpu_tuned = _spec_for(cpu_step, tuned, model, hw, mem)
    _LOAD["fit"] = cpu_tuned.get("fit_plan")
    attempts: list[tuple[str, Path, dict[str, Any], str]] = [
        (str(wanted), model, cpu_tuned, "tuned settings"),
        (str(wanted), model, safe_spec(cpu_tuned), "safe settings (CPU only, no flash attention, f16 cache, 4k context)"),
    ]
    if fit_error:
        attempts.clear()
        failures.append(fit_error)
    for other, path in smaller:
        spec = safe_spec(_spec_for(cpu_step, tuned, path, hw, mem))
        spec["draft_model"] = ""
        attempts.append((other, path, spec, "a smaller downloaded model"))
    for which, path, spec, attempt in attempts:
        _LOAD.update({"attempt": attempt, "model": which, "percent": 0})
        url, why = _start_once(binary, path, spec, attempt)
        if url is None and attempt.startswith("safe"):
            cpu = Path(cpu_info.get("cpu_binary") or "")
            if cpu.is_file() and cpu != binary:
                url, why = _start_once(cpu, path, spec, attempt + " on the CPU engine")
        if url:
            note = ""
            if which != wanted:
                note = (f"{_label(str(wanted))} would not load ({failures[-1] if failures else 'unknown'}), "
                        f"so {_label(which)} is answering for now. Your choice in Settings is unchanged.")
                _LOAD["fallback_for"] = str(model)
            elif spec is not cpu_tuned:
                note = f"{_label(which)} loaded with safe settings because the tuned settings failed ({failures[-1]})."
            elif tried:
                note = f"Running on the CPU because {', '.join(tried)} did not start here. Mewlith will use the CPU next time."
            return _started(url, wanted, which, cpu_step, cpu_label, hw, gpu_failed, note=note)
        causes.append(_cause_of(why))
        failures.append(f"{attempt}: {why}")
    _remember_backend(hw, None, gpu_failed)
    _LOAD.update({"state": "error", "percent": 0})
    _LOAD["failure_code"] = next((c for c in causes if c != "unknown"), "crash")
    main = next((f for f in failures if f.startswith(("tuned", "safe"))), failures[-1] if failures else "")
    raise ValueError(
        f"The built-in engine could not load {_label(str(wanted))}: {main.split(': ', 1)[-1]}. "
        f"What to do: {action_for(causes)}. "
        f"Tried {'; '.join(failures)}. Engine log: {engine_log_path()}."
    )


def _started(url: str, wanted: Any, which: str, step: dict[str, Any], label: str, hw: dict[str, Any],
             gpu_failed: list[str], *, note: str) -> str:
    touch()
    _ensure_watcher()
    _remember_backend(hw, step["backend"], gpu_failed)
    started_at = _LOAD.pop("_started_at", None)
    _LOAD.update({"state": "ready", "percent": 100, "note": note, "model": which,
                  "backend": step["backend"], "backend_label": label,
                  "load_seconds": round(time.monotonic() - started_at, 1) if started_at else 0.0})
    return url


def complete(messages: list[dict[str, Any]], *, max_tokens: int = 512, temperature: float = 0.0,
             json_mode: bool = False, timeout: float = 120) -> str:
    """One reply from the warm built-in engine. Loads the model on the first call and keeps it."""
    url = ensure_running().rstrip("/") + "/chat/completions"
    _loopback_http(url)
    body: dict[str, Any] = {"model": active_filename() or "local", "messages": messages,
                            "max_tokens": max_tokens, "temperature": temperature, "stream": False}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    touch()
    try:
        with _local_open(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError) as exc:
        raise ValueError(f"The built-in model did not answer: {exc}") from exc
    finally:
        touch()
    choices = data.get("choices") or []
    message = (choices[0].get("message") or {}) if choices else {}
    reply = str(message.get("content") or message.get("reasoning_content") or "").strip()
    if not reply:
        raise ValueError("The built-in model returned an empty reply.")
    return reply


def iter_chat(messages: list[dict[str, Any]], *, max_tokens: int = 1024, temperature: float = 0.2,
              timeout: float = 180):
    """Yield text tokens from llama-server. Closing the response cancels the rest."""
    global _ACTIVE_RESP
    url = ensure_running().rstrip("/") + "/chat/completions"
    _loopback_http(url)
    body = {"model": active_filename() or "local", "messages": messages, "stream": True,
            "temperature": temperature, "max_tokens": max_tokens}
    request = urllib.request.Request(url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    begin_generation()
    touch()
    try:
        with _local_open(request, timeout=timeout) as response:
            _ACTIVE_RESP = response
            try:
                while not generation_cancelled():
                    line = response.readline()
                    if not line:
                        break
                    token = token_from_sse(line.decode("utf-8", "replace"))
                    if token:
                        yield token
            finally:
                _ACTIVE_RESP = None
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        if generation_cancelled():
            return
        raise ValueError(f"The built-in model stopped streaming: {exc}") from exc
    finally:
        touch()


def tokens_per_second(data: dict[str, Any]) -> float | None:
    """Generation speed from llama.cpp's answer (its own timings; None when it did not report them)."""
    t = data.get("timings") if isinstance(data, dict) else None
    if isinstance(t, dict):
        v = t.get("predicted_per_second")
        if isinstance(v, (int, float)) and v > 0:
            return round(float(v), 1)
        n, ms = t.get("predicted_n"), t.get("predicted_ms")
        if isinstance(n, (int, float)) and isinstance(ms, (int, float)) and n > 0 and ms > 0:
            return round(n * 1000.0 / ms, 1)
    return None


def test_model(model_id: str, *, diagnostic: bool = False) -> dict[str, Any]:
    """Load one downloaded model and ask it for a short reply. No network after the files exist.

    Testing does not change which model is in use (it used to save the tested model as the selection,
    so pressing Test on one row silently switched chat to that model).
    """
    if _installed_path(model_id) is None:
        raise ValueError("That model is not downloaded yet.")
    started = time.monotonic()
    try:
        if diagnostic:
            try:
                url = ensure_running(model_id, allow_download=False)
            except (OSError, ValueError) as exc:
                from mewlith.offline_doctor import DoctorError, classify

                code = classify(exc, phase="startup", engine_code=_LOAD.get("failure_code"))
                raise DoctorError(code) from exc
        else:
            url = ensure_running(model_id)
        loaded = time.monotonic()
        if _PROC_MODEL != str(_installed_path(model_id)):
            raise ValueError(_LOAD.get("note") or "That model would not load on this computer.")
        path = _installed_path(model_id)
        body = {"model": path.name if path else model_id,
                "messages": [{"role": "user", "content": "In one short sentence, say hello to a new user."}],
                "max_tokens": 64, "temperature": 0,
                "chat_template_kwargs": {"enable_thinking": False}}
        chat = url.rstrip("/") + "/chat/completions"
        _loopback_http(chat)
        request = urllib.request.Request(chat,
                                         data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        with _local_open(request, timeout=180) as response:
            data = json.loads(response.read().decode("utf-8") or "{}")
    except ValueError:
        raise
    except (urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError) as exc:
        if diagnostic:
            from mewlith.offline_doctor import DoctorError, classify

            raise DoctorError(classify(exc, phase="generation")) from exc
        raise ValueError(f"The model did not answer: {exc}") from exc
    choices = data.get("choices") or []
    message = (choices[0].get("message") or {}) if choices else {}
    reply = str(message.get("content") or "").strip()
    return {"ok": bool(reply), "model": model_id, "reply": reply[:150], "note": _LOAD.get("note") or "",
            "tokens_per_s": tokens_per_second(data),
            "seconds": round(time.monotonic() - started, 1), "engine": "llama.cpp",
            "load_seconds": round(loaded - started, 1), "reply_seconds": round(time.monotonic() - loaded, 1),
            "backend": runtime_status().get("backend")}


def prewarm_background(model_id: str | None = None) -> None:
    """Warm the selected local GGUF model in a background thread without downloading."""
    target = (model_id if isinstance(model_id, str) and model_id else None) or _selected()
    if not target or _installed_path(target) is None or not runtime_status().get("installed"):
        return
    if _PROC is not None and _PROC.poll() is None and _PROC_MODEL == target:
        return
    def _run() -> None:
        try:
            ensure_running(target, allow_download=False)
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True, name="mewlith-gguf-prewarm").start()


def reset_for_tests() -> None:
    """Stop a server and forget in-memory jobs. Does not delete files."""
    global _LAST_USED, _ACTIVE_RESP
    cancel_generation()
    stop()
    _JOBS.clear()
    _JOB_CONTROLS.clear()
    _HELP_CACHE.clear()
    _LOAD.update({"state": "idle", "model": None, "percent": 0, "attempt": "", "note": "", "fallback_for": None})
    _LAST_USED = 0.0
    _ACTIVE_RESP = None
    _GEN_CANCEL.clear()
    _LAST_FAIL.clear()
    _SHAPES.clear()


def _speed_safe() -> dict[str, Any]:
    try:
        return speed_diagnostics()
    except Exception:  # noqa: BLE001 - status must never fail
        return {}
