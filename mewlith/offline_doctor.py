"""Read-only model checks and a local test reply; no cloud, downloads or task replay."""
from __future__ import annotations

import errno
import struct
import threading
from typing import Any

from mewlith import gguf_runtime as gguf

_ADVICE: dict[str, tuple[str, str]] = {
    "model_missing": ("The selected model file is missing.", "Choose a downloaded model or download a recommended text model."),
    "no_model": ("No offline model is selected.", "Choose a downloaded model or download a recommended text model."),
    "invalid_model": ("The model file is not a complete, readable GGUF file.", "Import a complete GGUF or download a recommended text model."),
    "unsupported_model": ("This engine cannot use this model format or architecture.", "Choose a recommended text model instead."),
    "model_too_large": ("The model does not fit in the memory currently available.", "Close memory-heavy apps or choose a smaller text model."),
    "engine_missing": ("A compatible offline engine is not installed.", "Use Install offline engine when you are online, then test again."),
    "engine_startup": ("The offline engine could not start.", "Try again or choose CPU in Offline AI. If it repeats, inspect the local engine log."),
    "runtime_library": ("A library the offline engine needs is missing.", "Try CPU or check your graphics driver and runtime installation."),
    "graphics_driver": ("The offline engine could not use your graphics driver.", "Try CPU or update your graphics driver."),
    "port_in_use": ("The offline engine could not open its local port.", "Run Doctor again to try another local port."),
    "load_timeout": ("The model did not finish loading in time.", "Close other apps and run Doctor again, or use a smaller model."),
    "reply_timeout": ("The model loaded but did not reply in time.", "Try a smaller model."),
    "out_of_memory": ("The offline engine ran out of memory.", "Close memory-heavy apps or use a smaller text model."),
    "disk_full": ("The drive has run out of free space.", "Free disk space before retrying."),
    "permissions": ("Mewlith could not access its local model or engine files.", "Check that your account can access the Mewlith folder."),
    "reply_failed": ("The model loaded but could not generate a reply.", "Run Doctor again or try a recommended text model."),
    "empty_reply": ("The model loaded but returned an empty reply.", "Try a recommended text model."),
    "busy": ("Offline AI is already in use.", "Wait for the test to finish."),
}
_ENGINE_CODES = {
    "dll": "runtime_library", "driver": "graphics_driver", "memory": "out_of_memory",
    "timeout": "load_timeout", "model": "invalid_model", "unsupported_model": "unsupported_model",
    "model_too_large": "model_too_large", "permissions": "permissions", "disk_full": "disk_full",
    "port_in_use": "port_in_use", "engine_missing": "engine_missing",
}


class DoctorError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def classify(exc: BaseException, *, phase: str, engine_code: str | None = None) -> str:
    # urllib wraps socket timeouts and several OS errors in URLError.reason.
    reason = getattr(exc, "reason", exc)
    err = getattr(reason, "errno", None)
    win = getattr(reason, "winerror", None)
    if err in {errno.EACCES, errno.EPERM} or win == 5:
        return "permissions"
    if err == errno.ENOSPC or win in {39, 112}:
        return "disk_full"
    if err == errno.EADDRINUSE or win == 10048:
        return "port_in_use"
    if err == errno.ENOMEM or win in {8, 14, 1455}:
        return "out_of_memory"
    if isinstance(reason, TimeoutError) or err == errno.ETIMEDOUT:
        return "reply_timeout" if phase == "generation" else "load_timeout"
    if phase == "generation":
        return "reply_failed"
    if isinstance(reason, FileNotFoundError):
        return "engine_missing"
    return _ENGINE_CODES.get(engine_code or "", "engine_startup")


def _failure(code: str, **details: Any) -> dict[str, Any]:
    message, next_step = _ADVICE[code]
    return {"ok": False, "code": code, "message": message, "next_step": next_step, **details}


_lock = threading.Lock()


def run() -> dict[str, Any]:
    if gguf._ACTIVE_RESP is not None:
        return _failure("busy")
    if not _lock.acquire(blocking=False):
        return _failure("busy")
    try:
        return _diagnose()
    finally:
        _lock.release()


def _diagnose() -> dict[str, Any]:
    model = gguf._selected()
    if not model:
        return _failure("no_model")
    details: dict[str, Any] = {"model": model}
    try:
        path = gguf._installed_path(model)
        if path is None:
            return _failure("model_missing", **details)
        details["bytes"] = path.stat().st_size
        with path.open("rb") as f:
            header = f.read(24)
    except FileNotFoundError:
        return _failure("model_missing", **details)
    except OSError as exc:
        return _failure(classify(exc, phase="startup"), **details)
    if len(header) != 24 or header[:4] != b"GGUF":
        return _failure("invalid_model", **details)
    version, tensors, metadata = struct.unpack("<IQQ", header[4:])
    details["gguf_version"] = version
    if version not in {2, 3}:
        return _failure("unsupported_model", **details)
    # Even minimal entries cannot occupy less than their field lengths. The engine
    # still verifies tensor layout and readability by actually loading the model.
    if not tensors or 24 + tensors * 24 + metadata * 13 >= details["bytes"]:
        return _failure("invalid_model", **details)
    try:
        result = gguf.test_model(model, diagnostic=True)
    except DoctorError as exc:
        return _failure(exc.code, **details)
    except (OSError, ValueError) as exc:
        return _failure(classify(exc, phase="startup"), **details)
    if not result["ok"]:
        return _failure("empty_reply", **details)
    return {"ok": True, "code": "ready", "message": "Your offline model replied.", **details,
            **{key: result.get(key) for key in ("backend", "load_seconds", "reply_seconds")}}
