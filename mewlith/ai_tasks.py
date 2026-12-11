"""The AI for each job: which provider and model chat, the assistant, video scripts and pictures use.

One place decides, so every studio follows the choice made in Settings > AI models:

* ``chat``          quick answers, research summaries, document and spreadsheet helpers
* ``agent``         the assistant's tool-calling steps
* ``video_script``  Make a video: the lines and shot plan Director drafts from an idea
* ``vision``        anything with a picture attached

Each job is ``{"provider": "auto" | <provider id>, "model": "" | <model id>}``. ``auto`` keeps the
normal failover order (Settings > AI providers); a named provider is tried first and the rest
still follow, so a rate limit or an outage never stops the work. An empty model uses the
provider's own default and fallbacks; a named model is tried first.

``clip_method`` is the default for Make (pictures and clips): ``auto`` picks the best engine
this computer can run, ``i2v`` asks for AI video clips, ``kenburns`` uses gentle camera motion.

Also here: the custom OpenAI-compatible endpoint (any server that speaks ``/v1/chat/completions``:
LM Studio, llama.cpp, vLLM, LiteLLM, a self-hosted router) and live model discovery, which
lists the models a provider says it serves and doubles as a health check.

Nothing secret is stored here: keys stay in ``.env``, the OS keyring or the browser tab.
"""

from __future__ import annotations

import ipaddress
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

TASKS: dict[str, dict[str, str]] = {
    "chat": {"label": "Chat and studios", "hint": "Answers, research, documents and spreadsheets."},
    "agent": {"label": "Assistant steps", "hint": "Tool-calling steps that do the work. Needs a model with tools."},
    "video_script": {"label": "Video scripts", "hint": "Make a video: the lines and shot plan from your idea."},
    "vision": {"label": "Pictures you attach", "hint": "Reading screenshots and photos. Needs a vision model."},
}
CLIP_METHODS = ("auto", "i2v", "kenburns")
# A job nobody has set yet starts here. The video planner defaults to the built-in offline model (the
# llama-server that ships with Mewlith, see gguf_runtime.py): no third-party service, no key, no account.
TASK_DEFAULTS = {"video_script": "local"}
# Jobs whose failover tries AI on this computer first (built-in, Ollama, LM Studio / custom), then free cloud.
LOCAL_FIRST = frozenset({"video_script"})
ON_DEVICE = ("local", "ollama", "custom")  # picker order for AI you run yourself
PLANNER_MODEL = "qwen3-4b"  # recommended built-in planner (engine_registry.json, kind planner)
MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,159}")
LABEL_RE = re.compile(r"[^\x00-\x1f<>]{1,60}")


class TaskError(ValueError):
    pass


# -- settings validation --------------------------------------------------------------------------
def validate_tasks(value: Any) -> dict[str, Any]:
    """Clean an ``ai_tasks`` patch; unknown jobs, providers or odd model ids are refused."""
    from mewlith.providers import REGISTRY

    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TaskError("ai_tasks must be an object")
    out: dict[str, Any] = {}
    for task, choice in value.items():
        if task == "clip_method":
            if choice not in CLIP_METHODS:
                raise TaskError("clip_method must be auto, i2v or kenburns")
            out[task] = choice
            continue
        if task not in TASKS:
            raise TaskError(f"unknown AI job '{task}'")
        if not isinstance(choice, dict):
            raise TaskError(f"ai_tasks.{task} must be an object with provider and model")
        prov = str(choice.get("provider") or "auto")
        model = str(choice.get("model") or "").strip()
        if prov != "auto" and prov not in REGISTRY:
            raise TaskError(f"ai_tasks.{task}: unknown provider '{prov}'")
        if model and not MODEL_RE.fullmatch(model):
            raise TaskError(f"ai_tasks.{task}: '{model[:40]}' is not a model id")
        if prov == "auto" and model:
            raise TaskError(f"ai_tasks.{task}: pick a provider for the model '{model[:40]}'")
        out[task] = {"provider": prov, "model": model}
    return out


def _host_ok(host: str, *, local_only: bool) -> tuple[bool, bool]:
    """(allowed, is_local) for a URL host. Cloud metadata and link-local addresses are never allowed."""
    if host == "localhost" or host.endswith(".localhost"):
        return True, True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        local = host.endswith(".local")
        return (local or not local_only), local
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        return False, False
    local = ip.is_loopback or ip.is_private
    return (local or not local_only), local


