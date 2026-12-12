"""GUI/runtime settings saved in ``~/.mewlith/settings.json``.

Only non-secret preferences live here. **API keys are never accepted or stored** - BYOK keys
stay in the browser tab's sessionStorage.

Settings that change behaviour:
  * ``approval_mode`` - ask | auto | readonly (overrides ``MEWLITH_APPROVAL`` when set)
  * ``provider_order`` - list of provider ids; reorders auto-mode failover priority
  * ``allowed_roots`` - extra folders (absolute paths) the agent may reach with approval,
    e.g. a VS Code project or ~/Documents. Sensitive folders are refused.
  * ``offline`` - Offline mode: only AI on this computer (Ollama / local server), no web tools.
    On by default for a first install (no settings file yet); an existing install keeps whatever
    it already has stored (or off, when the file has no ``offline`` key).
  * ``auto_memory`` - learn lasting facts and preferences from your messages (default on)
  * ``local_model`` - the Ollama model to use, e.g. ``qwen2.5:3b`` (turns Ollama on)
  * ``gguf_model`` - a built-in GGUF catalog id or an imported ``custom-...`` id
  * ``ai_tasks`` - the provider and model for each job (chat, agent, video_script, vision) and the
    default clip method for Make a video; see mewlith/ai_tasks.py. ``auto`` keeps normal failover.
  * ``ollama_url`` / ``local_llm_url`` - where Ollama and an OpenAI-compatible server on this computer
    or your network (LM Studio, llama.cpp ``llama-server``, vLLM) listen. Environment variables win.
  * ``custom_llm`` - ``{url, model, label}`` for any OpenAI-compatible endpoint (its key stays in the
    Keys panel or ``CUSTOM_LLM_API_KEY``, never here)
  * ``offline_processor`` - auto | gpu | cpu: where the built-in engine runs (default auto)
  * ``offline_backend`` - auto, or one llama.cpp build: cuda, vulkan, rocm, sycl, openvino, opencl-adreno, metal, cpu
UI-only: ``theme`` (midnight | cloud | violet | system), ``accent`` (#rrggbb), ``default_mode`` (agent | chat),
``layout`` (centred | workbench), and the launch intro: ``intro_on_updates`` (play the intro after an
update, default on), ``intro_sound`` (the intro's sound, default on) and ``intro_seen_version`` (the
version the intro last played for; set by the app, never secret), and ``orb_enabled`` (the animated
assistant orb in the chat, default on).
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from mewlith import home

_LOCK = threading.Lock()
DEFAULTS: dict[str, Any] = {"theme": "midnight", "layout": "centred", "accent": "#7C3AED", "default_mode": "agent",
                            "approval_mode": None, "provider_order": [], "allowed_roots": [],
                            "offline": False, "local_model": None, "gguf_model": None, "auto_memory": True,
                            "intro_on_updates": True, "intro_sound": True, "intro_seen_version": None,
                            "orb_enabled": True, "ai_tasks": None, "custom_llm": None, "ollama_url": None, "media_engines": None, "media_label": "start", "media_langs": None,
                            "local_llm_url": None, "auto_failover": True, "auto_failover_asked": False, "paid_allowed": [],
                            "offline_processor": "auto", "offline_backend": "auto"}
# The first-launch disclaimer the user agreed to: {"version": N, "app_version": "...", "at": "..."}. Only
# record_disclaimer() sets it (POST /api/disclaimer/accept); see mewlith/disclaimer.py.
DEFAULTS.update({"disclaimer_accepted": None})
SECRETISH = re.compile(r"(key|token|secret|password)", re.I)
# Same shape the app accepts as a version: 5.6.1, 5.6.0-beta.3, 5.6.2b1, 5.6.1+2.
VERSION_RE = re.compile(r"\d+\.\d+\.\d+(?:-beta\.\d+|b\d+)?(?:\+[0-9A-Za-z.]{1,16})?")


class SettingsError(ValueError):
    pass


def _relative_luminance(hex_colour: str) -> float:
    """WCAG relative luminance of a #rrggbb colour."""
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two #rrggbb colours."""
    la, lb = _relative_luminance(a), _relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def on_accent(accent: str) -> str:
    """Text colour for an accent: black or white, whichever reads at >= 4.5:1.

    An accent the server accepts always has one side at >= 4.5:1 (see
    validate); this picks the higher-contrast side.
    """
    white = contrast_ratio(accent, "#FFFFFF")
    black = contrast_ratio(accent, "#000000")
    return "#FFFFFF" if white >= black else "#000000"


def accent_readable(accent: str) -> bool:
    """True when the accent can carry readable text against black or white."""
    return (contrast_ratio(accent, "#FFFFFF") >= 4.5
            or contrast_ratio(accent, "#000000") >= 4.5)


def path() -> Path:
    return home.home() / "settings.json"


def load() -> dict[str, Any]:
    p = path()
    data: dict[str, Any] = {}
    # First run (D3): no settings file yet means a fresh local install, and a fresh install
    # starts offline - nothing leaves the computer until the user turns online use on. An
    # existing install keeps what it has: a stored value stands, and a file without the key
    # keeps the old default (off). A corrupt file is treated the same as a file without the
    # key. Hosted accounts are not installs - a tenant has no settings file of their own and
    # no way to change the switch (PUT /api/settings is local-only) - so the fresh-install
    # default never applies to them; they keep the old default (off).
    from mewlith import tenancy

    fresh = not p.exists() and tenancy.current() is None
    if p.exists():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    defaults = {**DEFAULTS, "offline": True} if fresh else DEFAULTS
    return {**defaults, **{k: v for k, v in data.items() if k in DEFAULTS}}


