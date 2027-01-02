"""Zero-signup, no-API-key public LLM providers with automatic failover.

Verified live (anonymous, per-IP free quota):

* Kilo AI Gateway   https://ai-gateway.kilo.ai/api/v1          no Authorization header
* OVH AI Endpoints  https://oai.endpoints.kepler.ai.cloud.ovh.net/v1  no Authorization header
* LLM7.io           https://api.llm7.io/v1                    Authorization: Bearer unused
* AI Horde          https://oai.aihorde.net/v1                Authorization: Bearer 0000000000
* Free.ai           https://api.free.ai/v1                    no Authorization header
* Pollinations      https://text.pollinations.ai/openai       no Authorization header
* APIsFreeLLM       https://api.apisfreellm.com/v1            no Authorization header
* flm               https://flm.stonech.at/v1                 no Authorization header
* BlockRun          https://blockrun.ai/api/v1                no Authorization header
* mlvoca            https://mlvoca.com/api/generate           no Authorization header (Ollama generate API)

ch.at answered HTTP 500 upstream errors, so it is not included.

These are public anonymous services: they may log prompts. They are on by default so a fresh
install answers out of the box without API keys, and can be switched off any time in Settings
(or by turning Offline mode on). They are always tried after the user's own providers and local models.
"""

from __future__ import annotations

import contextvars
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any

KEYLESS_ORDER: tuple[str, ...] = (
    "kilo",
    "ovh",
    "llm7",
    "aihorde",
    "freeai",
    "pollinations",
    "apisfreellm",
    "flm",
    "blockrun",
    "mlvoca",
)
AUTO_ID = "keyless"  # the chat model menu's "Free Keyless (automatic)" choice

# Providers that reject a dummy bearer token (401 / 403) or work cleanly with no Authorization header.
NO_AUTH_HEADER = frozenset({
    "kilo",
    "ovh",
    "freeai",
    "pollinations",
    "apisfreellm",
    "flm",
    "blockrun",
    "mlvoca",
})
PLACEHOLDER_KEYS = {
    "kilo": "unused",
    "ovh": "unused",
    "llm7": "unused",
    "aihorde": "0000000000",
    "freeai": "unused",
    "pollinations": "unused",
    "apisfreellm": "unused",
    "flm": "unused",
    "blockrun": "unused",
    "mlvoca": "unused",
}

# OVH anonymous limits are per model, so a 429 rotates to the next OVH model.
ROTATE_ON_429 = frozenset({"ovh"})

VERIFIED_MODELS: dict[str, tuple[str, ...]] = {
    "kilo": ("kilo-auto/free", "liquid/lfm-3-1.7b:free", "nvidia/nemotron-3.5-lightning:free"),
    "ovh": ("Mistral-Small-3.2-24B-Instruct-2506", "gpt-oss-20b", "gemma-4-26b-a4b", "gpt-oss-120b",
            "Qwen3.5-9B", "Qwen3.6-27B", "Meta-Llama-3_3-70B-Instruct", "Olala-v1.0-mini-7A1B",
            "Olala-v1.0-summarise"),
    "llm7": ("gpt-oss:20b", "gemma4:31b", "mistral-Nemo-Instruct-2407"),
    "aihorde": ("Qwen/Qwen3.8-Flash-Next", "koboldcpp/Qwen3-8B", "koboldcpp/Llama-3.2-3B-Instruct"),
    "freeai": ("auto", "auto-fast", "auto-chat", "auto-coding", "auto-reasoning", "qwen3-8b", "qwen3-coder",
               "mistral", "deepseek-r1"),
    "pollinations": ("openai-fast",),
    "apisfreellm": ("free-ai",),
    "flm": ("auto",),
    "blockrun": ("nvidia/nemotron-3.5-lightning", "nvidia/nemotron-3-super-120b",
                 "nvidia/nemotron-3-ultra-550b", "nvidia/minimax-m3.1-flash",
                 "nvidia/nemotron-3.5-bolt", "stepfun/step-5-preview",
                 "poolside/laguna-xs-2.1", "thinkingmachines/inkling-2-small"),
    "mlvoca": ("deepseek-r1:1.5b", "tinyllama"),
}
# OVH models that are not plain chat (translate needs source_language).
OVH_EXCLUDE = frozenset({"Olala-v1.0-translate"})

# Providers whose /models URL differs from <base_url>/models, or that have no public /models endpoint.
DISCOVERY_URLS: dict[str, str | None] = {
    "pollinations": "https://text.pollinations.ai/models",
    "mlvoca": None,
}

PRIVACY_NOTE = ("Public anonymous service with a free per-IP allowance and no sign-up or API key. "
                "It may log prompts, so do not send private information.")

COOLDOWN_DEFAULT_S = 120.0
COOLDOWN_MAX_S = 900.0
DISCOVERY_TTL_S = 1800.0

_lock = threading.Lock()
_cooldown: dict[tuple[str, str], float] = {}
_discovered: dict[str, tuple[float, tuple[str, ...]]] = {}


def allowed() -> bool:
    """True when free public AI is enabled in Settings (on by default; users may switch it off)."""
    try:
        from mewlith import local_llm, settings

        return not local_llm.offline() and settings.get("free_public_ai") is True
    except Exception:  # noqa: BLE001 - unreadable settings mean "not allowed"
        return False


def is_keyless(provider_id: str | None) -> bool:
    return provider_id in KEYLESS_ORDER


def placeholder_key(provider_id: str) -> str:
    return PLACEHOLDER_KEYS.get(provider_id, "unused")


