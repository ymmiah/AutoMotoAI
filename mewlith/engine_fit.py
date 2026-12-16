"""Fit a GGUF model to this computer before llama-server starts, and explain a failed start in plain words.

Pure helpers (no process is started) so they can be unit-tested with made-up hardware:

* gguf_shape reads the few header fields that decide the KV-cache size (layers, KV heads, head size).
* plan_fit picks the context window and how many layers go to the graphics card so the model fits in free
  graphics memory and RAM: everything on the GPU when it fits, a smaller window when that makes it fit, otherwise
  a partial offload (the rest runs on the CPU), and a clear "needs about N GB" answer when even that cannot work.
* explain_failure turns llama-server's exit code and log into the cause and what to do about it.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess  # nosec B404 - only nvidia-smi / vm_stat with fixed arguments
import sys
from pathlib import Path
from typing import Any, BinaryIO

GIB = 1024 ** 3
# bytes per KV-cache element for the cache types the app uses
KV_BYTES = {"f32": 4.0, "f16": 2.0, "bf16": 2.0, "q8_0": 34 / 32, "q5_1": 24 / 32, "q5_0": 22 / 32,
            "q4_1": 20 / 32, "q4_0": 18 / 32}
# Measured on an RTX 5060 (CUDA and Vulkan, b12360, Llama 3.1 8B Q4_K_M, 8k q8_0 cache): weights + KV cache +
# compute buffers came within 0.1 GB of model + KV. The overhead and headroom keep the desktop, the browser and
# the driver's own reservation working.
GPU_OVERHEAD_GB = 0.5
GPU_HEADROOM_GB = 0.35
RAM_HEADROOM_GB = 1.0
MIN_CONTEXT = 4096

_TYPE_SIZE = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_TYPE_FMT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?", 10: "<Q", 11: "<q", 12: "<d"}


def _read(f: BinaryIO, n: int) -> bytes:
    data = f.read(n)
    if len(data) != n:
        raise ValueError("truncated GGUF header")
    return data


def _string(f: BinaryIO) -> str:
    (n,) = struct.unpack("<Q", _read(f, 8))
    if n > 1 << 20:
        raise ValueError("GGUF string too long")
    return _read(f, n).decode("utf-8", errors="replace")


def _value(f: BinaryIO, kind: int, keep: bool) -> Any:
    if kind == 8:
        return _string(f)
    if kind == 9:
        (inner,) = struct.unpack("<I", _read(f, 4))
        (count,) = struct.unpack("<Q", _read(f, 8))
        if inner == 8:
            for _ in range(count):
                (n,) = struct.unpack("<Q", _read(f, 8))
                f.seek(n, 1)
            return None
        size = _TYPE_SIZE.get(inner)
        if size is None:
            raise ValueError("unknown GGUF array type")
        if keep and count <= 4096:
            return list(struct.unpack("<" + _TYPE_FMT[inner][1] * count, _read(f, size * count)))
        f.seek(size * count, 1)
        return None
    fmt = _TYPE_FMT.get(kind)
    if fmt is None:
        raise ValueError("unknown GGUF value type")
    return struct.unpack(fmt, _read(f, _TYPE_SIZE[kind]))[0]


def gguf_shape(path: Path | str) -> dict[str, Any] | None:
    """Layers, KV heads and head sizes from a GGUF header, or None when the file cannot be read."""
    try:
        with open(path, "rb") as f:
            if _read(f, 4) != b"GGUF":
                return None
            (version,) = struct.unpack("<I", _read(f, 4))
            if version < 2:
                return None
            _tensors, count = struct.unpack("<QQ", _read(f, 16))
            meta: dict[str, Any] = {}
            for _ in range(min(count, 100000)):
                key = _string(f)
                (kind,) = struct.unpack("<I", _read(f, 4))
                keep = not key.startswith("tokenizer.")
                value = _value(f, kind, keep)
                if keep and value is not None:
                    meta[key] = value
    except (OSError, ValueError, struct.error):
        return None
    arch = str(meta.get("general.architecture") or "")
    if not arch:
        return None

    def num(name: str, default: float = 0) -> float:
        value = meta.get(f"{arch}.{name}")
        if isinstance(value, list):
            value = max(value) if value else default
        try:
            return float(value) if value is not None else default
        except (TypeError, ValueError):
            return default

    layers = int(num("block_count"))
    heads = int(num("attention.head_count"))
    kv_heads = int(num("attention.head_count_kv", heads))
    embed = int(num("embedding_length"))
    head_dim = int(embed / heads) if heads else 0
    key_len = int(num("attention.key_length", head_dim))
    value_len = int(num("attention.value_length", key_len))
    if not layers or not kv_heads or not key_len:
        return None
    return {"arch": arch, "layers": layers, "kv_heads": kv_heads, "key_length": key_len,
            "value_length": value_len, "train_context": int(num("context_length"))}


def kv_gb(shape: dict[str, Any] | None, context: int, kv_type: str = "f16") -> float:
    """KV-cache size in GiB for one sequence of 'context' tokens. A 7-8B guess when the header is unknown."""
    if not shape:
        shape = {"layers": 32, "kv_heads": 8, "key_length": 128, "value_length": 128}
    per = KV_BYTES.get(str(kv_type or "f16"), 2.0)
    elems = int(shape["layers"]) * int(shape["kv_heads"]) * (int(shape["key_length"]) + int(shape["value_length"]))
    return elems * int(context) * per / GIB


def _contexts(context: int, train: int) -> list[int]:
    top = int(context)
    if train and train < top:
        top = max(train, 512)
    out = [top]
    while out[-1] > MIN_CONTEXT:
        out.append(max(MIN_CONTEXT, out[-1] // 2))
    return out


def plan_fit(*, model_gb: float, shape: dict[str, Any] | None, context: int, kv_type: str, gpu: bool,
             vram_free_gb: float, ram_free_gb: float, ram_total_gb: float = 0.0) -> dict[str, Any]:
    """Context window and GPU layers that fit. Pure.

    Returns {"context", "offload": "full"|"partial"|"cpu", "gpu_layers", "layers", "need_gb", "vram_free_gb",
    "ram_free_gb", "fits", "why"}. gpu_layers is 999 for "everything" (llama.cpp's own --fit then places the
    layers), a number for a partial offload, and 0 on the CPU.
    """
    layers = int((shape or {}).get("layers") or 32)
    train = int((shape or {}).get("train_context") or 0)
    sizes = _contexts(context, train)
    plan: dict[str, Any] = {"layers": layers, "vram_free_gb": round(vram_free_gb, 2),
                            "ram_free_gb": round(ram_free_gb, 2), "model_gb": round(model_gb, 2)}
    gpu_room = vram_free_gb - GPU_OVERHEAD_GB - GPU_HEADROOM_GB
    if gpu and vram_free_gb > 0:
        for ctx in sizes:
            need = model_gb + kv_gb(shape, ctx, kv_type)
            if need <= gpu_room:
                why = ("fits in graphics memory" if ctx == sizes[0]
                       else f"fits in graphics memory with a {ctx // 1024}k window")
                return {**plan, "context": ctx, "offload": "full", "gpu_layers": 999,
                        "need_gb": round(need + GPU_OVERHEAD_GB, 2), "fits": True, "why": why}
        # partial offload: keep the window (up to 8k) and put as many layers on the card as fit; the rest on the CPU
        ctx = min(sizes[0], 8192)
        kv = kv_gb(shape, ctx, kv_type)
        per_layer = (model_gb + kv) / layers
        on_gpu = max(0, min(layers - 1, int(gpu_room / per_layer))) if per_layer > 0 else 0
        rest = (model_gb + kv) * (layers - on_gpu) / layers
        if on_gpu > 0 and rest + RAM_HEADROOM_GB <= ram_free_gb:
            return {**plan, "context": ctx, "offload": "partial", "gpu_layers": on_gpu,
                    "need_gb": round(model_gb + kv + GPU_OVERHEAD_GB, 2), "fits": True,
                    "why": f"{on_gpu} of {layers} layers on the graphics card, the rest on the CPU"}
    for ctx in sizes:
        need = model_gb + kv_gb(shape, ctx, kv_type)
        if need + RAM_HEADROOM_GB <= ram_free_gb:
            return {**plan, "context": ctx, "offload": "cpu", "gpu_layers": 0, "need_gb": round(need, 2),
                    "fits": True,
                    "why": "runs on the CPU" if ctx == sizes[0] else f"runs on the CPU with a {ctx // 1024}k window"}
    ctx = sizes[-1]
    need = model_gb + kv_gb(shape, ctx, kv_type)
    # The model file is memory-mapped, so the system can page it in: it only truly cannot work when it is larger
    # than all the RAM plus the free graphics memory.
    room = max(0.0, gpu_room) if gpu else 0.0
    total = (ram_total_gb or ram_free_gb) + room
    fits = need + RAM_HEADROOM_GB <= total
    return {**plan, "context": ctx, "offload": "partial" if room > 0 else "cpu",
            "gpu_layers": max(0, min(layers - 1, int(layers * room / need))) if room > 0 else 0,
            "need_gb": round(need, 2), "fits": fits,
            "why": "tight on memory: close other apps for a faster start" if fits else "too large for this computer"}


def free_ram_gb() -> float:
    """Available RAM in GiB (0 when unknown)."""
    try:
        if sys.platform == "win32":
            import ctypes

            class _Mem(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            mem = _Mem()
            mem.dwLength = ctypes.sizeof(_Mem)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):  # type: ignore[attr-defined]
                return float(mem.ullAvailPhys) / GIB
            return 0.0
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024 / GIB
        if sys.platform == "darwin":
            out = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=3)  # nosec B603 B607
            pages: dict[str, int] = {}
            for line in out.stdout.splitlines()[1:]:
                key, _, value = line.partition(":")
                value = value.strip(" .")
                if value.isdigit():
                    pages[key.strip()] = int(value)
            size = 16384 if os.uname().machine == "arm64" else 4096
            free = sum(pages.get(k, 0) for k in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"))
            return free * size / GIB
    except Exception:  # noqa: BLE001 - unknown is fine, the plan then uses total RAM
        return 0.0
    return 0.0


def free_vram_gb(gpu: dict[str, Any] | None) -> float:
    """Free graphics memory in GiB: nvidia-smi on NVIDIA, otherwise 85% of the card (the desktop uses some)."""
    gpu = gpu if isinstance(gpu, dict) else {}
    try:
        total = float(gpu.get("vram_gb") or 0)
    except (TypeError, ValueError):
        total = 0.0
    if gpu.get("kind") == "nvidia":
        try:
            smi = shutil.which("nvidia-smi")
        except Exception:  # noqa: BLE001 - a broken PATH lookup must not stop the engine
            smi = None
        if smi:
            try:
                out = subprocess.run([smi, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],  # nosec B603
                                     capture_output=True, text=True, timeout=3)
                values = [int(x) for x in out.stdout.split() if x.strip().isdigit()]
                if values:
                    return max(values) / 1024
            except Exception:  # noqa: BLE001
                pass
    return total * 0.85


_WIN_CODES = {
    0xC0000135: "dll",       # STATUS_DLL_NOT_FOUND
    0xC0000139: "dll",       # STATUS_ENTRYPOINT_NOT_FOUND (wrong DLL version)
    0xC000007B: "dll",       # STATUS_INVALID_IMAGE_FORMAT (32/64-bit mix-up)
    0xC000001D: "isa",       # STATUS_ILLEGAL_INSTRUCTION (CPU lacks AVX2/AVX-512)
    0xC0000005: "crash",     # access violation
    0xC0000409: "crash",     # stack buffer overrun / abort()
    0xC0000017: "memory",    # STATUS_NO_MEMORY
}


def explain_failure(code: int | None, log: str, *, timeout_s: float | None = None, backend: str = "",
                    plan: dict[str, Any] | None = None) -> tuple[str, str]:
    """(cause, plain-English sentence) for a llama-server start that failed. Pure."""
    text = log or ""
    low = text.lower()
    gpu_name = {"cuda": "NVIDIA CUDA", "vulkan": "Vulkan", "rocm": "ROCm", "metal": "Metal"}.get(backend, "")
    need = ""
    if plan and plan.get("need_gb"):
        need = (f" It needs about {float(plan['need_gb']):.1f} GB; this computer had "
                f"{float(plan.get('ram_free_gb') or 0):.1f} GB of RAM and "
                f"{float(plan.get('vram_free_gb') or 0):.1f} GB of graphics memory free.")
    if timeout_s is not None:
        return "timeout", (f"it was still loading after {int(timeout_s)} s (a slow or busy disk, or the computer is "
                           "short on memory)")
    m = re.search(r"invalid argument: (\S+)", text)
    if m:
        return "flag", (f"this engine build does not accept the option {m.group(1)} (a Mewlith bug, fixed in a newer "
                        "version)")
    if re.search(r"out of memory|outofdevicememory|failed to allocate|cudamalloc failed|unable to allocate|"
                 r"not enough memory|alloc[a-z_]* failed", low):
        where = "graphics memory" if gpu_name and re.search(r"cuda|vulkan|vk|device|gpu|rocm|metal", low) else "memory"
        return "memory", f"it ran out of {where} while loading.{need}".rstrip(".")
    if re.search(r"\.dll was not found|(cudart|cublas|ggml-cuda|vulkan-1|ggml-vulkan)[\w.-]*\.dll|"
                 r"cannot open shared object|library not loaded|error while loading shared libraries", low):
        lib = re.search(r"([\w.-]+\.(?:dll|so[\w.]*|dylib))", text, re.I)
        return "dll", (f"a file the {gpu_name or 'engine'} build needs is missing "
                       f"({lib.group(1) if lib else 'a runtime library'})")
    if re.search(r"no cuda-capable device|cuda driver version is insufficient|ggml_cuda_init: failed|"
                 r"no vulkan devices|vkcreateinstance failed|failed to initialize vulkan|no usable gpu", low):
        return "driver", f"the {gpu_name or 'graphics'} driver could not be used"
    if re.search(r"address already in use|failed to bind|couldn.t bind|bind.*10048", low):
        return "port_in_use", "the engine could not open its local port"
    if re.search(r"permission denied|access is denied", low):
        return "permissions", "the engine could not access one of its files"
    if re.search(r"no space left|disk is full|not enough space on the disk", low):
        return "disk_full", "the drive does not have enough free space"
    if "unknown model architecture" in low:
        return "unsupported_model", "this engine build does not know this model's architecture yet"
    if re.search(r"invalid magic|failed to read magic|gguf_init_from_file.*failed|data is not within the file bounds|"
                 r"corrupt|truncated", low):
        return "model", "the model file looks damaged or incomplete"
    if code is not None:
        kind = _WIN_CODES.get(code & 0xFFFFFFFF)
        status = hex(code & 0xFFFFFFFF)
        if kind == "dll":
            return "dll", f"Windows could not find a file the {gpu_name or 'engine'} build needs (code {status})"
        if kind == "isa":
            return "isa", f"this processor does not support the instructions this build uses (code {status})"
        if kind == "memory":
            return "memory", f"Windows ran out of memory while loading (code {status}).{need}".rstrip(".")
        if kind == "crash":
            return "crash", f"the engine crashed (code {status})"
    if re.search(r"failed to load model|error loading model", low):
        return "model", "the engine could not open the model file"
    tail = " | ".join([ln.strip() for ln in text.splitlines() if ln.strip()][-2:])[:200]
    return "unknown", f"the engine stopped (exit code {code})" + (f": {tail}" if tail else "")


_ACTION = {
    "memory": ("close apps that use the graphics card or a lot of memory (games, browsers, video editors) and try "
               "again, or choose a smaller model or Processor: CPU in Settings > Offline AI"),
    "flag": "update Mewlith in Settings > Updates",
    "dll": "update your graphics driver, or choose Processor: CPU in Settings > Offline AI",
    "driver": "update your graphics driver, or choose Processor: CPU in Settings > Offline AI",
    "unsupported_model": "choose a recommended text model in Settings > Offline AI",
    "port_in_use": "retry so the engine can choose another local port",
    "permissions": "check that your user account can read the offline files",
    "disk_full": "free disk space before trying again",
    "model": "delete the model in Settings > Offline AI and download it again (or update Mewlith for new models)",
    "isa": "choose Processor: CPU in Settings > Offline AI",
    "timeout": "close other apps and try again; on a slow disk set MEWLITH_LLAMA_LOAD_S=600",
}


def action_for(causes: list[str]) -> str:
    """What to do, for the most telling cause among the attempts (memory beats the rest)."""
    for cause in ("memory", "unsupported_model", "model", "flag", "dll", "driver", "isa", "timeout", "port_in_use", "permissions", "disk_full"):
        if cause in causes:
            return _ACTION[cause]
    return "open Offline AI Doctor in Settings for a local check"
