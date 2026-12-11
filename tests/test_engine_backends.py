"""Automatic engine build choice per GPU vendor, VRAM fit, fallback and memory of what worked."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from mewlith import gguf_runtime, local_llm, settings
from mewlith.offline_tune import BACKENDS, command_flags, plan, selection_matrix, tune

A = gguf_runtime._ASSETS


def names(steps):
    return [s["backend"] for s in steps]


def hw(gpu):
    return {"ram_gb": 16, "cpus": 12, "physical_cores": 6, "isa": "avx2", "gpu": gpu}


@pytest.mark.parametrize("gpu, plat, mach, want", [
    ({"kind": "nvidia", "vram_gb": 8, "driver": "581.57"}, "win32", "AMD64", ["cuda", "vulkan", "cpu"]),
    ({"kind": "nvidia", "vram_gb": 8, "driver": "472.12"}, "win32", "AMD64", ["vulkan", "cpu"]),
    ({"kind": "nvidia", "vram_gb": 12, "driver": "575.64"}, "linux", "x86_64", ["cuda", "vulkan", "cpu"]),
    ({"kind": "amd", "vram_gb": 8}, "win32", "AMD64", ["vulkan", "cpu"]),
    ({"kind": "amd", "vram_gb": 16, "rocm": True}, "linux", "x86_64", ["rocm", "vulkan", "cpu"]),
    ({"kind": "amd", "vram_gb": 16, "rocm": False}, "linux", "x86_64", ["vulkan", "cpu"]),
    ({"kind": "intel", "integrated": True}, "win32", "AMD64", ["vulkan", "cpu"]),
    ({"kind": "intel", "vram_gb": 16}, "linux", "x86_64", ["vulkan", "cpu"]),
    ({"kind": "adreno"}, "win32", "ARM64", ["opencl-adreno", "vulkan", "cpu"]),
    ({"kind": "apple"}, "darwin", "arm64", ["metal", "cpu"]),
    (None, "darwin", "x86_64", ["cpu"]),
    (None, "win32", "AMD64", ["cpu"]),
    ({"kind": "nvidia", "vram_gb": 1, "driver": "581.57"}, "win32", "AMD64", ["cpu"]),
])
def test_each_vendor_gets_the_right_build_order(gpu, plat, mach, want):
    assert names(plan(hw(gpu), plat, mach, A)) == want


def test_cuda_variant_follows_the_driver():
    new = plan(hw({"kind": "nvidia", "vram_gb": 8, "driver": "581.57"}), "win32", "AMD64", A)[0]
    assert new["key"] == ("win32", "AMD64", "cuda-13.5")
    mid = plan(hw({"kind": "nvidia", "vram_gb": 8, "driver": "560.94"}), "win32", "AMD64", A)[0]
    assert mid["key"] == ("win32", "AMD64", "cuda-12.4")
    lin = plan(hw({"kind": "nvidia", "vram_gb": 8, "driver": "575.64"}), "linux", "x86_64", A)[0]
    assert lin["key"] == ("linux", "x86_64", "cuda-12.8")
    # every CUDA build carries its pinned CUDA runtime next to it
    for key in A:
        if len(key) == 3 and key[2].startswith("cuda"):
            assert key in gguf_runtime._EXTRAS


def test_settings_override_processor_and_advanced_backend():
    nv = hw({"kind": "nvidia", "vram_gb": 8, "driver": "581.57"})
    assert names(plan(nv, "win32", "AMD64", A, processor="cpu")) == ["cpu"]
    assert names(plan(nv, "win32", "AMD64", A, backend="vulkan")) == ["vulkan", "cuda", "cpu"]
    intel = hw({"kind": "intel", "vram_gb": 16})
    assert names(plan(intel, "linux", "x86_64", A, backend="sycl"))[0] == "sycl"
    assert names(plan(intel, "win32", "AMD64", A, backend="openvino"))[0] == "openvino"
    weak = hw({"kind": "nvidia", "vram_gb": 1, "driver": "472.12"})
    assert names(plan(weak, "win32", "AMD64", A, processor="gpu")) == ["vulkan", "cpu"]
    # a build that is not published for this OS is skipped, never invented
    assert names(plan(hw({"kind": "apple"}), "darwin", "arm64", A, backend="cuda")) == ["metal", "cpu"]
    assert set(BACKENDS) >= {"auto", "cuda", "vulkan", "rocm", "sycl", "openvino", "opencl-adreno", "metal", "cpu"}


def test_what_worked_goes_first_and_what_failed_goes_last():
    nv = hw({"kind": "nvidia", "vram_gb": 8, "driver": "581.57"})
    assert names(plan(nv, "win32", "AMD64", A, last_good="vulkan")) == ["vulkan", "cuda", "cpu"]
    assert names(plan(nv, "win32", "AMD64", A, failed=["cuda"])) == ["vulkan", "cuda", "cpu"]
    # the user's explicit choice is still tried first even if it failed before
    assert names(plan(nv, "win32", "AMD64", A, backend="cuda", failed=["cuda"]))[0] == "cuda"


def test_gpu_layers_fit_the_card_instead_of_running_out_of_memory():
    spec = tune(hw({"kind": "nvidia", "vram_gb": 8, "driver": "581.57"}))
    flags = command_flags(spec)  # pinned build: llama.cpp fits the layers to free graphics memory
    assert flags[flags.index("-fit") + 1] == "on" and "-ngl" not in flags
    old = command_flags({**spec, "vram_gb": 4, "model_gb": 5.0},
                        supported=frozenset({"-c", "--n-gpu-layers", "--flash-attn"}))
    assert 0 < int(old[old.index("-ngl") + 1]) < 32
    fits = command_flags({**spec, "vram_gb": 8, "model_gb": 2.5},
                         supported=frozenset({"-c", "--n-gpu-layers"}))
    assert fits[fits.index("-ngl") + 1] == "999"
    cpu = command_flags(tune(hw(None)))
    assert cpu[cpu.index("-ngl") + 1] == "0" and "-fit" not in cpu


def test_speed_flags_threads_batch_cache_reuse_and_draft():
    spec = {**tune(hw(None)), "cache_reuse": 256, "draft_model": "/m/draft.gguf"}
    flags = command_flags(spec)
    assert flags[flags.index("-t") + 1] == "6" and flags[flags.index("-tb") + 1] == "12"
    assert flags[flags.index("--cache-reuse") + 1] == "256"
    assert flags[flags.index("-md") + 1] == "/m/draft.gguf" and "draft-simple" in flags
    assert flags[flags.index("-ngld") + 1] == "0"
    from mewlith.offline_tune import safe_spec

    safe = command_flags(safe_spec(spec))
    assert "-md" not in safe and "--cache-reuse" not in safe


def test_a_bigger_card_recommends_a_model_that_fits_on_it():
    view = gguf_runtime.recommend({"ram_gb": 32, "cpus": 12, "physical_cores": 6,
                                   "gpu": {"kind": "nvidia", "vram_gb": 6, "driver": "581.57"}})
    best = gguf_runtime.by_id(view["best"])
    assert best.download_gb + 1.2 <= 6


def _model(name: str, size: int) -> str:
    import os

    path = Path(os.environ["MEWLITH_DATA_DIR"]) / "x" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" + b"\0" * size)
    return gguf_runtime.import_file(path)["id"]


def test_a_gpu_build_that_will_not_start_falls_back_and_is_remembered(monkeypatch, tmp_path):
    gguf_runtime.reset_for_tests()
    exe = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    bins = {}
    for tag in ("cuda", "vulkan", "cpu"):
        b = tmp_path / tag / exe
        b.parent.mkdir(parents=True)
        b.write_text("x")
        bins[tag] = b
    nv = hw({"name": "RTX 5060", "kind": "nvidia", "vram_gb": 8, "driver": "581.57"})
    monkeypatch.setattr(gguf_runtime, "_hw", lambda: nv)
    monkeypatch.setattr(gguf_runtime.sys, "platform", "win32")
    monkeypatch.setattr(gguf_runtime, "_machine_key", lambda: "AMD64")

    def runtime(key=None):
        tag = "cpu" if key is None or len(key) == 2 else ("cuda" if key[2].startswith("cuda") else key[2])
        return {"binary": str(bins[tag]), "cpu_binary": str(bins["cpu"])}

    monkeypatch.setattr(gguf_runtime, "ensure_runtime", runtime)
    started = []

    def start(binary, model, spec, attempt):
        started.append(Path(binary).parent.name)
        if Path(binary).parent.name == "cuda":
            return None, "the engine exited with code 1: CUDA error: no kernel image"
        return "http://127.0.0.1:9/v1", ""

    monkeypatch.setattr(gguf_runtime, "_start_once", start)
    settings.update({"gguf_model": _model("m.gguf", 100)})
    gguf_runtime.ensure_running()
    assert started == ["cuda", "vulkan"]
    assert gguf_runtime.load_state()["backend"] == "vulkan"
    mem = gguf_runtime.backend_memory(nv)
    assert mem["last_good"] == "vulkan" and mem["failed"] == ["cuda"]
    gguf_runtime.stop()
    gguf_runtime._PROC = None
    started.clear()
    gguf_runtime.ensure_running()
    assert started == ["vulkan"]  # straight to what worked
    gguf_runtime.reset_for_tests()


def test_settings_accept_only_known_processor_and_backend():
    settings.update({"offline_processor": "gpu", "offline_backend": "vulkan"})
    assert settings.get("offline_processor") == "gpu"
    with pytest.raises(settings.SettingsError):
        settings.update({"offline_processor": "turbo"})
    with pytest.raises(settings.SettingsError):
        settings.update({"offline_backend": "directml"})


def test_linux_sysfs_detection_finds_amd_and_prefers_the_dedicated_card(monkeypatch, tmp_path):
    root = tmp_path / "drm"
    for card, vendor, vram in (("card0", "0x8086", None), ("card1", "0x1002", str(16 * 1024 ** 3))):
        dev = root / card / "device"
        dev.mkdir(parents=True)
        (dev / "vendor").write_text(vendor)
        if vram:
            (dev / "mem_info_vram_total").write_text(vram)
    real = local_llm.os.listdir
    monkeypatch.setattr(local_llm.os, "listdir", lambda p: real(root) if p == "/sys/class/drm" else real(p))
    real_open = open

    def fake_open(path, *a, **k):
        if str(path).startswith("/sys/class/drm"):
            path = str(path).replace("/sys/class/drm", str(root))
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)
    gpus = local_llm._linux_gpus()
    best = local_llm._pick(gpus)
    assert best["kind"] == "amd" and best["vram_gb"] == 16.0


def test_selection_matrix_covers_every_vendor():
    rows = {r["machine"]: r["order"] for r in selection_matrix()}
    assert rows["Windows x64, NVIDIA, driver 580 or newer"].startswith("cuda (cuda-13.5) > vulkan")
    assert rows["macOS, Apple Silicon"].startswith("metal")
    assert rows["Any PC, no GPU"] == "cpu"


def test_draft_model_is_opt_in(monkeypatch, tmp_path):
    from mewlith import gguf_runtime as gr
    m = tmp_path / "m.gguf"; m.write_bytes(b"x")
    tuned = {"draft_model": "/m/d.gguf"}
    monkeypatch.delenv("MEWLITH_LLAMA_DRAFT", raising=False)
    assert gr._spec_for({"backend": "cpu", "gpu": False}, tuned, m, {})["draft_model"] == ""
    assert gr._spec_for({"backend": "cuda", "gpu": True}, tuned, m, {})["draft_model"] == ""
    monkeypatch.setenv("MEWLITH_LLAMA_DRAFT", "1")
    assert gr._spec_for({"backend": "cpu", "gpu": False}, tuned, m, {})["draft_model"] == "/m/d.gguf"
    assert gr._spec_for({"backend": "vulkan", "gpu": True}, tuned, m, {})["draft_model"] == "/m/d.gguf"
