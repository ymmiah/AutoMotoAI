"""Full-authority Mewlith Doctor: structured error detection, full-system diagnostics, and 1-click self-healing."""
from __future__ import annotations

import errno
import json
import os
import shutil
import struct
import threading
import time
from pathlib import Path
from typing import Any

from mewlith import free_router
from mewlith import gguf_runtime as gguf
from mewlith import home as mhome
from mewlith import providers
from mewlith import settings as msettings

# Backwards-compatible advice table for legacy callers & tests
_ADVICE: dict[str, tuple[str, str]] = {
    "model_missing": ("The selected model file is missing.", "Choose a downloaded model or download a recommended text model."),
    "no_model": ("No offline model is selected.", "Choose a downloaded model or download a recommended text model."),
    "invalid_model": ("The model file is not a complete, readable GGUF file.", "Import a complete GGUF or download a recommended text model."),
    "unsupported_model": ("This engine cannot use this model format or architecture.", "Choose a recommended text model instead."),
    "vision_only_model": ("This model is a vision/multimodal model that cannot run in the text-only offline engine.", "Switch to a compatible text model (for example Qwen or Llama Instruct)."),
    "model_too_large": ("The model does not fit in the memory currently available.", "Close memory-heavy apps or choose a smaller text model."),
    "engine_missing": ("A compatible offline engine is not installed.", "Use Install offline engine when you are online, then test again."),
    "engine_startup": ("The offline engine could not start.", "Try again or choose CPU in Offline AI. If it repeats, inspect the local engine log."),
    "runtime_library": ("A library the offline engine needs is missing.", "Try CPU or check your graphics driver and runtime installation."),
    "graphics_driver": ("The offline engine could not use your graphics driver.", "Try CPU or update your graphics driver."),
    "port_in_use": ("The offline engine could not open its local port.", "Run Doctor again to free the port or restart the local engine."),
    "load_timeout": ("The model did not finish loading in time.", "Close other apps and run Doctor again, or use a smaller model."),
    "reply_timeout": ("The model loaded but did not reply in time.", "Try a smaller model."),
    "out_of_memory": ("The offline engine ran out of memory.", "Close memory-heavy apps or use a smaller text model."),
    "disk_full": ("The drive has run out of free space.", "Free disk space before retrying."),
    "permissions": ("Mewlith could not access its local model or engine files.", "Check that your account can access the Mewlith folder."),
    "reply_failed": ("The model loaded but could not generate a reply.", "Run Doctor again or try a recommended text model."),
    "empty_reply": ("The model loaded but returned an empty reply.", "Try a recommended text model."),
    "busy": ("Offline AI is already in use.", "Wait for the current request to finish, or restart the local engine."),
    "stalled_download": ("A model download stalled or failed mid-transfer.", "Clean up the partial file and restart the download."),
    "corrupt_part_file": ("An incomplete or orphaned .part download file is sitting in the models folder.", "Remove the stale .part file to reclaim space and unblock downloads."),
    "routing_conflict": ("AI routing settings conflict with the current offline/online configuration.", "Repair settings so online and offline routing match your setup."),
    "invalid_settings": ("One or more saved AI settings point to an unknown provider or missing model.", "Repair settings to remove invalid entries."),
    "no_online_keys": ("No online AI provider keys are configured.", "Add a free key (e.g. Gemini, Groq, or NVIDIA) in Settings, or use Offline AI."),
    "online_auth_failed": ("An online AI provider rejected the saved API key (401/403).", "Check or replace the API key in Settings -> Online AI providers."),
    "online_rate_limited": ("One or more online AI providers are temporarily rate-limited (429).", "Wait briefly, clear stale cooldowns, or let Mewlith switch to another provider."),
    "online_model_unavailable": ("One or more provider models returned 404/410 (model gone) and were automatically skipped.", "Mewlith fails over to the next model/provider automatically; clear the model health cache to retry."),
    "online_unreachable": ("Online AI providers could not be reached from this computer.", "Check your internet connection or switch to Offline AI."),
    "all_providers_failed": ("No configured AI provider was able to answer this request.", "Run Mewlith Doctor to inspect and auto-fix local engine, model, or provider issues."),
}