def clean_url(raw: Any, *, local_only: bool, field: str) -> str | None:
    """A base URL a user typed: http(s), no user:password, no query; https unless it is on this
    computer or the home network (so a key is never sent in clear over the internet)."""
    if raw in (None, ""):
        return None
    if not isinstance(raw, str) or len(raw) > 300:
        raise TaskError(f"{field} must be a URL")
    u = urlparse(raw.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise TaskError(f"{field} must start with http:// or https://")
    if u.username or u.password or u.query or u.fragment:
        raise TaskError(f"{field} must not carry a user name, password, query or #fragment")
    ok, local = _host_ok(u.hostname.lower(), local_only=local_only)
    if not ok:
        raise TaskError(f"{field} must be on this computer or your home network" if local_only
                        else f"{field}: that address is not allowed")
    if u.scheme == "http" and not local:
        raise TaskError(f"{field} must use https:// when it is not on this computer or your network")
    return raw.strip().rstrip("/")


def validate_custom(value: Any) -> dict[str, str] | None:
    if value in (None, {}):
        return None
    if not isinstance(value, dict):
        raise TaskError("custom_llm must be an object with url, model and label")
    url = clean_url(value.get("url"), local_only=False, field="custom_llm.url")
    model = str(value.get("model") or "").strip()
    label = str(value.get("label") or "").strip()
    if not url:
        return None
    if model and not MODEL_RE.fullmatch(model):
        raise TaskError("custom_llm.model is not a model id")
    if label and not LABEL_RE.fullmatch(label):
        raise TaskError("custom_llm.label must be up to 60 plain characters")
    return {"url": url, "model": model, "label": label}


# -- reading the choice ---------------------------------------------------------------------------
def _setting(name: str) -> Any:
    try:
        from mewlith import settings

        return settings.get(name)
    except Exception:  # noqa: BLE001 - no settings file, hosted tenant: the defaults
        return None


def pick(task: str | None) -> tuple[str | None, str | None]:
    """(provider id or None for auto, model id or None) for a job."""
    if not task:
        return None, None
    saved = _setting("ai_tasks") or {}
    p = saved.get(task) if isinstance(saved, dict) else None
    if not isinstance(p, dict):  # never set: the job's default (an explicit "auto" is kept as auto)
        return TASK_DEFAULTS.get(task), None
    prov = p.get("provider") or "auto"
    return (None if prov == "auto" else prov), (p.get("model") or None)


def local_first(task: str | None) -> bool:
    return task in LOCAL_FIRST


def tier(spec: Any) -> int:
    """0 = AI on this computer or your own endpoint, 1 = free cloud tier, 2 = paid."""
    if spec.id in ON_DEVICE:
        return 0
    return 1 if spec.free_tier else 2


def picker_key(spec: Any) -> tuple[int, int, int]:
    """Built-in first, then Ollama, then LM Studio / any OpenAI-compatible endpoint, then free cloud, then paid."""
    t = tier(spec)
    return t, (ON_DEVICE.index(spec.id) if t == 0 else 0), spec.priority


def planner() -> dict[str, Any]:
    """The recommended built-in planner model and whether it is on this computer (no network)."""
    from mewlith import gguf_runtime

    model = gguf_runtime.by_id(PLANNER_MODEL)
    try:
        installed = PLANNER_MODEL in gguf_runtime.installed_ids()
        ready = gguf_runtime.ready()
    except OSError:
        installed = ready = False
    return {"engine": PLANNER_MODEL, "label": model.label if model else PLANNER_MODEL,
            "size_gb": model.download_gb if model else None, "licence": model.license if model else "",
            "installed": installed, "ready": ready}


def clip_method() -> str:
    m = (_setting("ai_tasks") or {}).get("clip_method")
    return m if m in CLIP_METHODS else "auto"


def custom() -> dict[str, str]:
    """The custom endpoint from Settings, or CUSTOM_LLM_URL / CUSTOM_LLM_MODEL from a trusted env.

    The URL decides where a key is sent, so a repository's own .env cannot set it (``config.env_trusted``)."""
    from mewlith import config

    c = _setting("custom_llm") or {}
    url = c.get("url") or ""
    if not url:
        try:
            url = clean_url(config.env_trusted("CUSTOM_LLM_URL") or "", local_only=False, field="CUSTOM_LLM_URL") or ""
        except TaskError:
            url = ""
    model = c.get("model") or config.env("CUSTOM_LLM_MODEL") or ""
    return {"url": url, "model": model, "label": c.get("label") or ""}


# -- catalogue and health -------------------------------------------------------------------------
def capabilities(spec: Any) -> list[str]:
    caps = ["chat"]
    if spec.supports_tools:
        caps.append("tools")
    if spec.supports_vision:
        caps.append("vision")
    if spec.supports_streaming:
        caps.append("streaming")
    return caps


def catalog(keys: dict[str, str] | None = None) -> dict[str, Any]:
    """Every provider with what it can do, whether it is ready, and the models it may use per role."""
    from mewlith import local_llm
    from mewlith.providers import REGISTRY

    rows = []
    for spec in sorted(REGISTRY.values(), key=picker_key):
        try:
            roles = {r: spec.all_models(r)[:8] for r in ("text", "strong", "agent", "vision")}
        except Exception:  # noqa: BLE001 - a local runtime that cannot answer still lists
            roles = {"text": [spec.text_model]}
        models = list(dict.fromkeys(m for ms in roles.values() for m in ms))
        label = "Built-in (offline)" if spec.id == "local" else spec.label
        rows.append({"id": spec.id, "label": label, "tier": tier(spec), "local": spec.local, "free": spec.free_tier,
                     "ready": spec.key(keys) is not None, "capabilities": capabilities(spec),
                     "models": models, "roles": roles, "signup_url": spec.signup_url, "notes": spec.notes,
                     "env_keys": list(spec.env_keys)})
    tasks = {}
    for t, meta in TASKS.items():
        prov, model = pick(t)
        tasks[t] = {"provider": prov or "auto", "model": model or "", "default": TASK_DEFAULTS.get(t, "auto"),
                    "local_first": t in LOCAL_FIRST, **meta}
    return {"providers": rows, "tasks": tasks, "clip_method": clip_method(), "offline": local_llm.offline(),
            "custom": custom(), "planner": planner()}


_MODELS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _get_json(url: str, headers: dict[str, str], timeout: float) -> Any:
    if urlparse(url).scheme not in ("http", "https"):
        raise ValueError("not an http(s) URL")
    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - http(s) only; URL from the registry or a checked setting
        return json.loads(r.read(2_000_000).decode("utf-8", "replace"))


def live_models(provider: str, keys: dict[str, str] | None = None, *, timeout: float = 6.0) -> dict[str, Any]:
    """Ask a provider which models it serves. ``ok`` doubles as a health check (key valid, server up).

    The URL always comes from the provider registry or a validated setting, never from the request.
    """
    from mewlith.providers import REGISTRY

    spec = REGISTRY.get(provider)
    if spec is None:
        raise TaskError("unknown provider")
    key = spec.key(keys)
    if key is None:
        return {"provider": provider, "ok": False, "models": [], "error": "not set up yet: add a key or turn it on"}
    cache_key = f"{provider}|{hash(key)}"
    hit = _MODELS_CACHE.get(cache_key)
    if hit and time.monotonic() - hit[0] < 60:
        return hit[1]
    t0 = time.monotonic()
    try:
        if spec.kind == "ollama":
            from mewlith import local_llm

            data = _get_json(local_llm.ollama_url() + "/api/tags", {}, timeout)
            ids = [m.get("name", "") for m in (data.get("models") or []) if isinstance(m, dict)]
        elif spec.kind == "anthropic":
            data = _get_json("https://api.anthropic.com/v1/models",
                             {"x-api-key": key, "anthropic-version": "2023-06-01"}, timeout)
            ids = [m.get("id", "") for m in (data.get("data") or []) if isinstance(m, dict)]
        else:
            base = (spec.url() or "https://api.openai.com/v1").rstrip("/")
            hdrs = {} if key in ("local", "none") else {"Authorization": f"Bearer {key}"}
            data = _get_json(base + "/models", hdrs, timeout)
            items = data.get("data") if isinstance(data, dict) else data
            ids = [m.get("id", "") for m in (items or []) if isinstance(m, dict)]
        ids = sorted({i for i in ids if isinstance(i, str) and MODEL_RE.fullmatch(i)})[:500]
        out = {"provider": provider, "ok": True, "models": ids, "ms": int((time.monotonic() - t0) * 1000)}
    except urllib.error.HTTPError as exc:
        why = "the key was refused" if exc.code in (401, 403) else f"the server answered {exc.code}"
        out = {"provider": provider, "ok": False, "models": [], "error": why, "status": exc.code}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        out = {"provider": provider, "ok": False, "models": [], "error": f"could not reach it ({type(exc).__name__})"}
    _MODELS_CACHE[cache_key] = (time.monotonic(), out)
    return out
