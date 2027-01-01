"""Regression tests for Phase 1 (fast AI & streaming), Phase 2 (resumable downloads), and Phase 3 (headless updater)."""
from __future__ import annotations

import json
import os
import stat
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import free_router, gguf_runtime, local_llm, providers, router, server, settings


# ---------------- Phase 1: Routing, pooling, fast models, Qwen3 thinking, streaming ----------------

def test_fast_online_default_models():
    assert providers.REGISTRY["groq"].text_model == "qwen/qwen3.8-27b"
    assert providers.REGISTRY["groq"].strong_model == "openai/gpt-oss-120b"
    assert providers.REGISTRY["nim"].text_model == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert providers.REGISTRY["nim"].vision_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert providers.REGISTRY["cerebras"].text_model == "llama3.1-8b"
    assert providers.REGISTRY["sambanova"].text_model == "Meta-Llama-3.1-8B-Instruct"


def test_http_client_pooling_reuses_client(monkeypatch):
    class FakeClient:
        def __init__(self, **kw):
            self.kw = kw
            self.is_closed = False

        def close(self):
            self.is_closed = True

    class FakeHttpx:
        Client = FakeClient
        Timeout = lambda **kw: kw
        Limits = lambda **kw: kw

    import sys

    providers.reset_http_pool()
    monkeypatch.setitem(sys.modules, "httpx", FakeHttpx)
    spec = providers.REGISTRY["groq"]
    c1 = providers._pooled_http(spec, spec.base_url or "", 30.0)
    c2 = providers._pooled_http(spec, spec.base_url or "", 30.0)
    assert c1 is c2
    providers.reset_http_pool()
    assert c1.is_closed is True


def test_gguf_build_command_disables_reasoning_and_load_timeouts():
    cmd = gguf_runtime.build_command(
        Path("/fake/llama-server"),
        Path("/fake/qwen3-8b.gguf"),
        18080,
        8192,
        spec={"threads": 6, "threads_batch": 12, "context": 8192, "batch": 512, "ubatch": 256,
              "mmap": True, "flash_attn": True, "kv_type": "q8_0", "gpu_layers": 999, "backend": "cuda"},
        supported=frozenset({"--load-mode", "--flash-attn", "--cache-type-k", "--threads-batch", "--reasoning-budget"}),
    )
    assert "--reasoning-budget" in cmd
    assert cmd[cmd.index("--reasoning-budget") + 1] == "0"
    assert gguf_runtime._load_timeout(gpu=True) == 45.0
    assert gguf_runtime._load_timeout(gpu=False) == 90.0
    assert gguf_runtime._FATAL_LOG_RE.search("CUDA error: out of memory")


def test_sse_parts_handles_content_and_reasoning_content():
    c, r = gguf_runtime.sse_parts_from_line('data: {"choices":[{"delta":{"reasoning_content":"step 1"}}]}')
    assert c is None and r == "step 1"
    c2, r2 = gguf_runtime.sse_parts_from_line('data: {"choices":[{"delta":{"content":"Hello!"}}]}')
    assert c2 == "Hello!" and r2 is None
    assert gguf_runtime.token_from_sse('data: {"choices":[{"delta":{"content":"Hi"}}]}') == "Hi"


def test_iter_ask_streams_tokens_and_fails_over_before_first_token(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "test-nim")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")
    settings.update({"offline": False, "provider_order": ["nim", "groq"]})

    def fake_iter(spec, msgs, model, key, **kw):
        if spec.id == "nim":
            raise providers.ProviderError("nim", "rate limited", status=429, transient=True)
        yield "Hello "
        yield "fast!"

    monkeypatch.setattr(providers, "iter_complete", fake_iter)
    events = list(router.iter_ask("hi", prefer="nim"))
    tokens = [e["token"] for e in events if e["type"] == "token"]
    done = [e["answer"] for e in events if e["type"] == "done"]
    assert "".join(tokens) == "Hello fast!"
    assert len(done) == 1 and done[0].provider == "groq"


def test_free_router_catalog_is_cached():
    c1 = free_router.catalog()
    c2 = free_router.catalog()
    assert c1 is c2