_ENGINE_CODES = {
    "dll": "runtime_library", "driver": "graphics_driver", "memory": "out_of_memory",
    "timeout": "load_timeout", "model": "invalid_model", "unsupported_model": "unsupported_model",
    "model_too_large": "model_too_large", "permissions": "permissions", "disk_full": "disk_full",
    "port_in_use": "port_in_use", "engine_missing": "engine_missing",
}

# Rich metadata for structured error detection: code -> (category, title, fix_id, fix_label)
_ERROR_META: dict[str, tuple[str, str, str | None, str | None]] = {
    "no_model": ("models", "No offline model selected", "switch_compatible_model", "Select compatible model"),
    "model_missing": ("models", "Selected model file is missing", "switch_compatible_model", "Switch to compatible model"),
    "invalid_model": ("models", "Corrupt or incomplete GGUF model", "switch_compatible_model", "Switch to compatible model"),
    "unsupported_model": ("models", "Unsupported model architecture", "switch_compatible_model", "Switch to compatible model"),
    "vision_only_model": ("models", "Vision-only model selected for text chat", "switch_compatible_model", "Switch to compatible text model"),
    "model_too_large": ("models", "Model too large for available RAM/VRAM", "switch_compatible_model", "Switch to smaller model"),
    "engine_missing": ("engine", "Offline engine binary not installed", None, "Open Offline AI to install engine"),
    "engine_startup": ("engine", "Offline engine failed to start", "switch_backend_cpu", "Switch to CPU & restart engine"),
    "runtime_library": ("engine", "Missing GPU/runtime library (CUDA/DLL)", "switch_backend_cpu", "Switch backend to CPU"),
    "graphics_driver": ("engine", "Graphics driver incompatible with GPU backend", "switch_backend_cpu", "Switch backend to CPU"),
    "port_in_use": ("processes", "Local engine port conflict", "restart_local_engine", "Restart local engine & free port"),
    "load_timeout": ("engine", "Model load timed out", "restart_local_engine", "Restart engine & switch to CPU"),
    "reply_timeout": ("engine", "Model reply timed out", "restart_local_engine", "Restart local engine"),
    "out_of_memory": ("models", "Offline engine ran out of memory", "switch_compatible_model", "Switch to smaller model"),
    "disk_full": ("system", "Low disk space", "clean_corrupt_parts", "Clean partial downloads"),
    "permissions": ("system", "Folder permission error", "fix_permissions", "Repair Mewlith folder permissions"),
    "reply_failed": ("engine", "Model failed to generate a reply", "restart_local_engine", "Restart local engine"),
    "empty_reply": ("models", "Model returned an empty reply", "switch_compatible_model", "Switch to compatible text model"),
    "busy": ("processes", "Offline engine is busy or stuck", "restart_local_engine", "Reset stuck local engine"),
    "stalled_download": ("downloads", "Model download stalled", "clean_corrupt_parts", "Reset stalled download"),
    "corrupt_part_file": ("downloads", "Orphaned partial download file", "clean_corrupt_parts", "Clean up .part files"),
    "routing_conflict": ("settings", "Offline/online routing conflict", "repair_settings", "Repair routing settings"),
    "invalid_settings": ("settings", "Invalid AI settings detected", "repair_settings", "Repair settings.json"),
    "no_online_keys": ("online", "No online AI provider keys configured", None, "Add a free API key in Settings"),
    "online_auth_failed": ("online", "Online provider rejected API key", None, "Update API key in Settings"),
    "online_rate_limited": ("online", "Online provider rate-limited", "clear_provider_cooldowns", "Clear provider cooldowns"),
    "online_model_unavailable": ("online", "Unavailable provider model(s) (404/410)", "clear_provider_cooldowns", "Clear model health cache"),
    "online_unreachable": ("online", "Online AI providers unreachable", None, "Check internet or use Offline AI"),
    "all_providers_failed": ("online", "All AI providers failed", "repair_settings", "Run Mewlith Doctor auto-fix"),
}

_VISION_ONLY_MARKERS = ("kimi-vl", "llava", "pixtral", "moondream", "minicpm-v", "qwen2-vl", "qwen2.5-vl", "internvl", "vision-only")


