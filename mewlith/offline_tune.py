"""Hardware-aware llama.cpp settings for the built-in offline engine.

Threads follow physical cores. Context, batch size, memory mapping, flash
attention and KV-cache quantisation are picked so a 16 GB CPU-only PC can run
a Qwen 2.5 3B or 7B Q4 model without swapping. A Vulkan, CUDA or Metal build
is selected when one is published for this computer and a GPU is present.
"""

from __future__ import annotations

from typing import Any

# Minimum NVIDIA driver for each published CUDA build (CUDA 13.x needs the R580 driver, 12.8 needs R570,
# 12.4 needs R551). Newest first: the first one this driver can run is used.
CUDA_MIN_DRIVER: dict[str, float] = {"cuda-13.5": 580.0, "cuda-12.8": 570.0, "cuda-12.4": 551.0}
# Below this much dedicated graphics memory a GPU build is slower than the CPU build, so it is skipped.
MIN_GPU_VRAM_GB = 2.0
# Folders each GPU build is unpacked into (the CPU build keeps the runtime folder itself).
GPU_DIR_TAGS = ("cuda", "vulkan", "rocm", "sycl", "openvino", "opencl-adreno", "metal")
# The choices the Settings "Advanced" list offers. Labels are what the user reads.
BACKENDS: dict[str, str] = {
    "auto": "Automatic (best for this computer)",
    "cuda": "NVIDIA CUDA",
    "vulkan": "Vulkan (NVIDIA, AMD, Intel, Qualcomm)",
    "rocm": "AMD ROCm / HIP",
    "sycl": "Intel SYCL (oneAPI)",
    "openvino": "Intel OpenVINO",
    "opencl-adreno": "Qualcomm Adreno (OpenCL)",
    "metal": "Apple Metal",
    "cpu": "CPU only (optimised build)",
}
PROCESSORS = ("auto", "gpu", "cpu")


