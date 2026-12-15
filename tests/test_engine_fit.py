"""Auto-fit and plain-English load errors for the built-in engine.

Regression for the 5.6.1 report on an RTX 5060 8 GB / 16 GB PC: "The built-in engine stopped while loading the model.
Pick a smaller model." for Llama 3.1 8B Q4_K_M (4.9 GB), which fits. Reproduced on that PC: the cause was
"error: invalid argument: --mmap" (llama.cpp b12360 renamed the option), not the model size.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

import pytest

from mewlith import engine_fit as ef
from mewlith import gguf_runtime, settings

LLAMA8B = {"arch": "llama", "layers": 32, "kv_heads": 8, "key_length": 128, "value_length": 128,
           "train_context": 131072}


def _gguf(path: Path, meta: dict) -> Path:
    def s(x: str) -> bytes:
        b = x.encode()
        return struct.pack("<Q", len(b)) + b
    body = b""
    for k, v in meta.items():
        if isinstance(v, str):
            body += s(k) + struct.pack("<I", 8) + s(v)
        elif isinstance(v, list):
            body += s(k) + struct.pack("<I", 9) + struct.pack("<IQ", 8, len(v)) + b"".join(s(x) for x in v)
        else:
            body += s(k) + struct.pack("<I", 4) + struct.pack("<I", v)
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 0, len(meta)) + body)
    return path


def test_gguf_shape_reads_the_header(tmp_path):
    p = _gguf(tmp_path / "m.gguf", {"general.architecture": "llama", "tokenizer.ggml.tokens": ["a", "b", "c"],
                                    "llama.block_count": 32, "llama.attention.head_count": 32,
                                    "llama.attention.head_count_kv": 8, "llama.embedding_length": 4096,
                                    "llama.context_length": 131072})
    assert ef.gguf_shape(p) == LLAMA8B
    assert ef.gguf_shape(tmp_path / "missing.gguf") is None
    (tmp_path / "bad.gguf").write_bytes(b"nope")
    assert ef.gguf_shape(tmp_path / "bad.gguf") is None


def test_kv_cache_size_matches_llama_8b():
    assert ef.kv_gb(LLAMA8B, 8192, "q8_0") == pytest.approx(0.53, abs=0.01)
    assert ef.kv_gb(LLAMA8B, 8192, "f16") == pytest.approx(1.0, abs=0.01)


def test_8b_fits_fully_on_an_8gb_card_with_6gb_free():
    # measured on YasinMain: 6.1 GB free before loading, 5.1 GB used after (CUDA and Vulkan)
    plan = ef.plan_fit(model_gb=4.58, shape=LLAMA8B, context=8192, kv_type="q8_0", gpu=True,
                       vram_free_gb=6.1, ram_free_gb=9, ram_total_gb=15.6)
    assert plan["offload"] == "full" and plan["gpu_layers"] == 999 and plan["context"] == 8192 and plan["fits"]


def test_smaller_window_before_partial_offload():
    plan = ef.plan_fit(model_gb=4.58, shape=LLAMA8B, context=16384, kv_type="q8_0", gpu=True,
                       vram_free_gb=6.1, ram_free_gb=9, ram_total_gb=15.6)
    assert plan["offload"] == "full" and plan["context"] == 8192


def test_partial_offload_when_the_card_is_busy():
    plan = ef.plan_fit(model_gb=4.58, shape=LLAMA8B, context=8192, kv_type="q8_0", gpu=True,
                       vram_free_gb=4.0, ram_free_gb=9, ram_total_gb=15.6)
    assert plan["offload"] == "partial" and 0 < plan["gpu_layers"] < 32 and plan["fits"]


def test_cpu_only_and_too_large():
    cpu = ef.plan_fit(model_gb=4.58, shape=LLAMA8B, context=8192, kv_type="q8_0", gpu=False,
                      vram_free_gb=0, ram_free_gb=9, ram_total_gb=15.6)
    assert cpu["offload"] == "cpu" and cpu["gpu_layers"] == 0 and cpu["fits"]
    huge = ef.plan_fit(model_gb=40, shape=LLAMA8B, context=8192, kv_type="q8_0", gpu=True,
                       vram_free_gb=6, ram_free_gb=9, ram_total_gb=15.6)
    assert not huge["fits"] and huge["need_gb"] > 40


@pytest.mark.parametrize("code,log,cause,words", [
    (1, "error: invalid argument: --mmap", "flag", "--mmap"),
    (0xC0000135, "", "dll", "0xc0000135"),
    (1, "ggml_cuda_init: failed to initialize CUDA: no CUDA-capable device is detected", "driver", "driver"),
    (1, "cudaMalloc failed: out of memory", "memory", "graphics memory"),
    (1, "gguf_init_from_file_impl: failed to read magic", "model", "damaged"),
    (1, "llama_model_load: error loading model: unknown model architecture: 'foo'", "unsupported_model", "architecture"),
    (0xC000001D, "", "isa", "instructions"),
])
def test_explain_failure(code, log, cause, words):
    got, text = ef.explain_failure(code, log, backend="cuda")
    assert got == cause and words in text
    assert "smaller model" not in text


def test_timeout_is_explained():
    cause, text = ef.explain_failure(None, "", timeout_s=300)
    assert cause == "timeout" and "300 s" in text
    assert "MEWLITH_LLAMA_LOAD_S" in ef.action_for([cause])


def _model(name: str, size: int) -> str:
    path = Path(os.environ["MEWLITH_DATA_DIR"]) / "x" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" + b"\0" * size)
    return gguf_runtime.import_file(path)["id"]


@pytest.fixture
def nvidia(monkeypatch, tmp_path):
    gguf_runtime.reset_for_tests()
    exe = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    bins = {}
    for tag in ("cuda", "vulkan", "cpu"):
        b = tmp_path / tag / exe
        b.parent.mkdir(parents=True)
        b.write_text("x")
        bins[tag] = b
    hw = {"ram_gb": 16, "cpus": 10, "physical_cores": 10, "isa": "avx2", "os": "Windows", "arch": "AMD64",
          "gpu": {"name": "RTX 5060", "kind": "nvidia", "vram_gb": 8, "driver": "610.88"}}
    monkeypatch.setattr(gguf_runtime, "_hw", lambda: hw)
    monkeypatch.setattr(gguf_runtime.sys, "platform", "win32")
    monkeypatch.setattr(gguf_runtime, "_machine_key", lambda: "AMD64")
    monkeypatch.setattr(gguf_runtime, "_free_memory",
                        lambda hw: {"ram_free_gb": 9.0, "vram_free_gb": 6.1, "ram_total_gb": 15.6})

    def runtime(key=None):
        tag = "cpu" if key is None or len(key) == 2 else ("cuda" if key[2].startswith("cuda") else key[2])
        return {"binary": str(bins[tag]), "cpu_binary": str(bins["cpu"])}

    monkeypatch.setattr(gguf_runtime, "ensure_runtime", runtime)
    yield hw
    gguf_runtime.reset_for_tests()


def test_gpu_out_of_memory_retries_with_part_of_the_model_on_the_cpu(monkeypatch, nvidia):
    started = []

    def start(binary, model, spec, attempt):
        started.append((Path(binary).parent.name, spec.get("fit", True), int(spec["gpu_layers"])))
        if len(started) == 1:
            gguf_runtime._LAST_FAIL["cause"] = "memory"
            return None, "it ran out of graphics memory while loading"
        return "http://127.0.0.1:9/v1", ""

    monkeypatch.setattr(gguf_runtime, "_start_once", start)
    settings.update({"gguf_model": _model("m.gguf", 100)})
    gguf_runtime.ensure_running()
    assert started[0][0] == "cuda" and started[1][0] == "cuda"
    assert started[1][1] is False and 0 < started[1][2] < 999
    assert "Part of the model runs on the CPU" in gguf_runtime.load_state()["note"]


def test_too_large_is_said_before_starting(monkeypatch, nvidia):
    monkeypatch.setattr(gguf_runtime, "_free_memory",
                        lambda hw: {"ram_free_gb": 0.5, "vram_free_gb": 0.2, "ram_total_gb": 0.0})
    monkeypatch.setattr(gguf_runtime, "_start_once", lambda *a: pytest.fail("must not start"))
    settings.update({"gguf_model": _model("big.gguf", 4000)})
    monkeypatch.setattr(gguf_runtime, "fit_plan", lambda *a, **k: {"fits": False, "need_gb": 5.6, "ram_free_gb": 0.5,
                                                                  "vram_free_gb": 0.2})
    with pytest.raises(ValueError) as err:
        gguf_runtime.ensure_running()
    assert "needs about 5.6 GB" in str(err.value) and "0.5 GB of RAM" in str(err.value)


def test_final_error_names_the_cause_and_the_fix(monkeypatch, nvidia):
    def start(binary, model, spec, attempt):
        gguf_runtime._LAST_FAIL["cause"] = "flag"
        return None, "this engine build does not accept the option --mmap (a Mewlith bug, fixed in a newer version)"

    monkeypatch.setattr(gguf_runtime, "_start_once", start)
    settings.update({"gguf_model": _model("m.gguf", 100)})
    with pytest.raises(ValueError) as err:
        gguf_runtime.ensure_running()
    text = str(err.value)
    assert "--mmap" in text and "update Mewlith in Settings > Updates" in text
    assert "Pick a smaller model" not in text and "pick a smaller model" not in text
