"""Built-in GGUF catalog, hardware fit, import, and the pinned llama.cpp runtime."""

import io
import json
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import gguf_runtime, server, settings


@pytest.fixture(autouse=True)
def _reset():
    gguf_runtime.reset_for_tests()
    yield
    gguf_runtime.reset_for_tests()


def test_catalog_covers_the_named_families_and_refuses_full_kimi():
    families = {model.family for model in gguf_runtime.CATALOG}
    assert {"Kimi", "Qwen", "Llama", "Mistral", "Gemma", "DeepSeek", "Phi"} <= families
    full = gguf_runtime.by_id("kimi-k2")
    assert full is not None and not full.downloadable
    assert full.download_gb >= 600
    fit = gguf_runtime.assess(full, {"ram_gb": 64})
    assert fit["can_run"] is False and "624" in fit["reason"]


def test_a_small_pc_cannot_run_a_large_model_and_a_large_pc_can():
    small = {"ram_gb": 8.0, "gpu": None}
    view = gguf_runtime.recommend(small)
    by_name = {row["id"]: row for row in view["models"]}
    assert by_name["kimi-k2-distill-32b"]["can_run"] is False
    assert "32" in by_name["kimi-k2-distill-32b"]["reason"]
    assert by_name["qwen2.5-3b"]["can_run"] is True
    assert by_name["kimi-vl-a3b"]["can_run"] is False
    assert view["best"] == "qwen3-4b"   # newer Qwen3 4B (Apache-2.0) beats Qwen 2.5 3B at the same size
    big = gguf_runtime.recommend({"ram_gb": 64.0, "gpu": None})
    fitted = {row["id"]: row for row in big["models"]}
    assert fitted["kimi-vl-a3b"]["can_run"] is True
    assert fitted["kimi-k2"]["can_download"] is False
    assert big["best"] == "kimi-k2-distill-32b"


def test_low_disk_blocks_the_download():
    model = gguf_runtime.by_id("qwen2.5-7b")
    fit = gguf_runtime.assess(model, {"ram_gb": 32}, free_gb=1.0)
    assert fit["can_run"] is True and fit["can_download"] is False
    assert "disk" in fit["reason"]


def test_import_accepts_a_gguf_and_rejects_anything_else(tmp_path: Path):
    good = tmp_path / "My Model.gguf"
    good.write_bytes(b"GGUF" + b"\x00" * 64)
    saved = gguf_runtime.import_file(good)
    assert saved["id"].startswith("custom-")
    assert gguf_runtime.by_id("kimi-k2")  # catalog still intact
    copied = gguf_runtime._installed_path(saved["id"])
    assert copied is not None and copied.read_bytes().startswith(b"GGUF")
    bad = tmp_path / "notes.gguf"
    bad.write_bytes(b"not a model, just text that is long enough!!")
    with pytest.raises(ValueError, match="GGUF"):
        gguf_runtime.import_file(bad)
    with pytest.raises(ValueError, match="gguf"):
        gguf_runtime.import_file(tmp_path / "model.bin")


def test_delete_stays_inside_the_model_folder(tmp_path: Path):
    src = tmp_path / "keep.gguf"
    src.write_bytes(b"GGUF" + b"\x01" * 40)
    saved = gguf_runtime.import_file(src)
    gguf_runtime.use(saved["id"])
    assert settings.get("gguf_model") == saved["id"]
    gguf_runtime.delete(saved["id"])
    assert gguf_runtime._installed_path(saved["id"]) is None
    assert settings.get("gguf_model") is None
    outside = tmp_path / "secret.gguf"
    outside.write_bytes(b"GGUF" + b"\x02" * 40)
    with pytest.raises(ValueError):
        gguf_runtime.delete("../" + outside.name)


def test_engine_command_binds_loopback_only(tmp_path: Path):
    command = gguf_runtime.build_command(tmp_path / "llama-server", tmp_path / "m.gguf", 27123, 4096)
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert "0.0.0.0" not in command


def test_runtime_rejects_a_bad_checksum_and_accepts_a_pinned_zip(monkeypatch, tmp_path: Path):
    payload = b"not-really-llama"
    monkeypatch.setattr(gguf_runtime, "_asset", lambda: ("engine.zip", "0" * 64))
    monkeypatch.setattr(gguf_runtime.urllib.request, "urlopen",
                        lambda *a, **k: _Body(payload))
    with pytest.raises(ValueError, match="checksum"):
        gguf_runtime.ensure_runtime()

    archive = io.BytesIO()
    binary_name = "llama-server.exe" if sys.platform == "win32" else "llama-server"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr(f"build/{binary_name}", b"#!/bin/sh\n")
    data = archive.getvalue()
    digest = __import__("hashlib").sha256(data).hexdigest()
    monkeypatch.setattr(gguf_runtime, "_asset", lambda: ("engine.zip", digest))
    monkeypatch.setattr(gguf_runtime.urllib.request, "urlopen", lambda *a, **k: _Body(data))
    info = gguf_runtime.ensure_runtime()
    assert info["installed"] is True
    assert gguf_runtime._find_binary(gguf_runtime.runtime_dir()) is not None