def _model_ok(provider_id: str, model: str) -> bool:
    from mewlith.ai_tasks import MODEL_RE

    if not model or not MODEL_RE.fullmatch(model):
        return False
    if provider_id == "kilo":
        return model == "kilo-auto/free" or model.endswith(":free")
    if provider_id == "ovh":
        return model in VERIFIED_MODELS["ovh"] and model not in OVH_EXCLUDE
    if provider_id == "llm7":
        return model in VERIFIED_MODELS["llm7"]
    if provider_id == "pollinations":
        return model in VERIFIED_MODELS["pollinations"]
    if provider_id == "apisfreellm":
        return model == "free-ai"
    if provider_id == "flm":
        return model == "auto"
    return True


def _parse_models(provider_id: str, data: Any) -> tuple[str, ...]:
    items = data.get("data") if isinstance(data, dict) else data
    out: list[str] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if provider_id == "pollinations":
            if item.get("tier") != "anonymous":
                continue
            mid = item.get("name") or item.get("id")
        else:
            mid = item.get("id")
        if not isinstance(mid, str):
            continue
        if provider_id == "llm7" and item.get("tier") != "turbo":
            continue
        if provider_id == "blockrun" and item.get("billing_mode") != "free" and not mid.endswith(":free"):
            continue
        if _model_ok(provider_id, mid) and mid not in out:
            out.append(mid)
    return tuple(out)


def discover(provider_id: str, *, timeout: float = 6.0, force: bool = False) -> tuple[str, ...]:
    """Live model list (cached), filtered to models that work without a key. Falls back to the verified list."""
    from mewlith.providers import REGISTRY

    if not allowed():
        return VERIFIED_MODELS[provider_id]
    now = time.monotonic()
    with _lock:
        hit = _discovered.get(provider_id)
    if hit and not force and now - hit[0] < DISCOVERY_TTL_S:
        return hit[1]
    spec = REGISTRY[provider_id]
    disc_url = DISCOVERY_URLS.get(provider_id, (spec.base_url or "").rstrip("/") + "/models")
    if not disc_url:
        result = VERIFIED_MODELS[provider_id]
        with _lock:
            _discovered[provider_id] = (now, result)
        return result
    headers = {"Accept": "application/json", "User-Agent": "Mewlith"}
    if provider_id not in NO_AUTH_HEADER:
        headers["Authorization"] = "Bearer " + placeholder_key(provider_id)
    found: tuple[str, ...] = ()
    try:
        req = urllib.request.Request(disc_url, headers=headers)
        if not allowed():
            return VERIFIED_MODELS[provider_id]
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - fixed https registry URLs
            found = _parse_models(provider_id, json.loads(resp.read(4_000_000).decode("utf-8", "replace") or "{}"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        found = ()
    if provider_id in ("aihorde", "kilo", "freeai", "blockrun") and found:
        verified = [m for m in VERIFIED_MODELS[provider_id] if m in found]
        found = tuple(verified + [m for m in found if m not in verified])
    result = found or VERIFIED_MODELS[provider_id]
    with _lock:
        _discovered[provider_id] = (now, result)
    return result


def models_for(provider_id: str) -> list[str]:
    """Models to offer/try: the verified list first; discovery refreshes it in the background."""
    with _lock:
        hit = _discovered.get(provider_id)
    if hit and time.monotonic() - hit[0] < DISCOVERY_TTL_S:
        return list(hit[1])
    if allowed():  # no contact with public services at all when disabled
        _refresh_async(provider_id)
    return list(VERIFIED_MODELS[provider_id])


def _refresh_async(provider_id: str) -> None:
    if not allowed():
        return
    with _lock:
        hit = _discovered.get(provider_id)
        if hit and hit[0] == -1.0:
            return
        _discovered[provider_id] = (-1.0, VERIFIED_MODELS[provider_id])

    def run() -> None:
        try:
            if allowed():
                discover(provider_id, force=True)
        except Exception:  # noqa: BLE001 - discovery is best effort
            pass
        finally:
            with _lock:
                if _discovered.get(provider_id, (None, ()))[0] == -1.0:
                    _discovered.pop(provider_id, None)

    context = contextvars.copy_context()
    threading.Thread(target=context.run, args=(run,), name=f"keyless-discover-{provider_id}", daemon=True).start()


def cool_down(provider_id: str, model: str, *, status: int | None, retry_after: float | None = None) -> None:
    """Skip a rate-limited / failing keyless provider (or OVH model) for a short while."""
    if not is_keyless(provider_id):
        return
    ttl = COOLDOWN_DEFAULT_S
    if retry_after:
        ttl = min(max(float(retry_after), 15.0), COOLDOWN_MAX_S)
    target = model if provider_id in ROTATE_ON_429 and status == 429 else "*"
    with _lock:
        _cooldown[(provider_id, target)] = time.monotonic() + ttl


def cooling(provider_id: str, model: str | None = None) -> bool:
    now = time.monotonic()
    with _lock:
        for key in ((provider_id, "*"), (provider_id, model or "")):
            until = _cooldown.get(key)
            if until is None:
                continue
            if until <= now:
                _cooldown.pop(key, None)
                continue
            return True
    return False


def provider_cooling(provider_id: str) -> bool:
    """Whole provider cooling, or (for OVH) every one of its models cooling."""
    if cooling(provider_id):
        return True
    if provider_id in ROTATE_ON_429:
        return all(cooling(provider_id, m) for m in models_for(provider_id))
    return False


def clear_cooldowns() -> None:
    with _lock:
        _cooldown.clear()
        _discovered.clear()


def strip_auth_hook(request: Any) -> None:
    request.headers.pop("authorization", None)
    request.headers.pop("Authorization", None)
