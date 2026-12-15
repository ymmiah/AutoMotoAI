import errno
import struct
import urllib.error

import pytest
from fastapi.testclient import TestClient

from mewlith import gguf_runtime as gguf
from mewlith import offline_doctor as doctor
from mewlith import server


@pytest.fixture
def model(monkeypatch, tmp_path):
    path = tmp_path / "test.gguf"
    path.write_bytes(b"GGUF" + struct.pack("<IQQ", 3, 1, 1) + bytes(128))
    monkeypatch.setattr(gguf, "_selected", lambda: "qwen2.5-0.5b")
    monkeypatch.setattr(gguf, "_installed_path", lambda _id: path)
    return path


@pytest.mark.parametrize(("data", "expected"), [
    (b"GGUF", "invalid_model"),
    (b"GGUF" + struct.pack("<IQQ", 1, 1, 1) + bytes(128), "unsupported_model"),
    (b"GGUF" + struct.pack("<IQQ", 3, 1000, 1) + bytes(128), "invalid_model"),
])
def test_doctor_checks_the_header_before_loading(model, monkeypatch, data, expected):
    model.write_bytes(data)
    monkeypatch.setattr(gguf, "test_model", lambda *a, **kw: pytest.fail("should not start"))
    assert doctor.run()["code"] == expected


def test_missing_selection_and_missing_file(model, monkeypatch):
    model.unlink()
    assert doctor.run()["code"] == "model_missing"
    monkeypatch.setattr(gguf, "_selected", lambda: None)
    assert doctor.run()["code"] == "no_model"


@pytest.mark.parametrize(("cause", "expected"), [
    ("dll", "runtime_library"), ("driver", "graphics_driver"), ("timeout", "load_timeout"),
    ("memory", "out_of_memory"), ("model_too_large", "model_too_large"),
    ("unsupported_model", "unsupported_model"), ("engine_missing", "engine_missing"),
    ("crash", "engine_startup"), ("port_in_use", "port_in_use"),
])
def test_known_startup_codes(cause, expected):
    assert doctor.classify(ValueError("engine failed"), phase="startup", engine_code=cause) == expected


@pytest.mark.parametrize(("error", "phase", "expected"), [
    (urllib.error.URLError(TimeoutError()), "generation", "reply_timeout"),
    (OSError(errno.ENOSPC, "full"), "startup", "disk_full"),
    (PermissionError(errno.EACCES, "denied"), "startup", "permissions"),
])
def test_os_error_codes(error, phase, expected):
    assert doctor.classify(error, phase=phase) == expected


def test_doctor_does_not_download_runtime(model, monkeypatch):
    monkeypatch.setattr(gguf, "runtime_status", lambda: {
        "installed": False, "supported": True, "asset": "example.zip", "sha256": "x",
    })
    monkeypatch.setattr(gguf, "_download", lambda *a, **kw: pytest.fail("must not download"))
    with pytest.raises(FileNotFoundError):
        gguf.ensure_runtime(allow_download=False)


def test_local_route_runs_the_real_diagnostic_without_returning_private_paths(model, monkeypatch):
    def check(model_id, *, diagnostic):
        assert diagnostic and model_id == "qwen2.5-0.5b"
        return {"ok": True, "backend": "CPU", "load_seconds": 0.8, "reply_seconds": 0.1, "reply": "Hi!"}
    monkeypatch.setattr(gguf, "test_model", check)
    client = TestClient(server.app)
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    response = client.post("/api/local/doctor", headers=headers, json={})
    assert response.status_code == 200, response.text
    assert response.json()["code"] == "ready"
    assert response.json()["reply_seconds"] == 0.1
    assert str(model) not in response.text


def test_doctor_does_not_treat_an_empty_reply_as_success(model, monkeypatch):
    monkeypatch.setattr(gguf, "test_model", lambda *a, **kw: {"ok": False})
    assert doctor.run()["code"] == "empty_reply"