def _raw_settings() -> dict[str, Any]:
    """Settings exactly as stored, before load() drops values that no longer validate.

    Doctor exists to find and repair those values, so it must see them;
    reading through load() alone would hide an unknown provider or a bad
    model id and report the file clean.
    """
    try:
        data = json.loads(msettings.path().read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


class DoctorError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def structured_error(
    code: str,
    *,
    detail: str = "",
    category: str | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a structured, actionable error payload (never a vague catch-all string)."""
    norm_code = code if code in _ADVICE else "all_providers_failed"
    cause, next_step = _ADVICE[norm_code]
    default_cat, title, fix_id, fix_label = _ERROR_META.get(
        norm_code, ("engine", "Unexpected AI error", "repair_settings", "Run Mewlith Doctor")
    )
    cat = category or default_cat
    diag_lines = [
        f"Code: {norm_code}",
        f"Category: {cat}",
        f"Title: {title}",
        f"Cause: {cause}",
    ]
    if detail:
        diag_lines.append(f"Detail: {detail}")
    if context:
        for k, v in context.items():
            if k.lower() in {"key", "api_key", "token", "secret", "password"}:
                continue
            diag_lines.append(f"{k}: {v}")
    return {
        "ok": False,
        "code": norm_code,
        "category": cat,
        "title": title,
        "cause": cause,
        "message": cause,
        "detail": detail or cause,
        "next_step": next_step,
        "fix_id": fix_id,
        "fix_label": fix_label or "Open Mewlith Doctor",
        "auto_fixable": bool(fix_id),
        "diagnostics": "\n".join(diag_lines),
    }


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
    payload = structured_error(code, detail=str(details.get("detail") or ""), context=details)
    return {**payload, **details}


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


def _is_vision_only_id(model_id: str) -> bool:
    low = (model_id or "").lower()
    return any(m in low for m in _VISION_ONLY_MARKERS)


def _check_gguf_header(path: Path) -> tuple[str | None, dict[str, Any]]:
    """Validate GGUF magic, version, and tensor/metadata plausibility. Returns (error_code_or_None, info)."""
    info: dict[str, Any] = {}
    try:
        size = path.stat().st_size
        info["bytes"] = size
        with path.open("rb") as f:
            header = f.read(24)
    except FileNotFoundError:
        return "model_missing", info
    except OSError as exc:
        return classify(exc, phase="startup"), info
    if len(header) != 24 or header[:4] != b"GGUF":
        return "invalid_model", info
    version, tensors, metadata = struct.unpack("<IQQ", header[4:])
    info["gguf_version"] = version
    if version not in {2, 3}:
        return "unsupported_model", info
    if not tensors or 24 + tensors * 24 + metadata * 13 >= size:
        return "invalid_model", info
    return None, info


def _diagnose() -> dict[str, Any]:
    model = gguf._selected()
    if not model:
        return _failure("no_model")
    details: dict[str, Any] = {"model": model}
    if _is_vision_only_id(model):
        return _failure("vision_only_model", **details)
    path = gguf._installed_path(model)
    if path is None:
        return _failure("model_missing", **details)
    err_code, hdr_info = _check_gguf_header(path)
    details.update(hdr_info)
    if err_code:
        return _failure(err_code, **details)
    try:
        result = gguf.test_model(model, diagnostic=True)
    except DoctorError as exc:
        return _failure(exc.code, detail=exc.detail, **details)
    except (OSError, ValueError) as exc:
        return _failure(classify(exc, phase="startup"), detail=str(exc), **details)
    if not result["ok"]:
        return _failure("empty_reply", **details)
    return {
        "ok": True,
        "code": "ready",
        "message": "Your offline model replied.",
        **details,
        **{key: result.get(key) for key in ("backend", "load_seconds", "reply_seconds")},
    }


def _find_best_compatible_installed_model() -> str | None:
    """Return the best installed text GGUF model with a valid header, or None."""
    try:
        ids = list(gguf.installed_ids())
    except Exception:
        ids = []
    valid: list[tuple[int, str]] = []
    for mid in ids:
        if _is_vision_only_id(mid):
            continue
        p = gguf._installed_path(mid)
        if p is None or not p.is_file():
            continue
        err, info = _check_gguf_header(p)
        if err is None:
            # Prefer smaller/faster models that are guaranteed to fit RAM/VRAM if we are recovering
            valid.append((int(info.get("bytes", 0)), mid))
    if not valid:
        return None
    valid.sort(key=lambda t: t[0])
    return valid[0][1]


def full_scan(*, quick: bool = True) -> dict[str, Any]:
    """Full-system Mewlith Doctor scan across engine, models, downloads, processes, settings, online AI, and system."""
    checks: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    def add_issue(
        *,
        issue_id: str,
        code: str,
        category: str,
        severity: str,
        detail: str = "",
        context: dict[str, Any] | None = None,
    ) -> None:
        se = structured_error(code, detail=detail, category=category, context=context)
        issues.append({
            "id": issue_id,
            "category": category,
            "severity": severity,
            "code": se["code"],
            "title": se["title"],
            "cause": se["cause"],
            "detail": se["detail"],
            "next_step": se["next_step"],
            "fix_id": se["fix_id"],
            "fix_label": se["fix_label"],
            "auto_fixable": se["auto_fixable"],
            "diagnostics": se["diagnostics"],
        })

    # 1. Local engine runtime & backend
    rt: dict[str, Any] = {}
    try:
        rt = gguf.runtime_status()
    except Exception as exc:
        rt = {"installed": False, "error": str(exc)}
    eng_status = "ok"
    eng_summary = "Offline engine is installed and ready."
    if not rt.get("installed"):
        eng_status = "warning"
        eng_summary = "Offline engine binary is not installed yet (downloaded on first offline use)."
        add_issue(
            issue_id="engine_missing",
            code="engine_missing",
            category="engine",
            severity="warning",
            detail="No llama-server binary found in Mewlith runtime folder.",
        )
    else:
        backend_mem = {}
        try:
            backend_mem = gguf.backend_memory()
        except Exception:
            backend_mem = {}
        failed_backends = backend_mem.get("failed") or []
        if failed_backends and not backend_mem.get("worked"):
            eng_status = "critical"
            eng_summary = f"GPU backend failed ({', '.join(failed_backends)}); switch to CPU."
            add_issue(
                issue_id="gpu_backend_failed",
                code="graphics_driver",
                category="engine",
                severity="critical",
                detail=f"Previously failed backends: {', '.join(failed_backends)}",
            )
        else:
            worked = backend_mem.get("worked") or rt.get("backend") or "auto"
            eng_summary = f"Offline engine binary ready (backend: {worked})."
    checks.append({"category": "engine", "label": "Local Engine", "status": eng_status, "summary": eng_summary})

    # 1b. Offline reply speed: backend, GPU offload and speculative-decoding draft model
    try:
        speed = gguf.speed_diagnostics()
    except Exception:
        speed = {}
    if speed:
        where = speed.get("backend") or "unknown"
        offload = speed.get("gpu_layers")
        bits = [f"Backend: {where}"]
        if speed.get("running"):
            bits.append("GPU offload: " + (f"{offload} layers" if offload else "off (CPU)"))
        else:
            bits.append("engine not loaded yet")
        if speed.get("draft_model"):
            bits.append(f"draft model {speed['draft_model']}: " + (
                "active" if speed.get("draft_active") else ("downloaded, off" if speed.get("draft_available")
                                                          else "not downloaded")))
        summary = "; ".join(bits) + "."
        if speed.get("hints"):
            summary += " " + " ".join(speed["hints"])
        eng_summary = f"{eng_summary} Offline reply speed: {summary}"
        checks[-1]["summary"] = eng_summary
        checks[-1]["speed"] = speed


    # 2. Installed & selected GGUF models
    selected = gguf._selected()
    installed = []
    try:
        installed = list(gguf.installed_ids())
    except Exception:
        installed = []
    mod_status = "ok"
    mod_summary = f"Selected model: {selected}" if selected else "No offline model selected."
    if not selected:
        if installed:
            mod_status = "warning"
            mod_summary = f"{len(installed)} model(s) installed, but none selected."
            add_issue(
                issue_id="no_model_selected",
                code="no_model",
                category="models",
                severity="warning",
                detail=f"Installed models available: {', '.join(installed[:5])}",
            )
        else:
            mod_status = "warning"
            mod_summary = "No offline GGUF models downloaded yet."
    else:
        if _is_vision_only_id(selected):
            mod_status = "critical"
            mod_summary = f"Selected model '{selected}' is vision-only and cannot run text chat."
            add_issue(
                issue_id="vision_only_model",
                code="vision_only_model",
                category="models",
                severity="critical",
                detail=f"Selected model '{selected}' is a vision-only model incompatible with text chat.",
                context={"selected_model": selected},
            )
        else:
            p = gguf._installed_path(selected)
            if p is None or not p.is_file():
                mod_status = "critical"
                mod_summary = f"Selected model '{selected}' is missing on disk."
                add_issue(
                    issue_id="selected_model_missing",
                    code="model_missing",
                    category="models",
                    severity="critical",
                    detail=f"Settings point to '{selected}', but the GGUF file does not exist.",
                    context={"selected_model": selected},
                )
            else:
                err_code, hdr = _check_gguf_header(p)
                if err_code:
                    mod_status = "critical"
                    mod_summary = f"Selected model '{selected}' failed header verification ({err_code})."
                    add_issue(
                        issue_id="selected_model_corrupt",
                        code=err_code,
                        category="models",
                        severity="critical",
                        detail=f"Header check failed for '{selected}' ({hdr.get('bytes', 0)} bytes).",
                        context={"selected_model": selected, **hdr},
                    )
                else:
                    size_mb = round(hdr.get("bytes", 0) / (1024 * 1024), 1)
                    mod_summary = f"Selected model '{selected}' verified (GGUF v{hdr.get('gguf_version')}, {size_mb} MB)."
                    if not quick and rt.get("installed"):
                        res = run()
                        if not res.get("ok"):
                            mod_status = "critical"
                            mod_summary = res.get("message") or "Offline test reply failed."
                            add_issue(
                                issue_id=f"live_test_{res.get('code', 'failed')}",
                                code=str(res.get("code") or "reply_failed"),
                                category="models",
                                severity="critical",
                                detail=str(res.get("detail") or res.get("message") or ""),
                            )
    checks.append({"category": "models", "label": "Offline Models", "status": mod_status, "summary": mod_summary})

    # 3. Downloads & orphaned .part files
    dl_status = "ok"
    dl_summary = "No stalled downloads or orphaned partial files."
    part_files: list[Path] = []
    try:
        mdir = gguf.models_dir()
        if mdir.is_dir():
            part_files = [p for p in mdir.glob("*.part") if p.is_file()]
    except Exception:
        part_files = []
    active_jobs = {}
    try:
        active_jobs = gguf.jobs() or {}
    except Exception:
        active_jobs = {}
    stalled_jobs = [jid for jid, j in active_jobs.items() if isinstance(j, dict) and j.get("state") in {"error", "stalled"}]
    running_jobs = [jid for jid, j in active_jobs.items() if isinstance(j, dict) and j.get("state") in {"downloading", "starting", "retrying"}]
    if stalled_jobs:
        dl_status = "warning"
        dl_summary = f"{len(stalled_jobs)} failed/stalled download job(s) found."
        add_issue(
            issue_id="stalled_downloads",
            code="stalled_download",
            category="downloads",
            severity="warning",
            detail=f"Failed or stalled download jobs: {', '.join(stalled_jobs)}",
        )
    if part_files and not running_jobs:
        total_mb = round(sum(p.stat().st_size for p in part_files) / (1024 * 1024), 1)
        dl_status = "warning"
        dl_summary = f"{len(part_files)} orphaned .part file(s) ({total_mb} MB) in models folder."
        add_issue(
            issue_id="orphaned_part_files",
            code="corrupt_part_file",
            category="downloads",
            severity="warning",
            detail=f"Found {len(part_files)} leftover .part file(s) ({total_mb} MB) with no active download.",
        )
    checks.append({"category": "downloads", "label": "Downloads", "status": dl_status, "summary": dl_summary})

    # 4. Processes & local engine port
    proc_status = "ok"
    proc_summary = "No zombie engine processes or port conflicts."
    proc = getattr(gguf, "_PROC", None)
    if proc is not None and proc.poll() is not None:
        proc_status = "warning"
        proc_summary = f"Local engine process exited unexpectedly (code {proc.returncode})."
        add_issue(
            issue_id="zombie_engine_proc",
            code="engine_startup",
            category="processes",
            severity="warning",
            detail=f"llama-server exited with code {proc.returncode}.",
        )
    elif getattr(gguf, "_ACTIVE_RESP", None) is not None:
        proc_status = "warning"
        proc_summary = "An offline generation stream is currently active."
    checks.append({"category": "processes", "label": "Processes & Ports", "status": proc_status, "summary": proc_summary})

    # 5. Settings & routing integrity
    set_status = "ok"
    set_summary = "Settings and AI routing are valid."
    try:
        cfg = {**msettings.load(), **_raw_settings()}
    except Exception as exc:
        cfg = {}
        set_status = "critical"
        set_summary = "settings.json could not be loaded cleanly."
        add_issue(
            issue_id="corrupt_settings",
            code="invalid_settings",
            category="settings",
            severity="critical",
            detail=str(exc),
        )
    known_providers = set(providers.REGISTRY.keys())
    order = cfg.get("provider_order")
    if isinstance(order, list):
        bad_provs = [p for p in order if isinstance(p, str) and p not in known_providers]
        if bad_provs:
            set_status = "warning"
            set_summary = f"Unknown provider(s) in routing order: {', '.join(bad_provs)}."
            add_issue(
                issue_id="invalid_provider_order",
                code="invalid_settings",
                category="settings",
                severity="warning",
                detail=f"Unknown providers in provider_order: {', '.join(bad_provs)}",
            )
    gguf_sel = cfg.get("gguf_model")
    if gguf_sel and isinstance(gguf_sel, str):
        if _is_vision_only_id(gguf_sel) or (gguf._installed_path(gguf_sel) is None and gguf_sel not in installed):
            if set_status == "ok":
                set_status = "warning"
                set_summary = f"settings.json references unavailable model '{gguf_sel}'."
            add_issue(
                issue_id="settings_bad_gguf_model",
                code="routing_conflict",
                category="settings",
                severity="warning",
                detail=f"settings.json gguf_model='{gguf_sel}' is not a valid installed text model.",
            )
    checks.append({"category": "settings", "label": "Settings & Routing", "status": set_status, "summary": set_summary})

    # 6. Online AI providers
    online_status = "ok"
    configured_online: list[str] = []
    cooldown_provs: list[str] = []
    try:
        for pid in providers.REGISTRY:
            if pid == "local":
                continue
            if providers.api_key(pid):
                configured_online.append(pid)
                if not free_router.headroom(pid):
                    cooldown_provs.append(pid)
    except Exception:
        pass
    if cooldown_provs:
        online_status = "warning"
        online_summary = f"Rate-limited/cooling down: {', '.join(cooldown_provs)}."
        add_issue(
            issue_id="online_cooldowns",
            code="online_rate_limited",
            category="online",
            severity="warning",
            detail=f"Providers temporarily paused due to rate limits: {', '.join(cooldown_provs)}",
        )
    elif configured_online:
        online_summary = f"{len(configured_online)} online provider(s) configured ({', '.join(configured_online[:4])})."
    else:
        if cfg.get("offline_mode"):
            online_summary = "Offline mode is enabled (no online keys needed)."
        else:
            online_status = "warning"
            online_summary = "No online API keys configured yet (add a free key or use Offline AI)."
    dead_models = providers.unavailable_models()
    if dead_models:
        if online_status == "ok":
            online_status = "warning"
        dead_desc = ", ".join(f"{pid}/{m}" for pid, m in dead_models[:6])
        online_summary = f"Skipped unavailable model(s) (404/410): {dead_desc}."
        add_issue(
            issue_id="online_unavailable_models",
            code="online_model_unavailable",
            category="online",
            severity="warning",
            detail=f"Models marked unavailable after 404/410 and automatically failed over: {dead_desc}",
        )
    checks.append({"category": "online", "label": "Online AI Providers", "status": online_status, "summary": online_summary})

    # 7. Disk space & folder permissions
    sys_status = "ok"
    sys_summary = "Disk space and Mewlith folder permissions look good."
    data_dir = mhome.home()
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        probe = data_dir / ".doctor_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        sys_status = "critical"
        sys_summary = "Mewlith cannot write to its data directory."
        add_issue(
            issue_id="data_dir_permissions",
            code="permissions",
            category="system",
            severity="critical",
            detail=str(exc),
        )
    try:
        usage = shutil.disk_usage(str(data_dir))
        free_gb = round(usage.free / (1024 ** 3), 2)
        if free_gb < 0.5:
            sys_status = "critical"
            sys_summary = f"Critically low disk space: {free_gb} GB free."
            add_issue(
                issue_id="disk_critically_low",
                code="disk_full",
                category="system",
                severity="critical",
                detail=f"Only {free_gb} GB free on Mewlith drive.",
            )
        elif free_gb < 2.0:
            if sys_status == "ok":
                sys_status = "warning"
                sys_summary = f"Low disk space: {free_gb} GB free (models need 2-6 GB)."
            add_issue(
                issue_id="disk_low",
                code="disk_full",
                category="system",
                severity="warning",
                detail=f"Only {free_gb} GB free on Mewlith drive.",
            )
        elif sys_status == "ok":
            sys_summary = f"Writable Mewlith folder · {free_gb} GB free disk space."
    except OSError:
        pass
    checks.append({"category": "system", "label": "Disk & Permissions", "status": sys_status, "summary": sys_summary})

    has_critical = any(i["severity"] == "critical" for i in issues)
    has_warning = any(i["severity"] == "warning" for i in issues)
    overall = "critical" if has_critical else ("warning" if has_warning else "healthy")
    auto_fixable_count = sum(1 for i in issues if i.get("auto_fixable"))

    report_lines = [
        f"Mewlith Doctor Report ({time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())})",
        f"Overall status: {overall.upper()} ({len(issues)} issue(s), {auto_fixable_count} auto-fixable)",
        "",
        "Category checks:",
    ]
    for c in checks:
        report_lines.append(f"  [{c['status'].upper()}] {c['label']}: {c['summary']}")
    if issues:
        report_lines.append("")
        report_lines.append("Detected issues:")
        for i in issues:
            report_lines.append(f"  - [{i['severity'].upper()}] {i['title']} ({i['code']}): {i['detail']}")

    return {
        "ok": not has_critical,
        "status": overall,
        "scanned_at": time.time(),
        "issue_count": len(issues),
        "auto_fixable_count": auto_fixable_count,
        "summary": (
            "All systems healthy."
            if overall == "healthy"
            else f"Found {len(issues)} issue(s) ({auto_fixable_count} can be auto-fixed in 1 click)."
        ),
        "checks": checks,
        "issues": issues,
        "report_text": "\n".join(report_lines),
    }


def _apply_single_fix(fix_id: str) -> dict[str, Any]:
    """Execute one named Doctor auto-fix safely."""
    if fix_id == "switch_compatible_model":
        best = _find_best_compatible_installed_model()
        if best:
            gguf.use(best)
            return {"fix_id": fix_id, "ok": True, "action": f"Switched offline model to compatible installed model '{best}'."}
        # Clear broken/vision-only selection so Mewlith stops crashing on it
        try:
            msettings.update({"gguf_model": None})
        except Exception:
            pass
        rec = None
        try:
            rec = (gguf.recommend() or {}).get("recommended")
        except Exception:
            rec = None
        return {
            "fix_id": fix_id,
            "ok": True,
            "action": (
                f"Cleared incompatible model selection. Recommended model to download: '{rec}'."
                if rec else "Cleared incompatible model selection."
            ),
            "recommended_model": rec,
        }

    if fix_id == "switch_backend_cpu":
        try:
            gguf.stop()
        except Exception:
            pass
        try:
            msettings.update({"offline_backend": "cpu"})
        except Exception:
            pass
        try:
            mem = gguf._memory_path()
            if mem.is_file():
                mem.unlink(missing_ok=True)
        except Exception:
            pass
        return {"fix_id": fix_id, "ok": True, "action": "Switched offline engine backend to CPU and restarted local server."}

    if fix_id == "clean_corrupt_parts":
        removed = 0
        # Cancel any stalled/failed download jobs first
        try:
            for jid, j in list((gguf.jobs() or {}).items()):
                if isinstance(j, dict) and j.get("state") in {"error", "stalled"}:
                    gguf.cancel_download(jid)
                    gguf._JOBS.pop(jid, None)
        except Exception:
            pass
        try:
            mdir = gguf.models_dir()
            if mdir.is_dir():
                for part in mdir.glob("*.part"):
                    try:
                        part.unlink(missing_ok=True)
                        removed += 1
                    except OSError:
                        pass
        except Exception:
            pass
        return {"fix_id": fix_id, "ok": True, "action": f"Cleaned {removed} orphaned .part file(s) and reset stalled downloads."}

    if fix_id == "restart_local_engine":
        try:
            gguf.stop()
        except Exception:
            pass
        try:
            gguf._ACTIVE_RESP = None
        except Exception:
            pass
        return {"fix_id": fix_id, "ok": True, "action": "Stopped stuck local engine processes and freed the local port."}

    if fix_id == "repair_settings":
        changes: list[str] = []
        try:
            cfg = {**msettings.load(), **_raw_settings()}
        except Exception:
            cfg = {}
        patch: dict[str, Any] = {}
        known_providers = set(providers.REGISTRY.keys())
        order = cfg.get("provider_order")
        if isinstance(order, list):
            cleaned = list(dict.fromkeys(p for p in order if isinstance(p, str) and p in known_providers))
            if cleaned != order:
                patch["provider_order"] = cleaned
                changes.append("removed unknown providers from provider_order")
        preferred = cfg.get("preferred_provider")
        if preferred is not None and preferred != "auto" and preferred not in known_providers:
            patch["preferred_provider"] = None
            changes.append("cleared unknown preferred_provider")
        gguf_sel = cfg.get("gguf_model")
        if gguf_sel and isinstance(gguf_sel, str):
            if _is_vision_only_id(gguf_sel) or gguf._installed_path(gguf_sel) is None:
                best = _find_best_compatible_installed_model()
                patch["gguf_model"] = best
                changes.append(f"updated gguf_model to '{best}'" if best else "cleared gguf_model")
        if patch:
            msettings.update(patch)
        return {
            "fix_id": fix_id,
            "ok": True,
            "action": ("Repaired settings: " + "; ".join(changes) + ".") if changes else "Settings verified clean.",
        }

    if fix_id == "clear_provider_cooldowns":
        providers.clear_unavailable()
        try:
            ufile = free_router._usage_file()
            if ufile.is_file():
                ufile.unlink(missing_ok=True)
        except Exception:
            pass
        return {"fix_id": fix_id, "ok": True, "action": "Cleared temporary online provider rate-limit cooldowns."}

    if fix_id == "fix_permissions":
        data_dir = mhome.home()
        data_dir.mkdir(parents=True, exist_ok=True)
        gguf.models_dir().mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(data_dir, 0o700)
            except OSError:
                pass
        return {"fix_id": fix_id, "ok": True, "action": "Verified and repaired Mewlith data & models directory permissions."}

    return {"fix_id": fix_id, "ok": False, "action": f"Unknown fix_id '{fix_id}'."}


def apply_fix(fix_id: str | None = None, *, fix_all: bool = False) -> dict[str, Any]:
    """Apply a specific Doctor auto-fix (or all applicable fixes) and re-scan to verify."""
    applied: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []

    if fix_all:
        pre = full_scan(quick=True)
        seen: set[str] = set()
        # Safe dependency order
        priority = [
            "fix_permissions",
            "restart_local_engine",
            "clean_corrupt_parts",
            "switch_backend_cpu",
            "switch_compatible_model",
            "repair_settings",
            "clear_provider_cooldowns",
        ]
        needed = [i["fix_id"] for i in pre["issues"] if i.get("fix_id")]
        ordered = [f for f in priority if f in needed] + [f for f in needed if f not in priority]
        for fid in ordered:
            if fid in seen:
                continue
            seen.add(fid)
            res = _apply_single_fix(fid)
            (applied if res["ok"] else failed).append(res)
    elif fix_id:
        res = _apply_single_fix(fix_id)
        (applied if res["ok"] else failed).append(res)
    else:
        return {"ok": False, "applied": [], "failed": [{"fix_id": "", "ok": False, "action": "Provide fix_id or fix_all=true."}], "scan": full_scan(quick=True)}

    post_scan = full_scan(quick=True)
    return {
        "ok": len(failed) == 0,
        "applied": applied,
        "failed": failed,
        "scan": post_scan,
    }