def test_task_sse_stream_endpoint_returns_events(monkeypatch):
    client = TestClient(server.app)
    monkeypatch.setenv("GROQ_API_KEY", "test-groq")

    def fake_turn(spec, msgs, model, key, **kw):
        return "Hello there!", []

    monkeypatch.setattr(providers, "complete_turn", fake_turn)
    H = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r = client.post("/api/agent", headers=H, json={"messages": [{"role": "user", "content": "hi"}], "prefer": "groq"})
    assert r.status_code == 200
    tid = r.json()["task_id"]
    with client.stream("GET", f"/api/tasks/{tid}/stream?since=0", headers=H) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "data:" in body
    assert "Hello there!" in body


# ---------------- Phase 2: Resumable Range downloads, pause/resume/cancel, jobs API ----------------

def test_download_preserves_part_and_resumes_with_range_header(tmp_path: Path, monkeypatch):
    full_payload = b"GGUF" + b"A" * 100 + b"B" * 100
    dest = tmp_path / "test-model.gguf"
    part = tmp_path / "test-model.gguf.part"
    part.write_bytes(full_payload[:104])  # simulate prior 50% progress
    seen_ranges: list[str | None] = []

    class FakeResp:
        def __init__(self, body: bytes, status: int = 206):
            self._body = body
            self._pos = 0
            self.status = status
            self.headers = {"Content-Length": str(len(body))}

        def read(self, n: int = -1) -> bytes:
            if self._pos >= len(self._body):
                return b""
            chunk = self._body[self._pos:self._pos + (n if n > 0 else len(self._body))]
            self._pos += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout=None):
        seen_ranges.append(req.headers.get("Range"))
        return FakeResp(full_payload[104:], status=206)

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    gguf_runtime._JOBS["m"] = {"id": "m", "state": "downloading", "percent": 0}
    gguf_runtime._download("https://huggingface.co/example/repo/resolve/main/m.gguf?download=true",
                           dest, expected=None, job="m", gguf=True)
    assert seen_ranges == ["bytes=104-"]
    assert dest.read_bytes() == full_payload
    assert not part.exists()


def test_pause_and_cancel_download_endpoints():
    client = TestClient(server.app)
    gguf_runtime._JOBS["qwen2.5-0.5b"] = {
        "id": "qwen2.5-0.5b", "state": "downloading", "percent": 50,
        "bytes": 200_000_000, "total_bytes": 400_000_000, "speed_bps": 10_000_000, "eta_s": 20,
    }
    H = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r_jobs = client.get("/api/local/gguf/jobs", headers=H)
    assert r_jobs.status_code == 200
    assert r_jobs.json()["jobs"]["qwen2.5-0.5b"]["speed_bps"] == 10_000_000

    r_pause = client.post("/api/local/gguf/pull/pause", headers=H, json={"id": "qwen2.5-0.5b"})
    assert r_pause.status_code == 200 and r_pause.json()["state"] == "paused"

    r_cancel = client.post("/api/local/gguf/pull/cancel", headers=H, json={"id": "qwen2.5-0.5b"})
    assert r_cancel.status_code == 200 and r_cancel.json()["state"] == "cancelled"


# ---------------- Phase 3: Headless native engine updater ----------------

def test_install_scripts_support_headless_and_shell_is_executable():
    root = Path(__file__).resolve().parent.parent
    ps1 = (root / "scripts" / "install.ps1").read_text(encoding="utf-8")
    sh_path = root / "scripts" / "install.sh"
    sh = sh_path.read_text(encoding="utf-8")
    assert "[switch]$Headless" in ps1
    assert "MEWLITH_STEP|" in ps1
    assert "--headless" in sh
    assert "MEWLITH_STEP|100|" in sh
    # Check the mode git stores, not the local checkout (Windows has no exec bit).
    import subprocess
    tracked = subprocess.check_output(["git", "ls-files", "-s", "--", "scripts/install.sh"], cwd=root, text=True)
    assert tracked.startswith("100755 "), "scripts/install.sh must be executable"


def test_desktop_main_rs_runs_updater_headless_without_console():
    root = Path(__file__).resolve().parent.parent
    main_rs = (root / "apps" / "desktop" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
    assert "-NoExit" not in main_rs
    assert "0x0000_0010" not in main_rs  # CREATE_NEW_CONSOLE must never be used
    assert "0x0800_0000" in main_rs      # CREATE_NO_WINDOW
    assert "engine-install-progress" in main_rs
    assert "parse_install_step" in main_rs