def test_archive_paths_cannot_escape(tmp_path: Path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../escape.txt", "nope")
    with pytest.raises(ValueError, match="unsafe"):
        gguf_runtime._safe_extract(archive, tmp_path / "out")
    assert not (tmp_path / "escape.txt").exists()


def test_pull_refuses_a_model_the_machine_cannot_run(monkeypatch):
    monkeypatch.setattr(gguf_runtime, "_hw", lambda: {"ram_gb": 4.0})
    monkeypatch.setattr(gguf_runtime, "_free_gb", lambda: 100.0)
    with pytest.raises(ValueError, match="memory"):
        gguf_runtime.pull("llama-3.1-8b")


def test_help_and_import_endpoints():
    client = TestClient(server.app)
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    guide = client.get("/api/help", headers=headers).json()
    ids = {item["id"] for item in guide["settings"]}
    assert {"approval", "offline-only", "folders", "provider-order", "theme"} <= ids
    assert {item["id"] for item in guide["studios"]} >= {"document", "research", "developer"}
    assert guide["tools"] and all(tool["description"] for tool in guide["tools"])
    panel = client.get("/api/local", headers=headers).json()
    assert "Kimi" in {row["family"] for row in panel["gguf"]["models"]}
    src = gguf_runtime.models_dir().parent.parent / "sample.gguf"
    # models_dir is under the temp home; write beside it via import body
    sample = Path(gguf_runtime.models_dir().parent / "sample.gguf")
    sample.write_bytes(b"GGUF" + b"z" * 40)
    imported = client.post("/api/local/gguf/import", headers=headers, json={"path": str(sample)}).json()
    assert imported["id"].startswith("custom-")
    assert client.post("/api/local/gguf/import", headers=headers, json={"path": str(sample) + ".missing"}).status_code == 400
    used = client.post("/api/local/gguf/use", headers=headers, json={"id": imported["id"]})
    assert used.status_code == 200
    assert client.post("/api/local/gguf/delete", headers=headers, json={"id": imported["id"]}).json()["ok"] is True


def test_settings_reject_a_bad_gguf_id():
    with pytest.raises(settings.SettingsError):
        settings.update({"gguf_model": "../etc/passwd"})
    assert settings.update({"gguf_model": "qwen2.5-3b"})["gguf_model"] == "qwen2.5-3b"


class _Body:
    def __init__(self, data: bytes):
        self._data = data
        self.headers = {"Content-Length": str(len(data))}

    def read(self, n: int) -> bytes:
        chunk, self._data = self._data[:n], self._data[n:]
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_status_json_is_serialisable():
    payload = gguf_runtime.catalog_view()
    json.dumps(payload)


def test_recommendation_follows_the_graphics_card_and_memory():
    """16 GB + RTX 5060 8 GB (the 5.6.2-beta.1 bug report PC): Qwen3 8B is best and says why."""
    hw = {"ram_gb": 15.6, "gpu": {"name": "NVIDIA GeForce RTX 5060", "vram_gb": 8.0, "kind": "nvidia"}}
    view = gguf_runtime.recommend(hw)
    rows = {row["id"]: row for row in view["models"]}
    assert view["best"] == "qwen3-8b"
    assert rows["qwen3-8b"]["license"] == "Apache-2.0" and rows["qwen3-8b"]["checked"]
    assert rows["qwen3-8b"]["fit_note"].startswith("Best for this computer.")
    assert "graphics memory" in rows["qwen3-8b"]["fit_note"]
    assert "slower" in rows["kimi-vl-a3b"]["fit_note"] and "images" in rows["kimi-vl-a3b"]["fit_note"]
    assert "RTX 5060" in view["why"]
    cpu_only = gguf_runtime.recommend({"ram_gb": 15.6, "gpu": None})
    assert "CPU" in cpu_only["why"]


@pytest.mark.parametrize(
    ("payload", "length", "error"),
    [(b"GGUF" + b"\x00" * 60, 64, None),
     (b"GGUF" + b"\x00" * 60, 128, "incomplete"),
     (b"<html>" + b"x" * 58, 64, "not a usable GGUF")],
)
def test_model_download_checks_stream_before_publishing(tmp_path, monkeypatch, payload, length, error):
    class Response(io.BytesIO):
        headers = {"Content-Length": str(length)}

    monkeypatch.setattr(gguf_runtime.urllib.request, "urlopen", lambda *args, **kwargs: Response(payload))

    def no_full_read(self):
        pytest.fail("Model verification must not load the whole file into memory.")

    monkeypatch.setattr(Path, "read_bytes", no_full_read)
    dest = tmp_path / "model.gguf"
    gguf_runtime._JOBS["test"] = {"state": "downloading"}
    kwargs = {"expected": None, "job": "test", "gguf": True}
    if error:
        with pytest.raises(ValueError, match=error):
            gguf_runtime._download("https://huggingface.co/example/example/resolve/main/model.gguf", dest, **kwargs)
        assert not dest.exists()
    else:
        gguf_runtime._download("https://huggingface.co/example/example/resolve/main/model.gguf", dest, **kwargs)
        assert dest.stat().st_size == 64
        assert gguf_runtime.jobs()["test"]["bytes"] == 64
        assert gguf_runtime.jobs()["test"]["total_bytes"] == 64
    assert not dest.with_suffix(".gguf.part").exists()


def test_selecting_model_that_just_answered_keeps_engine_warm(tmp_path, monkeypatch):
    loaded = tmp_path / "model.gguf"
    monkeypatch.setattr(gguf_runtime, "_installed_path", lambda _: loaded)
    monkeypatch.setattr(gguf_runtime, "_hw", lambda: {})
    monkeypatch.setattr(gguf_runtime, "_PROC_MODEL", str(loaded))
    changed = {}
    monkeypatch.setattr(settings, "update", changed.update)
    with monkeypatch.context() as patch:
        patch.setattr(gguf_runtime, "stop", lambda: pytest.fail("Already loaded model was stopped."))
        assert gguf_runtime.use("custom-model")["selected"]
    assert changed == {"gguf_model": "custom-model"}


def test_pinned_tar_library_aliases_become_ordinary_files(tmp_path):
    archive = tmp_path / "engine.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, target in [("libllama.so", "libllama.so.1"), ("libllama.so.1", "libllama.so.1.0.0")]:
            alias = tarfile.TarInfo("build/" + name)
            alias.type = tarfile.SYMTYPE
            alias.linkname = target
            tar.addfile(alias)
        regular = tarfile.TarInfo("build/libllama.so.1.0.0")
        regular.size = 3
        tar.addfile(regular, io.BytesIO(b"lib"))
    gguf_runtime._safe_extract(archive, tmp_path / "out")
    result = tmp_path / "out/build/libllama.so"
    assert result.is_file() and not result.is_symlink()
    assert result.read_bytes() == b"lib"


@pytest.mark.parametrize("target", ["../libllama.so.1", "libllama.so", "libmissing.so.1"])
def test_tar_requires_a_same_directory_regular_library_source(tmp_path, target):
    archive = tmp_path / "engine.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        alias = tarfile.TarInfo("build/libllama.so")
        alias.type = tarfile.SYMTYPE
        alias.linkname = target
        tar.addfile(alias)
    with pytest.raises(ValueError, match="engine archive"):
        gguf_runtime._safe_extract(archive, tmp_path / "out")
    assert not any((tmp_path / "out").iterdir())


def test_rate_limited_model_download_offers_a_retry_without_a_key(monkeypatch):
    import urllib.error

    monkeypatch.setattr(gguf_runtime, "_hw", lambda: {"ram_gb": 16})
    monkeypatch.setattr(gguf_runtime, "_free_gb", lambda: 100)
    monkeypatch.setattr(gguf_runtime.threading.Thread, "start", lambda thread: thread.run())

    def rate_limited(url, *args, **kwargs):
        assert url.endswith("?download=true")
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)

    monkeypatch.setattr(gguf_runtime, "_download", rate_limited)
    gguf_runtime.pull("qwen2.5-0.5b")
    job = gguf_runtime.jobs()["qwen2.5-0.5b"]
    assert job["state"] == "error"
    assert "retry" in job["error"] and "No API key" in job["error"]
    assert gguf_runtime._installed_path("qwen2.5-0.5b") is None