def validate(patch: dict[str, Any]) -> dict[str, Any]:
    from mewlith.providers import REGISTRY

    out: dict[str, Any] = {}
    for k, v in patch.items():
        if SECRETISH.search(k):
            raise SettingsError("API keys are never stored on the server - use the Keys panel (tab only)")
        if k not in DEFAULTS:
            raise SettingsError(f"unknown setting '{k}'")
        if k == "disclaimer_accepted":
            continue  # only record_disclaimer() sets it (POST /api/disclaimer/accept); a PUT cannot fake it
        if k == "theme" and v not in ("midnight", "cloud", "violet", "system"):
            raise SettingsError("theme must be midnight, cloud, violet or system")
        if k == "layout" and v not in ("centred", "workbench"):
            raise SettingsError("layout must be centred or workbench")
        if k == "accent":
            if not (isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v)):
                raise SettingsError("accent must be a #rrggbb colour")
            if not accent_readable(v):
                raise SettingsError(
                    "accent must carry readable text: its contrast against black or white "
                    "must be at least 4.5:1")
        if k == "default_mode" and v not in ("agent", "chat"):
            raise SettingsError("default_mode must be agent or chat")
        if k == "approval_mode" and v not in (None, "ask", "auto", "readonly"):
            raise SettingsError("approval_mode must be ask, auto or readonly")
        if k == "provider_order":
            if not isinstance(v, list) or any(p not in REGISTRY for p in v) or len(set(v)) != len(v):
                raise SettingsError("provider_order must be a list of distinct provider ids")
        if k == "allowed_roots":
            v = _roots(v)
        if k == "auto_memory" and not isinstance(v, bool):
            raise SettingsError("auto_memory must be true or false")
        if k == "offline" and not isinstance(v, bool):
            raise SettingsError("offline must be true or false")
        if k in ("intro_on_updates", "intro_sound", "orb_enabled") and not isinstance(v, bool):
            raise SettingsError(f"{k} must be true or false")
        if k == "intro_seen_version" and v is not None and not (isinstance(v, str) and VERSION_RE.fullmatch(v)):
            raise SettingsError("intro_seen_version must be a version like 5.6.1")
        if k == "local_model" and v is not None:
            from mewlith import local_llm

            if not local_llm.valid_model_name(v):
                raise SettingsError("local_model must be an Ollama model name like qwen2.5:3b")
        if k in ("ai_tasks", "custom_llm", "ollama_url", "local_llm_url"):
            from mewlith import ai_tasks

            try:
                if k == "ai_tasks":
                    v = ai_tasks.validate_tasks(v) or None
                elif k == "custom_llm":
                    v = ai_tasks.validate_custom(v)
                else:
                    v = ai_tasks.clean_url(v, local_only=True, field=k)
            except ai_tasks.TaskError as exc:
                raise SettingsError(str(exc)) from None
        if k == "media_engines":
            from mewlith import media_stages

            try:
                v = media_stages.validate(v)
            except media_stages.MediaError as exc:
                raise SettingsError(str(exc)) from None
        if k == "media_langs":
            if v in (None, [], ""):
                v = None
            elif isinstance(v, list) and len(v) <= 8 and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,4})?", x) for x in v):
                v = list(dict.fromkeys(v))
            else:
                raise SettingsError("media_langs must be a list of up to 8 language codes such as bn and en-GB")
        if k == "media_label" and v not in ("off", "none", "start", "always"):
            raise SettingsError("media_label must be off, none, start or always")
        if k in ("auto_failover", "auto_failover_asked") and not isinstance(v, bool):
            raise SettingsError(f"{k} must be true or false")
        if k == "paid_allowed":
            from mewlith.providers import REGISTRY

            if not isinstance(v, list) or any(not isinstance(x, str) or x not in REGISTRY for x in v):
                raise SettingsError("paid_allowed must be a list of provider ids")
            v = sorted(set(v))
        if k == "offline_processor" and v not in ("auto", "gpu", "cpu"):
            raise SettingsError("offline_processor must be auto, gpu or cpu")
        if k == "offline_backend":
            from mewlith.offline_tune import BACKENDS

            if v not in BACKENDS:
                raise SettingsError("offline_backend must be one of " + ", ".join(BACKENDS))
        if k == "gguf_model" and v is not None:
            from mewlith import gguf_runtime

            if not isinstance(v, str) or not gguf_runtime.valid_id(v):
                raise SettingsError("gguf_model must be a catalog id or an imported custom- id")
        out[k] = v
    return out


def _roots(v: Any) -> list[str]:
    from mewlith import sandbox

    if not isinstance(v, list) or len(v) > 20 or not all(isinstance(x, str) for x in v):
        raise SettingsError("allowed_roots must be a list of up to 20 folder paths")
    out: list[str] = []
    for raw in v:
        p = Path(raw).expanduser()
        if not p.is_absolute():
            raise SettingsError(f"'{raw}' must be an absolute path")
        p = p.resolve()
        if not p.is_dir():
            raise SettingsError(f"'{raw}' is not an existing folder")
        why = sandbox.sensitive(p)
        if why or p == Path.home().resolve().parent:
            raise SettingsError(f"'{raw}' can't be allowed: {why or 'too broad'}")
        if str(p) not in out:
            out.append(str(p))
    return out


def update(patch: dict[str, Any]) -> dict[str, Any]:
    clean = validate(patch)
    with _LOCK:
        cur = load()
        cur.update(clean)
        p = path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        tmp.replace(p)
    return cur


def record_disclaimer(record: dict[str, Any]) -> dict[str, Any]:
    """Store the accepted disclaimer version (validated by mewlith.disclaimer.record)."""
    with _LOCK:
        cur = load()
        cur["disclaimer_accepted"] = dict(record)
        p = path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        tmp.replace(p)
    return cur


def get(name: str) -> Any:
    return load().get(name)
