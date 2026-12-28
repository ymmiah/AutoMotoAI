"""FreeLLMApi gateway: an OpenAI-compatible server the user runs (default http://localhost:3001/v1).

The address and model are ordinary settings. The API key is kept in the OS keychain
(the same vault as other Mewlith AI keys) or, when no password store exists and the
person chooses it, for this process only. The key is never written to settings, logged,
or returned by the API.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlparse

DEFAULT_URL = "http://localhost:3001/v1"
DEFAULT_MODEL = "auto"
KEY_ACCOUNT = "freellmapi"


class GatewayError(ValueError):
    pass


def _keyring():
    from mewlith import free_router

    return free_router.KEYRING_SERVICE, free_router._backend()


def _cache_drop() -> None:
    from mewlith import free_router

    with free_router._lock:
        free_router._cache.pop(KEY_ACCOUNT, None)


def get_key() -> str | None:
    """Saved key, or None. Never raises with the key in the message."""
    from mewlith import free_router

    with free_router._lock:
        if KEY_ACCOUNT in free_router._session_keys:
            return free_router._session_keys[KEY_ACCOUNT]
        hit = free_router._cache.get(KEY_ACCOUNT)
        if hit and time.monotonic() - hit[0] < 30:
            return hit[1]
    _service, kr = _keyring()
    k = None
    if kr is not None:
        try:
            k = kr.get_password(_service, KEY_ACCOUNT) or None
        except Exception:  # noqa: BLE001 - do not surface backend text
            k = None
    with free_router._lock:
        free_router._cache[KEY_ACCOUNT] = (time.monotonic(), k)
    return k


def set_key(key: str, *, session_only: bool = False) -> str:
    key = (key or "").strip()
    if not (8 <= len(key) <= 300) or any(c.isspace() for c in key):
        raise GatewayError("That does not look like an API key.")
    from mewlith import free_router

    if session_only:
        with free_router._lock:
            free_router._session_keys[KEY_ACCOUNT] = key
            free_router._cache.pop(KEY_ACCOUNT, None)
        return "session"
    _service, kr = _keyring()
    if kr is None:
        raise GatewayError("No password store was found on this computer. Choose 'this session only' to use the key until Mewlith closes.")
    try:
        kr.set_password(_service, KEY_ACCOUNT, key)
    except Exception:  # noqa: BLE001
        raise GatewayError("Your computer's password store refused to save the key. Unlock it and try again.") from None
    with free_router._lock:
        free_router._session_keys.pop(KEY_ACCOUNT, None)
        free_router._cache.pop(KEY_ACCOUNT, None)
    return "keychain"


def remove_key() -> None:
    from mewlith import free_router

    with free_router._lock:
        free_router._session_keys.pop(KEY_ACCOUNT, None)
        free_router._cache.pop(KEY_ACCOUNT, None)
    _service, kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(_service, KEY_ACCOUNT)
        except Exception:  # noqa: BLE001 - already gone
            pass


def _saved() -> dict[str, str]:
    try:
        from mewlith import settings

        raw = settings.get("freellmapi") or {}
    except Exception:  # noqa: BLE001
        raw = {}
    return raw if isinstance(raw, dict) else {}


def base_url() -> str:
    return str(_saved().get("url") or DEFAULT_URL).rstrip("/")


def model() -> str:
    return str(_saved().get("model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL


def validate_config(value: Any) -> dict[str, str] | None:
    """Keep only the address and model. A nested key is dropped, never stored."""
    from mewlith.ai_tasks import MODEL_RE, TaskError, clean_url

    if value in (None, {}):
        return None
    if not isinstance(value, dict):
        raise TaskError("freellmapi must be an object with url and model")
    raw_url = value.get("url")
    if raw_url in (None, ""):
        url = DEFAULT_URL
    else:
        url = clean_url(raw_url, local_only=False, field="freellmapi.url") or DEFAULT_URL
    chosen = str(value.get("model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    if not MODEL_RE.fullmatch(chosen):
        raise TaskError("freellmapi.model is not a model id")
    return {"url": url.rstrip("/"), "model": chosen}


def public() -> dict[str, Any]:
    from mewlith import free_router

    return {"url": base_url(), "model": model(), "configured": get_key() is not None,
            "keychain": free_router.keychain_label() or ""}


def _redact(text: str, key: str) -> str:
    out = text or ""
    if key and key in out:
        out = out.replace(key, "•••")
    return out.replace("\n", " ")[:240]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def _open(url: str, *, key: str, data: bytes | None, timeout: float) -> tuple[int, Any]:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise GatewayError("The address must start with http:// or https://")
    headers = {"Accept": "application/json", "User-Agent": "Mewlith"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=timeout) as resp:  # nosec B310 - scheme and host checked above
            body = resp.read(2_000_000)
            code = getattr(resp, "status", 200) or 200
    except urllib.error.HTTPError as exc:
        snippet = ""
        try:
            snippet = exc.read(2000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            snippet = ""
        raise GatewayError(_redact(f"the server answered {exc.code}" + (f": {snippet}" if snippet else ""), key)) from None
    try:
        parsed_body = json.loads(body.decode("utf-8", "replace") or "{}")
    except ValueError:
        parsed_body = {}
    return code, parsed_body


def _checked_url(raw: str | None) -> str:
    from mewlith.ai_tasks import TaskError, clean_url

    chosen = (raw or "").strip() or base_url()
    try:
        url = clean_url(chosen, local_only=False, field="freellmapi.url")
    except TaskError as exc:
        raise GatewayError(str(exc)) from None
    return (url or DEFAULT_URL).rstrip("/")


def _checked_key(raw: str | None) -> str:
    from mewlith import config

    pasted = config.real_key(raw) if raw else None
    key = pasted or config.real_key(config.env("FREELLMAPI_API_KEY")) or get_key()
    if not key:
        raise GatewayError("Add an API key first.")
    return key


def _model_ids(data: Any) -> list[str]:
    from mewlith.ai_tasks import MODEL_RE

    items = data.get("data") if isinstance(data, dict) else data
    if isinstance(data, dict) and not items:
        items = data.get("models")
    ids = []
    for item in items or []:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            ids.append(item["id"])
        elif isinstance(item, str):
            ids.append(item)
    return sorted({i for i in ids if MODEL_RE.fullmatch(i)})[:500]


def list_models(url: str | None = None, key: str | None = None, *, timeout: float = 8.0) -> dict[str, Any]:
    try:
        base = _checked_url(url)
        secret = _checked_key(key)
    except GatewayError as exc:
        return {"ok": False, "models": [], "error": str(exc)}
    try:
        _code, data = _open(base + "/models", key=secret, data=None, timeout=timeout)
    except GatewayError as exc:
        return {"ok": False, "models": [], "error": _redact(str(exc), secret)}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "models": [], "error": _redact(f"could not reach it ({type(exc).__name__})", secret)}
    return {"ok": True, "models": _model_ids(data)}


def test_connection(url: str | None = None, model_id: str | None = None, key: str | None = None) -> dict[str, Any]:
    """List models, then send one tiny chat completion. The reply never contains the key."""
    from mewlith.ai_tasks import MODEL_RE

    listed = list_models(url, key)
    if not listed.get("ok"):
        return {"ok": False, "models": [], "message": listed.get("error") or "Could not list models"}
    chosen = (model_id or "").strip() or model()
    if not MODEL_RE.fullmatch(chosen):
        return {"ok": False, "models": listed["models"], "message": "That model id is not valid"}
    try:
        base = _checked_url(url)
        secret = _checked_key(key)
    except GatewayError as exc:
        return {"ok": False, "models": listed["models"], "message": str(exc)}
    payload = json.dumps({"model": chosen, "messages": [{"role": "user", "content": "Reply with ok."}],
                          "max_tokens": 16, "temperature": 0}).encode("utf-8")
    try:
        _code, data = _open(base + "/chat/completions", key=secret, data=payload, timeout=25.0)
    except GatewayError as exc:
        return {"ok": False, "models": listed["models"], "message": _redact(str(exc), secret)}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"ok": False, "models": listed["models"],
                "message": _redact(f"could not reach it ({type(exc).__name__})", secret)}
    text = ""
    choices = data.get("choices") if isinstance(data, dict) else None
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or "").strip()
    if not text:
        return {"ok": False, "models": listed["models"], "message": "The gateway listed models but returned no reply."}
    n = len(listed["models"])
    return {"ok": True, "models": listed["models"],
            "message": f"Connected. {n} model{'s' if n != 1 else ''} listed, and {chosen} replied."}