def physical_threads(hw: dict[str, Any] | None) -> int:
    """One llama.cpp worker per physical core. Logical CPUs count as half when SMT is on."""
    hw = hw or {}
    try:
        physical = int(hw.get("physical_cores") or 0)
    except (TypeError, ValueError):
        physical = 0
    if physical > 0:
        return physical
    try:
        logical = int(hw.get("cpus") or 0)
    except (TypeError, ValueError):
        logical = 0
    if logical <= 1:
        return 1
    return max(1, logical // 2)


def tune(hw: dict[str, Any] | None) -> dict[str, Any]:
    """Return llama-server settings for this computer. Pure: no process is started."""
    hw = hw or {}
    try:
        ram = float(hw.get("ram_gb") or 0)
    except (TypeError, ValueError):
        ram = 0.0
    gpu = hw.get("gpu") or {}
    if not isinstance(gpu, dict):
        gpu = {}
    try:
        vram = float(gpu.get("vram_gb") or 0)
    except (TypeError, ValueError):
        vram = 0.0
    kind = str(gpu.get("kind") or "")
    isa = str(hw.get("isa") or "baseline")
    threads = physical_threads(hw)
    if ram >= 32 or vram >= 12:
        context = 16384
    elif ram >= 15:
        context = 8192
    elif ram >= 7:
        context = 4096
    else:
        context = 2048
    if ram >= 15 or vram >= 6:
        batch, ubatch = 512, 256
    else:
        batch, ubatch = 256, 128
    # q8_0 keeps an 8k context next to a 7B Q4 file inside 16 GB. Smaller PCs use q4_0.
    if vram >= 8 and ram >= 24:
        kv = "f16"
    elif ram >= 12 or vram >= 4:
        kv = "q8_0"
    else:
        kv = "q4_0"
    gpu_layers = 0
    backend = "cpu"
    weak = bool(vram) and vram < MIN_GPU_VRAM_GB and kind != "apple"
    if kind == "nvidia" and not weak and (vram >= MIN_GPU_VRAM_GB or not vram):
        backend, gpu_layers = ("cuda" if driver_version(gpu) >= min(CUDA_MIN_DRIVER.values()) else "vulkan"), 999
    elif kind == "apple":
        backend, gpu_layers = "metal", 999
    elif kind == "adreno":
        backend, gpu_layers = "opencl-adreno", 999
    elif not weak and (kind in {"vulkan", "amd", "intel"} or (vram >= MIN_GPU_VRAM_GB and kind not in {"", "cpu", "none"})):
        backend, gpu_layers = "vulkan", 999
    elif isa == "avx512":
        backend = "cpu-avx512"
    elif isa == "avx2":
        backend = "cpu-avx2"
    try:
        logical = int(hw.get("cpus") or 0)
    except (TypeError, ValueError):
        logical = 0
    return {
        "threads": threads,
        # prompt processing is compute-bound and uses every logical CPU; generation is memory-bound
        "threads_batch": max(threads, logical),
        "context": context,
        "batch": batch,
        "ubatch": ubatch,
        "mmap": True,
        "flash_attn": True,
        "kv_type": kv,
        "gpu_layers": gpu_layers,
        "backend": backend,
        "isa": isa,
    }


def command_flags(spec: dict[str, Any], *, context: int | None = None,
                  supported: frozenset[str] | set[str] | None = None) -> list[str]:
    """llama-server flags. ``context`` overrides the tuned window when the caller already chose one.

    ``supported`` is the set of option names the actual ``llama-server --help`` printed (see
    ``gguf_runtime.supported_flags``). llama.cpp renames options between builds: b12360 removed
    ``--mmap`` / ``--no-mmap`` in favour of ``--load-mode`` and the server then refuses to start
    ("error: invalid argument: --mmap"), which the app reported as "stopped while loading the model".
    When ``supported`` is ``None`` (help could not be read) the syntax of the pinned build is used.
    """
    ctx = int(context if context is not None else spec["context"])
    sup = supported
    def has(*names: str) -> bool:
        return sup is None or any(n in sup for n in names)

    flags = [
        "-c", str(ctx),
        "-t", str(int(spec["threads"])),
        "-b", str(int(spec["batch"])),
        "-ub", str(int(spec["ubatch"])),
    ]
    mmap = spec.get("mmap", True)
    if sup is None or "--load-mode" in sup:
        flags.extend(["-lm", "mmap" if mmap else "none"])
    elif mmap and "--mmap" in sup:
        flags.append("--mmap")
    elif not mmap and "--no-mmap" in sup:
        flags.append("--no-mmap")
    fa = bool(spec.get("flash_attn"))
    if has("--flash-attn"):
        flags.extend(["-fa", "on" if fa else "off"])
    kv = str(spec.get("kv_type") or "f16")
    if kv != "f16" and has("--cache-type-k"):
        flags.extend(["-ctk", kv, "-ctv", kv])
    tb = int(spec.get("threads_batch") or 0)
    if tb > int(spec["threads"]) and has("--threads-batch"):
        flags.extend(["-tb", str(tb)])
    layers = int(spec.get("gpu_layers") or 0)
    if layers and spec.get("fit", True) and has("--fit"):
        # GPU: let llama.cpp place as many layers as fit in free graphics memory (it keeps a safety margin),
        # so a model larger than the card runs partly on the CPU instead of failing with "out of memory".
        # -ngl must stay unset for --fit to choose it.
        flags.extend(["-fit", "on"])
    elif has("--n-gpu-layers", "--gpu-layers"):
        # say 0 explicitly: newer builds default to "auto" offload, which a CPU-only retry must not use
        flags.extend(["-ngl", str(layers_for_vram(spec) if layers else 0)])
    reuse = int(spec.get("cache_reuse") or 0)
    if reuse and has("--cache-reuse"):
        # reuse the cached prompt when a chat's history shifts, instead of re-reading all of it
        flags.extend(["--cache-reuse", str(reuse)])
    draft = str(spec.get("draft_model") or "")
    if draft and has("--spec-draft-model", "--model-draft", "-md"):
        flags.extend(["-md", draft])
        if has("--spec-type"):
            flags.extend(["--spec-type", "draft-simple"])
        if has("--spec-draft-n-max"):
            flags.extend(["--spec-draft-n-max", str(int(spec.get("draft_max") or 8))])
        if has("--spec-draft-p-min"):
            flags.extend(["--spec-draft-p-min", "0.5"])
        if kv != "f16" and has("--cache-type-k-draft", "-ctkd"):
            flags.extend(["-ctkd", kv, "-ctvd", kv])
        if not layers and has("--spec-draft-ngl", "-ngld", "--gpu-layers-draft"):
            flags.extend(["-ngld", "0"])
    slots = int(spec.get("parallel") or 1)
    if has("--parallel"):
        # one chat at a time on a desktop: 4 slots x the context would multiply the KV-cache memory
        flags.extend(["-np", str(slots)])
    return flags


def safe_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """The settings most likely to load anywhere: CPU only, no flash attention, f16 KV, smaller window."""
    safe = dict(spec)
    safe.update({"gpu_layers": 0, "flash_attn": False, "kv_type": "f16", "draft_model": "", "cache_reuse": 0,
                 "context": min(int(spec.get("context") or 4096), 4096),
                 "batch": min(int(spec.get("batch") or 256), 256),
                 "ubatch": min(int(spec.get("ubatch") or 128), 128),
                 "mmap": True, "parallel": 1})
    return safe


def backend_label(binary_name: str, spec: dict[str, Any]) -> str:
    """What the engine really uses, for the Settings line: never claim GPU offload on a CPU build."""
    if int(spec.get("gpu_layers") or 0) and offload_with_binary(binary_name, spec):
        name = (binary_name or "").lower()
        for tag, label in (("cuda", "GPU offload (CUDA)"), ("vulkan", "GPU offload (Vulkan)"),
                           ("rocm", "GPU offload (ROCm)"), ("sycl", "GPU offload (SYCL)"),
                           ("openvino", "GPU offload (OpenVINO)"), ("opencl-adreno", "GPU offload (Adreno OpenCL)"),
                           ("metal", "GPU offload (Metal)")):
            if tag in name:
                return label
        return "GPU offload (Metal)" if spec.get("backend") == "metal" else "GPU offload"
    return "CPU only"


def offload_with_binary(binary_name: str, spec: dict[str, Any]) -> bool:
    """GPU layer offload only when this file is a GPU build, or the Apple build (Metal)."""
    name = (binary_name or "").replace("\\", "/").lower()
    if any(f"/{tag}" in name or f"-{tag}" in name for tag in GPU_DIR_TAGS):
        return True
    return spec.get("backend") == "metal"


def choose_asset_key(platform: str, machine: str, spec: dict[str, Any],
                     available: dict[tuple, Any]) -> tuple:
    """Best published asset that exists. Falls back to the plain CPU build."""
    backend = str(spec.get("backend") or "cpu")
    isa = str(spec.get("isa") or "")
    order: list[tuple] = []
    if backend in {"cuda", "vulkan", "metal", "cpu-avx512", "cpu-avx2"}:
        order.append((platform, machine, backend))
    if backend == "cuda":
        order.extend(k for k in ((platform, machine, v) for v in CUDA_MIN_DRIVER) if k in available)
        # Vulkan needs only the graphics driver (no CUDA runtime download) and runs on NVIDIA RTX 50 too
        order.append((platform, machine, "vulkan"))
    if isa == "avx512":
        order.append((platform, machine, "cpu-avx512"))
    if isa in {"avx512", "avx2"}:
        order.append((platform, machine, "cpu-avx2"))
    order.append((platform, machine))
    seen: set[tuple] = set()
    for key in order:
        if key in seen:
            continue
        seen.add(key)
        if key in available:
            return key
    return (platform, machine)


def driver_version(gpu: Any) -> float:
    """NVIDIA driver as a number (e.g. 581.57). 0 when unknown."""
    if not isinstance(gpu, dict):
        return 0.0
    parts = str(gpu.get("driver") or "").split(".")
    try:
        return float(parts[0] + "." + parts[1]) if len(parts) > 1 else float(parts[0] or 0)
    except ValueError:
        return 0.0


def layers_for_vram(spec: dict[str, Any]) -> int:
    """GPU layers when the engine cannot fit them itself (an older build without --fit).

    All layers when the model and about 1.5 GB of headroom fit in graphics memory. Otherwise a share of a
    typical 32-layer model, so the rest runs on the CPU instead of the load failing for lack of memory.
    """
    layers = int(spec.get("gpu_layers") or 0)
    vram = float(spec.get("vram_gb") or 0)
    size = float(spec.get("model_gb") or 0)
    if not layers or not vram or not size or spec.get("backend") == "metal":
        return layers
    if layers < 999:
        return layers  # already fitted (engine_fit.plan_fit chose a partial offload)
    room = vram - 1.5
    if size <= room:
        return layers
    return max(0, int(32 * room / size))


def _gpu_of(hw: dict[str, Any] | None) -> dict[str, Any]:
    gpu = (hw or {}).get("gpu") or {}
    return gpu if isinstance(gpu, dict) else {}


def _vram(gpu: dict[str, Any]) -> float:
    try:
        return float(gpu.get("vram_gb") or 0)
    except (TypeError, ValueError):
        return 0.0


def backend_key(backend: str, platform: str, machine: str, gpu: dict[str, Any] | None,
                available: dict[tuple, Any]) -> tuple | None:
    """The published llama.cpp asset for one backend on this OS/CPU, or None when there is none."""
    gpu = gpu or {}
    if backend == "cpu":
        key: tuple = (platform, machine)
        return key if key in available else None
    if backend == "metal":
        key = (platform, machine)
        return key if platform == "darwin" and machine == "arm64" and key in available else None
    if backend == "cuda":
        drv = driver_version(gpu)
        for variant, need in CUDA_MIN_DRIVER.items():
            key = (platform, machine, variant)
            if key in available and drv >= need:
                return key
        return None
    key = (platform, machine, backend)
    return key if key in available else None


def auto_order(hw: dict[str, Any] | None, platform: str, machine: str) -> list[str]:
    """Best-first backends for this computer when the user leaves Processor on Automatic.

    NVIDIA: CUDA when the driver is new enough, then Vulkan. AMD: Vulkan, except Linux with ROCm installed
    (ROCm first). Intel Arc / iGPU: Vulkan (SYCL and OpenVINO are opt-in). Apple Silicon: Metal. Intel Mac: CPU.
    Snapdragon (Windows on Arm): Adreno OpenCL, then Vulkan. A missing or weak GPU (under 2 GB): CPU.
    The CPU build is always last, so something always starts.
    """
    gpu = _gpu_of(hw)
    kind = str(gpu.get("kind") or "").lower()
    vram = _vram(gpu)
    weak = bool(vram) and vram < MIN_GPU_VRAM_GB and kind != "apple"
    if platform == "darwin":
        order = ["metal"] if machine == "arm64" else []
    elif weak or kind in ("", "none", "cpu"):
        order = []
    elif kind == "nvidia":
        order = ["cuda", "vulkan"]
    elif kind == "amd":
        order = ["rocm", "vulkan"] if platform == "linux" and gpu.get("rocm") else ["vulkan"]
    elif kind == "adreno":
        order = ["opencl-adreno", "vulkan"]
    else:  # intel and any other GPU with a Vulkan driver
        order = ["vulkan"]
    return order + ["cpu"]


def plan(hw: dict[str, Any] | None, platform: str, machine: str, available: dict[tuple, Any], *,
         processor: str = "auto", backend: str = "auto", last_good: str | None = None,
         failed: tuple[str, ...] | list[str] = ()) -> list[dict[str, Any]]:
    """Ordered engine builds to try: backend id, asset key, whether it offloads to the GPU, and why.

    ``processor`` is the simple Settings switch (auto / gpu / cpu). ``backend`` is the Advanced choice. A build
    that worked before on this computer (``last_good``) is tried first; ones that failed here (``failed``) move
    to the end unless the user picked them by name. The CPU build is always the last resort.
    """
    processor = processor if processor in PROCESSORS else "auto"
    backend = backend if backend in BACKENDS else "auto"
    gpu = _gpu_of(hw)
    if processor == "cpu" or backend == "cpu":
        names, why = ["cpu"], "you chose CPU in Settings"
    else:
        names, why = auto_order(hw, platform, machine), "automatic choice for this computer"
        if processor == "gpu" and names == ["cpu"] and platform != "darwin" and gpu.get("kind"):
            names, why = ["vulkan", "cpu"], "you chose GPU in Settings"
        if backend != "auto":
            names = [backend] + [n for n in names if n != backend]
            why = f"you chose {BACKENDS[backend]} in Settings"
        elif last_good and last_good in names:
            names = [last_good] + [n for n in names if n != last_good]
            why = "worked last time on this computer"
        bad = [n for n in names if n in failed and n != backend and n != "cpu"]
        names = [n for n in names if n not in bad and n != "cpu"] + bad + ["cpu"]
    out: list[dict[str, Any]] = []
    for name in dict.fromkeys(names):
        key = backend_key(name, platform, machine, gpu, available)
        if key is None:
            continue
        out.append({"backend": name, "key": key, "gpu": name != "cpu",
                    "why": why if not out else f"fallback after {out[-1]['backend']}"})
    return out


def selection_matrix() -> list[dict[str, str]]:
    """What Automatic picks for common machines (docs, Doctor and tests). Pure."""
    from mewlith.gguf_runtime import _ASSETS

    rows = [
        ("Windows x64, NVIDIA, driver 580 or newer", "win32", "AMD64", {"kind": "nvidia", "vram_gb": 8, "driver": "581.57"}),
        ("Windows x64, NVIDIA, driver 551 to 579", "win32", "AMD64", {"kind": "nvidia", "vram_gb": 6, "driver": "560.94"}),
        ("Windows x64, NVIDIA, older driver", "win32", "AMD64", {"kind": "nvidia", "vram_gb": 4, "driver": "472.12"}),
        ("Windows x64, AMD Radeon", "win32", "AMD64", {"kind": "amd", "vram_gb": 8}),
        ("Windows x64, Intel Arc or Iris Xe", "win32", "AMD64", {"kind": "intel"}),
        ("Windows on Arm, Snapdragon X (Adreno)", "win32", "ARM64", {"kind": "adreno"}),
        ("Linux x64, NVIDIA, driver 580 or newer", "linux", "x86_64", {"kind": "nvidia", "vram_gb": 12, "driver": "580.95"}),
        ("Linux x64, NVIDIA, driver 570 to 579", "linux", "x86_64", {"kind": "nvidia", "vram_gb": 12, "driver": "575.64"}),
        ("Linux x64, AMD with ROCm installed", "linux", "x86_64", {"kind": "amd", "vram_gb": 16, "rocm": True}),
        ("Linux x64, AMD without ROCm", "linux", "x86_64", {"kind": "amd", "vram_gb": 8}),
        ("Linux x64, Intel GPU", "linux", "x86_64", {"kind": "intel"}),
        ("Linux arm64, no GPU", "linux", "aarch64", None),
        ("macOS, Apple Silicon", "darwin", "arm64", {"kind": "apple"}),
        ("macOS, Intel", "darwin", "x86_64", None),
        ("Any PC, GPU with under 2 GB", "win32", "AMD64", {"kind": "nvidia", "vram_gb": 1, "driver": "581.57"}),
        ("Any PC, no GPU", "win32", "AMD64", None),
    ]
    out = []
    for label, plat, mach, gpu in rows:
        steps = plan({"gpu": gpu}, plat, mach, _ASSETS)
        names = [s["backend"] + (f" ({s['key'][2]})" if s["backend"] == "cuda" else "") for s in steps]
        out.append({"machine": label, "order": " > ".join(names)})
    return out
