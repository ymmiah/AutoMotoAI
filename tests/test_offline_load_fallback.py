"""Offline AI load failures: the selected model is respected, safe settings and smaller models are tried,
and the message says what happened. Regression for 5.6.2-beta.1 ("The built-in engine stopped while
loading the model. Pick a smaller model." on a PC that could run it).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from mewlith import gguf_runtime, settings


@pytest.fixture(autouse=True)
def _reset():
    gguf_runtime.reset_for_tests()
    yield
    gguf_runtime.reset_for_tests()


def _model(name: str, size: int) -> str:
    path = Path(os.environ["MEWLITH_DATA_DIR"]) / "x" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"GGUF" + b"\0" * size)
    return gguf_runtime.import_file(path)["id"]


@pytest.fixture
def engine(monkeypatch, tmp_path):
    binary = tmp_path / ("llama-server.exe" if sys.platform == "win32" else "llama-server")
    binary.write_text("x")
    monkeypatch.setattr(gguf_runtime, "ensure_runtime", lambda key=None: {"binary": str(binary), "cpu_binary": str(binary)})
    monkeypatch.setattr(gguf_runtime, "_hw", lambda: {"ram_gb": 16, "cpus": 8, "physical_cores": 4, "gpu": None})
    calls: list[tuple[str, dict]] = []
    return binary, calls


def test_tuned_failure_retries_with_safe_settings(monkeypatch, engine):
    _, calls = engine
    big = _model("big.gguf", 4000)
    settings.update({"gguf_model": big})

    def start(binary, model, spec, attempt):
        calls.append((Path(model).name.removeprefix("custom-"), spec))
        if spec.get("flash_attn"):
            return None, "the engine exited with code 1: error: invalid argument: -fa"
        return "http://127.0.0.1:1/v1", ""

    monkeypatch.setattr(gguf_runtime, "_start_once", start)
    assert gguf_runtime.ensure_running() == "http://127.0.0.1:1/v1"
    # an Apple Silicon runner also tries its Metal build first, so the count differs by platform
    assert {c[0] for c in calls} == {"big.gguf"} and len(calls) >= 2
    assert calls[-1][1]["gpu_layers"] == 0 and calls[-1][1]["kv_type"] == "f16" and not calls[-1][1]["flash_attn"]
    assert "safe settings" in gguf_runtime.load_state()["note"]
    assert settings.get("gguf_model") == big


def test_falls_back_to_a_smaller_model_without_changing_the_choice(monkeypatch, engine):
    _, calls = engine
    big = _model("big.gguf", 4000)
    small = _model("small.gguf", 100)
    settings.update({"gguf_model": big})

    def start(binary, model, spec, attempt):
        calls.append((Path(model).name.removeprefix("custom-"), spec))
        return (None, "out of memory") if Path(model).name.endswith("big.gguf") else ("http://127.0.0.1:2/v1", "")

    monkeypatch.setattr(gguf_runtime, "_start_once", start)
    gguf_runtime.ensure_running()
    assert calls[-1][0] == "small.gguf"
    assert "answering for now" in gguf_runtime.load_state()["note"]
    assert settings.get("gguf_model") == big
    assert small


def test_every_attempt_failing_gives_an_actionable_message(monkeypatch, engine):
    big = _model("big.gguf", 4000)
    settings.update({"gguf_model": big})
    monkeypatch.setattr(gguf_runtime, "_start_once", lambda *a: (None, "the engine exited with code 3"))
    with pytest.raises(ValueError) as err:
        gguf_runtime.ensure_running()
    text = str(err.value)
    assert "Pick a smaller model." not in text
    assert "safe settings" in text and "Offline AI Doctor" in text and "llama-server.log" in text


def test_the_selected_model_is_the_one_started(monkeypatch, engine):
    _, calls = engine
    a = _model("aaa.gguf", 50)
    b = _model("bbb.gguf", 60)
    settings.update({"gguf_model": b})
    monkeypatch.setattr(gguf_runtime, "_start_once",
                        lambda binary, model, spec, attempt: (calls.append((Path(model).name.removeprefix("custom-"), spec)) or ("http://127.0.0.1:3/v1", "")))
    gguf_runtime.ensure_running()
    assert calls[0][0] == "bbb.gguf"
    assert a


def test_pressing_test_does_not_switch_the_model_in_use(monkeypatch, engine):
    a = _model("aaa.gguf", 50)
    b = _model("bbb.gguf", 60)
    settings.update({"gguf_model": a})
    monkeypatch.setattr(gguf_runtime, "ensure_running", lambda model_id=None: (_ for _ in ()).throw(ValueError("stop here")))
    with pytest.raises(ValueError):
        gguf_runtime.test_model(b)
    assert settings.get("gguf_model") == a


@pytest.mark.skipif(not os.environ.get("MEWLITH_TEST_LLAMA_SERVER") or not os.environ.get("MEWLITH_TEST_GGUF"),
                    reason="needs a real llama-server and a small GGUF")
def test_a_real_engine_loads_with_the_built_command(monkeypatch):
    exe = Path(os.environ["MEWLITH_TEST_LLAMA_SERVER"])
    model_id = gguf_runtime.import_file(Path(os.environ["MEWLITH_TEST_GGUF"]))["id"]
    settings.update({"gguf_model": model_id})
    monkeypatch.setattr(gguf_runtime, "ensure_runtime", lambda key=None: {"binary": str(exe), "cpu_binary": str(exe)})
    url = gguf_runtime.ensure_running()
    assert url.startswith("http://127.0.0.1:")
    assert gguf_runtime.load_state()["note"] == ""
    log = gguf_runtime.engine_log_path().read_text(encoding="utf-8", errors="replace")
    assert "-lm mmap" in log and "invalid argument" not in log


def test_memory_preflight_tries_smaller_download_and_keeps_selection(monkeypatch, engine):
    _, calls = engine
    big = _model("big.gguf", 4000)
    small = _model("small.gguf", 100)
    settings.update({"gguf_model": big})
    original_fit = gguf_runtime.fit_plan

    def fit(step, tuned, path, hw, mem=None):
        plan = original_fit(step, tuned, path, hw, mem)
        return dict(plan, fits=path.name.endswith("small.gguf"))

    def start(binary, model, spec, attempt):
        calls.append((Path(model).name, spec))
        return "http://127.0.0.1:1/v1", ""

    monkeypatch.setattr(gguf_runtime, "fit_plan", fit)
    monkeypatch.setattr(gguf_runtime, "_start_once", start)
    assert gguf_runtime.ensure_running() == "http://127.0.0.1:1/v1"
    assert len(calls) == 1 and calls[0][0].endswith("small.gguf")
    assert "answering for now" in gguf_runtime.load_state()["note"]
    assert gguf_runtime.load_state()["model"] == small
    assert settings.get("gguf_model") == big
    with pytest.raises(ValueError, match="too large"):
        gguf_runtime.ensure_running(big)


def test_kimi_vl_sized_model_failing_to_load_reports_error_not_ready(monkeypatch, engine):
    # Issue 8: a Kimi-VL-sized model that cannot load must end in an honest
    # error state with a reason code and recovery, never "ready"/done.
    big = _model("kimi-vl.gguf", 9000)
    settings.update({"gguf_model": big})
    monkeypatch.setattr(gguf_runtime, "_start_once",
                        lambda *a: (None, "it ran out of memory while loading"))
    with pytest.raises(ValueError) as err:
        gguf_runtime.ensure_running()
    text = str(err.value)
    assert "smaller model" in text and "Offline AI" in text
    state = gguf_runtime.load_state()
    assert state["state"] == "error" and state["failure_code"] == "memory"
    assert settings.get("gguf_model") == big  # the user's choice is not silently changed


def test_load_seconds_recorded_and_zero_when_already_warm(monkeypatch, engine):
    big = _model("warm.gguf", 100)
    settings.update({"gguf_model": big})
    monkeypatch.setattr(gguf_runtime, "_start_once",
                        lambda *a: ("http://127.0.0.1:9/v1", ""))
    gguf_runtime.ensure_running()
    assert gguf_runtime.load_state()["load_seconds"] >= 0
    assert "_started_at" not in gguf_runtime.load_state()

    class _Warm:
        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    path = gguf_runtime._installed_path(big)
    monkeypatch.setattr(gguf_runtime, "_PROC", _Warm())
    monkeypatch.setattr(gguf_runtime, "_PROC_PORT", 9)
    monkeypatch.setattr(gguf_runtime, "_PROC_MODEL", str(path))
    gguf_runtime._LOAD["load_seconds"] = 42.0
    assert gguf_runtime.ensure_running() == "http://127.0.0.1:9/v1"
    assert gguf_runtime.load_state()["load_seconds"] == 0.0  # warm: no load paid by this reply
