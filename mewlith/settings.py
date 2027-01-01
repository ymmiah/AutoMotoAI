"""GUI/runtime settings saved in ``~/.mewlith/settings.json``.

Only non-secret preferences live here. **API keys are never accepted or stored** - BYOK keys
stay in the browser tab's sessionStorage.

Settings that change behaviour:
  * ``approval_mode`` - ask | auto | readonly (overrides ``MEWLITH_APPROVAL`` when set)
  * ``provider_order`` - list of provider ids; reorders auto-mode failover priority
  * ``preferred_provider`` - the provider the user picked (a registry id or ``auto``), or null for no pick yet
  * ``preferred_model`` - the model id picked in the chat box for that provider, or null for the provider default
  * ``mode`` - kept for older conversations (agent | chat). The chat screen is one box: a question is
    answered, and a task still runs assistant steps. Null falls back to ``default_mode``.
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
  * ``freellmapi`` - ``{url, model}`` for a FreeLLMApi gateway (default http://localhost:3001/v1, model
    ``auto``). The API key stays in the OS keychain, never in this file.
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
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator

from mewlith import home

_LOCK = threading.Lock()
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


class Settings(BaseModel):
    """The single source of truth for every setting, its type and its default.

    The dict API below (``load`` / ``get`` / ``update`` / ``validate``) is
    preserved for existing callers; ``DEFAULTS`` is this model's dump.
    Domain rules that already have a home (provider registry, GGUF ids,
    local URLs, media engines, allowed folders) delegate to those helpers
    rather than copying their logic here.
    """

    model_config = ConfigDict(extra="ignore")

    theme: Literal["midnight", "cloud", "violet", "system"] = "midnight"
    layout: Literal["centred", "workbench"] = "centred"
    accent: str = "#7C3AED"
    default_mode: Literal["agent", "chat"] = "agent"
    # The mode the user last chose; null means "use default_mode".
    mode: Literal["agent", "chat"] | None = None
    approval_mode: Literal["ask", "auto", "readonly"] | None = None
    provider_order: list[str] = Field(default_factory=list)
    # The provider the user picked: a registry id, "auto", or null for no pick yet.
    preferred_provider: str | None = None
    # Model id for that provider from the chat box, or null for the provider's own default.
    preferred_model: str | None = None
    allowed_roots: list[str] = Field(default_factory=list)
    offline: StrictBool = False
    local_model: str | None = None
    gguf_model: str | None = None
    auto_memory: StrictBool = True
    intro_on_updates: StrictBool = True
    intro_sound: StrictBool = True
    intro_seen_version: str | None = None
    orb_enabled: StrictBool = True
    ai_tasks: dict[str, Any] | None = None
    custom_llm: dict[str, Any] | None = None
    freellmapi: dict[str, Any] | None = None
    ollama_url: str | None = None
    media_engines: dict[str, Any] | None = None
    media_label: Literal["off", "none", "start", "always"] = "start"
    media_langs: list[str] | None = None
    local_llm_url: str | None = None
    auto_failover: StrictBool = True
    auto_failover_asked: StrictBool = False
    # Free public AI (Kilo, OVH, LLM7, AI Horde, Free.ai, Pollinations, APIsFreeLLM, flm, BlockRun, mlvoca):
    # true by default so a fresh install answers without API keys; false = turned off by the user for privacy.
    free_public_ai: StrictBool | None = True
    paid_allowed: list[str] = Field(default_factory=list)
    offline_processor: Literal["auto", "gpu", "cpu"] = "auto"
    offline_backend: str = "auto"
    # The first-launch disclaimer the user agreed to: {"version": N, "app_version": "...", "at": "..."}.
    # Only record_disclaimer() sets it (POST /api/disclaimer/accept); see mewlith/disclaimer.py.
    disclaimer_accepted: dict[str, Any] | None = None

    @field_validator("theme", mode="before")
    @classmethod
    def _theme(cls, v: Any) -> Any:
        if v not in ("midnight", "cloud", "violet", "system"):
            raise ValueError("theme must be midnight, cloud, violet or system")
        return v

    @field_validator("layout", mode="before")
    @classmethod
    def _layout(cls, v: Any) -> Any:
        if v not in ("centred", "workbench"):
            raise ValueError("layout must be centred or workbench")
        return v

    @field_validator("accent", mode="before")
    @classmethod
    def _accent(cls, v: Any) -> Any:
        if not (isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v)):
            raise ValueError("accent must be a #rrggbb colour")
        if not accent_readable(v):
            raise ValueError(
                "accent must carry readable text: its contrast against black or white "
                "must be at least 4.5:1")
        return v

    @field_validator("default_mode", mode="before")
    @classmethod
    def _default_mode(cls, v: Any) -> Any:
        if v not in ("agent", "chat"):
            raise ValueError("default_mode must be agent or chat")
        return v

    @field_validator("mode", mode="before")
    @classmethod
    def _mode(cls, v: Any) -> Any:
        if v not in (None, "agent", "chat"):
            raise ValueError("mode must be agent or chat")
        return v

    @field_validator("approval_mode", mode="before")
    @classmethod
    def _approval_mode(cls, v: Any) -> Any:
        if v not in (None, "ask", "auto", "readonly"):
            raise ValueError("approval_mode must be ask, auto or readonly")
        return v

    @field_validator("provider_order", mode="before")
    @classmethod
    def _provider_order(cls, v: Any) -> Any:
        from mewlith.providers import REGISTRY

        if not isinstance(v, list) or any(not isinstance(p, str) or p not in REGISTRY for p in v) \
                or len(set(v)) != len(v):
            raise ValueError("provider_order must be a list of distinct provider ids")
        return v

    @field_validator("preferred_provider", mode="before")
    @classmethod
    def _preferred_provider(cls, v: Any) -> Any:
        from mewlith.providers import REGISTRY

        if v is not None and v != "auto" and v not in REGISTRY:
            raise ValueError("preferred_provider must be auto or a provider id")
        return v

    @field_validator("preferred_model", mode="before")
    @classmethod
    def _preferred_model(cls, v: Any) -> Any:
        from mewlith.ai_tasks import MODEL_RE

        if v in (None, ""):
            return None
        if not isinstance(v, str) or not MODEL_RE.fullmatch(v.strip()):
            raise ValueError("preferred_model must be a model id")
        return v.strip()

    @field_validator("allowed_roots", mode="before")
    @classmethod
    def _allowed_roots(cls, v: Any) -> Any:
        return _roots(v)

    @field_validator("offline", "auto_memory", "intro_on_updates", "intro_sound", "orb_enabled",
                     "auto_failover", "auto_failover_asked", mode="before")
    @classmethod
    def _strict_bool(cls, v: Any, info: Any) -> Any:
        if not isinstance(v, bool):
            raise ValueError(f"{info.field_name} must be true or false")
        return v

    @field_validator("free_public_ai", mode="before")
    @classmethod
    def _free_public_ai(cls, v: Any) -> Any:
        if v is not None and not isinstance(v, bool):
            raise ValueError("free_public_ai must be true, false or null")
        return v

    @field_validator("intro_seen_version", mode="before")
    @classmethod
    def _intro_seen_version(cls, v: Any) -> Any:
        if v is not None and not (isinstance(v, str) and VERSION_RE.fullmatch(v)):
            raise ValueError("intro_seen_version must be a version like 5.6.1")
        return v

    @field_validator("local_model", mode="before")
    @classmethod
    def _local_model(cls, v: Any) -> Any:
        if v is not None:
            from mewlith import local_llm

            if not local_llm.valid_model_name(v):
                raise ValueError("local_model must be an Ollama model name like qwen2.5:3b")
        return v

    @field_validator("ai_tasks", mode="before")
    @classmethod
    def _ai_tasks(cls, v: Any) -> Any:
        from mewlith import ai_tasks

        try:
            return ai_tasks.validate_tasks(v) or None
        except ai_tasks.TaskError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("custom_llm", mode="before")
    @classmethod
    def _custom_llm(cls, v: Any) -> Any:
        from mewlith import ai_tasks

        try:
            return ai_tasks.validate_custom(v)
        except ai_tasks.TaskError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("freellmapi", mode="before")
    @classmethod
    def _freellmapi(cls, v: Any) -> Any:
        from mewlith import freellmapi
        from mewlith.ai_tasks import TaskError

        try:
            return freellmapi.validate_config(v)
        except TaskError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("ollama_url", "local_llm_url", mode="before")
    @classmethod
    def _local_url(cls, v: Any, info: Any) -> Any:
        from mewlith import ai_tasks

        try:
            return ai_tasks.clean_url(v, local_only=True, field=info.field_name)
        except ai_tasks.TaskError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("media_engines", mode="before")
    @classmethod
    def _media_engines(cls, v: Any) -> Any:
        from mewlith import media_stages

        try:
            return media_stages.validate(v)
        except media_stages.MediaError as exc:
            raise ValueError(str(exc)) from None

    @field_validator("media_langs", mode="before")
    @classmethod
    def _media_langs(cls, v: Any) -> Any:
        if v in (None, [], ""):
            return None
        if isinstance(v, list) and len(v) <= 8 and all(
                isinstance(x, str) and re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,4})?", x) for x in v):
            return list(dict.fromkeys(v))
        raise ValueError("media_langs must be a list of up to 8 language codes such as bn and en-GB")

    @field_validator("media_label", mode="before")
    @classmethod
    def _media_label(cls, v: Any) -> Any:
        if v not in ("off", "none", "start", "always"):
            raise ValueError("media_label must be off, none, start or always")
        return v

    @field_validator("paid_allowed", mode="before")
    @classmethod
    def _paid_allowed(cls, v: Any) -> Any:
        from mewlith.providers import REGISTRY

        if not isinstance(v, list) or any(not isinstance(x, str) or x not in REGISTRY for x in v):
            raise ValueError("paid_allowed must be a list of provider ids")
        return sorted(set(v))

    @field_validator("offline_processor", mode="before")
    @classmethod
    def _offline_processor(cls, v: Any) -> Any:
        if v not in ("auto", "gpu", "cpu"):
            raise ValueError("offline_processor must be auto, gpu or cpu")
        return v

    @field_validator("offline_backend", mode="before")
    @classmethod
    def _offline_backend(cls, v: Any) -> Any:
        from mewlith.offline_tune import BACKENDS

        if v not in BACKENDS:
            raise ValueError("offline_backend must be one of " + ", ".join(BACKENDS))
        return v

    @field_validator("gguf_model", mode="before")
    @classmethod
    def _gguf_model(cls, v: Any) -> Any:
        if v is not None:
            from mewlith import gguf_runtime

            if not isinstance(v, str) or not gguf_runtime.valid_id(v):
                raise ValueError("gguf_model must be a catalog id or an imported custom- id")
        return v


DEFAULTS: dict[str, Any] = Settings().model_dump()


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
            parsed = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parsed = {}
        if isinstance(parsed, dict):
            data = parsed
    # Unknown keys are ignored, and a stored value that no longer validates
    # (an old build's shape, a hand-edited file, a removed provider) falls
    # back to that field's default instead of breaking every reader.
    known = {k: v for k, v in data.items() if k in Settings.model_fields}
    try:
        stored = {k: getattr(Settings(**known), k) for k in known}
    except ValidationError:
        stored = {}
        for k, v in known.items():
            try:
                stored[k] = getattr(Settings(**{k: v}), k)
            except ValidationError:
                continue
    defaults = Settings().model_dump()
    return {**defaults, **stored}


def validate(patch: dict[str, Any]) -> dict[str, Any]:
    """Clean a settings patch, or raise SettingsError.

    Unknown non-secret keys are stripped silently, so a newer or older
    client sending a field this build does not know cannot break saving;
    anything secret-shaped is still refused outright, and
    ``disclaimer_accepted`` is stripped because only record_disclaimer()
    may set it. An explicit null is accepted only for nullable fields.
    """
    if not isinstance(patch, dict):
        raise SettingsError("settings must be an object")
    for k in patch:
        if SECRETISH.search(str(k)):
            raise SettingsError("API keys are never stored on the server - use the Keys panel (tab only)")
    clean = {k: v for k, v in patch.items()
              if k in Settings.model_fields and k != "disclaimer_accepted"}
    try:
        model = Settings(**clean)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        raise SettingsError(str(first.get("msg") or "invalid setting").removeprefix("Value error, ")) from None
    return {k: getattr(model, k) for k in clean}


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