# -- download retries: a busy host (429/5xx) is retried, bounded, honestly reported --
class _FakeResponse:
    def __init__(self, data: bytes):
        self._data = data
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, _n=-1):
        data, self._data = self._data, b""
        return data


def _http_error(url, code, headers=None):
    import urllib.error

    return urllib.error.HTTPError(url, code, "busy", headers or {}, None)


def test_model_download_retries_429_honouring_retry_after(monkeypatch, tmp_path):
    import urllib.request

    url = "https://huggingface.co/example/model/resolve/main/model.gguf?download=true"
    payload = b"GGUF" + b"\0" * 64
    calls, waits, seen_jobs = [], [], []
    gguf_runtime._JOBS["m"] = {"id": "m", "state": "downloading", "percent": 0, "error": None}

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise _http_error(url, 429, {"Retry-After": "7"})
        return _FakeResponse(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(gguf_runtime, "_sleep",
                        lambda s: (waits.append(s), seen_jobs.append(dict(gguf_runtime._JOBS["m"]))))
    dest = tmp_path / "model.gguf"
    gguf_runtime._download(url, dest, expected=None, job="m", gguf=True)
    assert dest.read_bytes() == payload
    assert len(calls) == 2 and waits == [7.0]  # Retry-After honoured, not the default backoff
    assert "429" in seen_jobs[0]["message"] and "attempt 2 of 4" in seen_jobs[0]["message"]
    assert seen_jobs[0]["state"] == "downloading"  # waiting is not an error state


def test_engine_download_retries_503_with_backoff(monkeypatch, tmp_path):
    import hashlib
    import urllib.request

    name = "llama-b12360-bin-ubuntu-x64.tar.gz"
    url = f"{gguf_runtime.RUNTIME_REPO}/{name}"
    payload = b"engine-bytes"
    calls, waits = [], []

    def fake_open(request, timeout=None):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise _http_error(url, 503)
        return _FakeResponse(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(gguf_runtime, "_sleep", waits.append)
    dest = tmp_path / name
    gguf_runtime._download(url, dest, expected=hashlib.sha256(payload).hexdigest(), job="runtime")
    assert dest.read_bytes() == payload
    assert len(calls) == 3 and waits == [2.0, 4.0]  # exponential backoff when no Retry-After


def test_download_gives_up_after_capped_attempts_and_leaves_nothing(monkeypatch, tmp_path):
    import urllib.error
    import urllib.request

    url = "https://huggingface.co/example/model/resolve/main/model.gguf?download=true"
    calls, waits = [], []

    def fake_open(request, timeout=None):
        calls.append(1)
        raise _http_error(url, 429)

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(gguf_runtime, "_sleep", waits.append)
    dest = tmp_path / "model.gguf"
    with pytest.raises(urllib.error.HTTPError):
        gguf_runtime._download(url, dest, expected=None, job="m", gguf=True)
    assert len(calls) == 4 and waits == [2.0, 4.0, 8.0]  # capped attempts, growing waits
    assert not dest.exists() and not list(tmp_path.glob("*.part"))


def test_long_retry_after_is_reported_not_slept_through(monkeypatch, tmp_path):
    import urllib.request

    url = "https://huggingface.co/example/model/resolve/main/model.gguf?download=true"
    calls = []

    def fake_open(request, timeout=None):
        calls.append(1)
        raise _http_error(url, 429, {"Retry-After": "3600"})

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(gguf_runtime, "_sleep", lambda s: pytest.fail("must not sleep"))
    with pytest.raises(gguf_runtime.DownloadBusy) as err:
        gguf_runtime._download(url, tmp_path / "model.gguf", expected=None, job="m", gguf=True)
    assert len(calls) == 1
    assert "60 minutes" in str(err.value) and "no API key" in str(err.value)


def test_non_retryable_download_error_is_not_retried(monkeypatch, tmp_path):
    import urllib.error
    import urllib.request

    url = "https://huggingface.co/example/model/resolve/main/model.gguf?download=true"
    calls = []

    def fake_open(request, timeout=None):
        calls.append(1)
        raise _http_error(url, 404)

    monkeypatch.setattr(urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(gguf_runtime, "_sleep", lambda s: pytest.fail("must not sleep"))
    with pytest.raises(urllib.error.HTTPError):
        gguf_runtime._download(url, tmp_path / "model.gguf", expected=None, job="m", gguf=True)
    assert len(calls) == 1


def test_retry_after_http_date_is_parsed():
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime

    when = datetime.now(timezone.utc) + timedelta(seconds=30)
    parsed = gguf_runtime._retry_after_s({"Retry-After": format_datetime(when)})
    assert parsed is not None and 20 <= parsed <= 30
    assert gguf_runtime._retry_after_s({"Retry-After": "soon"}) is None
    assert gguf_runtime._retry_after_s({}) is None
