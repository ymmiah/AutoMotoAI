"""The Mewlith free router: free cloud AI behind one local, OpenAI-compatible /v1 endpoint.

Built from scratch for Mewlith (clean-room: no third-party router code). It sits between the built-in offline
engine and your other providers. The order is built-in offline AI, then the free providers you added here, then
your other providers.

* The catalogue is data: mewlith/data/free_providers.json. Every limit there was read on the provider's own
  page on the checked date; anything unclear is left empty and marked unverified.
* Bring your own keys. Each person signs up with their own free account. Keys are kept in the OS keychain
  (Windows Credential Manager, macOS Keychain, Secret Service / libsecret) through mewlith.git_auth's vault
  checks, and they are never logged or sent anywhere except the provider's own address. Mewlith uses one key per
  provider and never pools or rotates accounts.
* Usage is counted per provider (per minute and per day). A provider at a verified limit is skipped until it resets.
* Consent is asked once ("Automatically switch to your next AI provider when one runs out or fails?").
  With yes (the default), a 429, quota, 5xx or timeout moves the same request on to the next provider you added,
  with the conversation intact, and the switch is logged. With no, Mewlith stops and asks. A free or local
  provider never fails over into a paid one unless you allowed that provider to use paid.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

CATALOG = Path(__file__).resolve().parent / "data" / "free_providers.json"
KEYRING_SERVICE = "Mewlith AI keys"
_lock = threading.Lock()
_minute: dict[str, deque] = {}
_EVENTS: deque = deque(maxlen=50)
_session_keys: dict[str, str] = {}  # only when no OS keychain exists and the person chose this session only
_CATALOG_CACHE: tuple[Path, int, dict[str, Any]] | None = None
_USAGE_CACHE: tuple[str, str, int, dict[str, Any]] | None = None


class FreeError(ValueError):
    pass


def catalog() -> dict[str, Any]:
    global _CATALOG_CACHE
    try:
        mtime = CATALOG.stat().st_mtime_ns
    except OSError:
        mtime = 0
    if _CATALOG_CACHE is not None and _CATALOG_CACHE[0] == CATALOG and _CATALOG_CACHE[1] == mtime:
        return _CATALOG_CACHE[2]
    data = json.loads(CATALOG.read_text(encoding="utf-8"))
    _CATALOG_CACHE = (CATALOG, mtime, data)
    return data


def entry(pid: str) -> dict[str, Any] | None:
    return next((p for p in catalog()["providers"] if p["id"] == pid), None)


def routable(p: dict[str, Any]) -> bool:
    """Free (or trial) and wired into Mewlith's router."""
    return p.get("tier") in ("free", "trial") and p.get("wired", True) and bool(p.get("base_url"))


# -- keys (OS keychain) ------------------------------------------------------------------------------
def _backend() -> Any:
    from mewlith import git_auth

    kr, _label = git_auth._backend()
    return kr


def keychain_label() -> str:
    from mewlith import git_auth

    return git_auth.keychain().get("label") or ""


def set_key(pid: str, key: str, *, session_only: bool = False) -> str:
    p = entry(pid)
    if p is None or not routable(p):
        raise FreeError("That provider cannot be added here.")
    key = (key or "").strip()
    if not (8 <= len(key) <= 300) or any(c.isspace() for c in key):
        raise FreeError("That does not look like an API key.")
    if session_only:
        with _lock:
            _session_keys[pid] = key
            _cache.pop(pid, None)
        return "session"
    kr = _backend()
    if kr is None:
        raise FreeError("No password store was found on this computer. Choose 'this session only' to use the key until Mewlith closes.")
    try:
        kr.set_password(KEYRING_SERVICE, pid, key)
    except Exception:  # noqa: BLE001 - never echo the key or the backend error text
        raise FreeError("Your computer's password store refused to save the key. Unlock it and try again.") from None
    with _lock:
        _session_keys.pop(pid, None)
        _cache.pop(pid, None)
    return "keychain"


_cache: dict[str, tuple[float, str | None]] = {}  # keychain reads are cached briefly (chat asks for keys often)


def get_key(pid: str) -> str | None:
    with _lock:
        if pid in _session_keys:
            return _session_keys[pid]
        hit = _cache.get(pid)
        if hit and time.monotonic() - hit[0] < 30:
            return hit[1]
    kr = _backend()
    k = None
    if kr is not None:
        try:
            k = kr.get_password(KEYRING_SERVICE, pid) or None
        except Exception:  # noqa: BLE001
            k = None
    with _lock:
        _cache[pid] = (time.monotonic(), k)
    return k


def remove_key(pid: str) -> None:
    with _lock:
        _session_keys.pop(pid, None)
        _cache.pop(pid, None)
    kr = _backend()
    if kr is not None:
        with contextlib.suppress(Exception):  # already gone
            kr.delete_password(KEYRING_SERVICE, pid)


def added() -> list[str]:
    return [p["id"] for p in catalog()["providers"] if routable(p) and get_key(p["id"])]


def test(pid: str, key: str | None = None) -> dict[str, Any]:
    """Ask the provider for its model list with the pasted (or saved) key. The key only goes to the
    provider's own https address from the catalogue; the answer never contains it."""
    import urllib.error
    import urllib.request

    p = entry(pid)
    if p is None or not routable(p):
        raise FreeError("That provider cannot be tested here.")
    k = (key or "").strip() or get_key(pid)
    if not k:
        raise FreeError("Paste a key first.")
    url = p["base_url"].rstrip("/") + "/models"
    if not url.startswith("https://"):
        raise FreeError("Only https provider addresses are used.")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {k}", "User-Agent": "Mewlith"})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=12) as r:  # nosec B310 - fixed https catalogue URL
            data = json.loads(r.read(2_000_000) or b"{}")
    except urllib.error.HTTPError as exc:
        why = {401: "the key was refused", 403: "the key has no access", 429: "rate limited right now (the key works)"}
        return {"ok": exc.code == 429, "status": exc.code, "message": why.get(exc.code, f"the provider answered {exc.code}")}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return {"ok": False, "status": None, "message": "could not reach the provider"}
    ids = [str(m.get("id")) for m in (data.get("data") or data.get("models") or []) if isinstance(m, dict)][:200]
    return {"ok": True, "status": 200, "models": ids[:40], "count": len(ids), "ms": int((time.monotonic() - t0) * 1000),
            "message": f"works: {len(ids)} models"}


# -- preferences -------------------------------------------------------------------------------------
def _setting(name: str, default: Any) -> Any:
    try:
        from mewlith import settings

        v = settings.get(name)
        return default if v is None else v
    except Exception:  # noqa: BLE001
        return default


def auto_failover() -> bool:
    return bool(_setting("auto_failover", True))


def paid_allowed() -> set[str]:
    v = _setting("paid_allowed", [])
    return {str(x) for x in v} if isinstance(v, list) else set()


# -- usage and limits --------------------------------------------------------------------------------
def _usage_file() -> Path:
    from mewlith import home

    return Path(home.base()) / "free_router_usage.json"


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _load_usage() -> dict[str, Any]:
    global _USAGE_CACHE
    day = _day()
    f = _usage_file()
    try:
        mtime = f.stat().st_mtime_ns
    except OSError:
        return {"day": day, "providers": {}}
    key = str(f)
    if _USAGE_CACHE is not None and _USAGE_CACHE[0] == key and _USAGE_CACHE[1] == day and _USAGE_CACHE[2] == mtime:
        return _USAGE_CACHE[3]
    try:
        u = json.loads(f.read_text(encoding="utf-8"))
        res = u if isinstance(u, dict) and u.get("day") == day else {"day": day, "providers": {}}
    except (OSError, ValueError):
        res = {"day": day, "providers": {}}
    _USAGE_CACHE = (key, day, mtime, res)
    return res


def record(pid: str, ok: bool, status: int | None = None) -> None:
    """Count one request (no content, no key)."""
    if entry(pid) is None:
        return
    now = time.time()
    with _lock:
        q = _minute.setdefault(pid, deque())
        q.append(now)
        while q and now - q[0] > 60:
            q.popleft()
        u = _load_usage()
        p = u["providers"].setdefault(pid, {"requests": 0, "errors": 0, "limited": 0})
        p["requests"] += 1
        if not ok:
            p["errors"] += 1
        if status == 429:
            p["limited"] += 1
            p["limited_at"] = now
        try:
            f = _usage_file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(u), encoding="utf-8")
            global _USAGE_CACHE
            _USAGE_CACHE = (str(f), u.get("day") or _day(), f.stat().st_mtime_ns, u)
        except OSError:
            pass


def headroom(pid: str) -> bool:
    """False when a verified per-minute or per-day limit is reached, or after a 429 in the last minute."""
    p = entry(pid)
    if p is None:
        return True
    lim = p.get("limits") or {}
    now = time.time()
    with _lock:
        q = _minute.get(pid, deque())
        per_min = sum(1 for t in q if now - t <= 60)
        u = _load_usage()["providers"].get(pid, {})
    if lim.get("verified") and lim.get("rpm") and per_min >= int(lim["rpm"]):
        return False
    if lim.get("verified") and lim.get("rpd") and u.get("requests", 0) >= int(lim["rpd"]):
        return False
    return not (u.get("limited_at") and now - float(u["limited_at"]) < 60)


def note_switch(frm: str, to: str, reason: str) -> str:
    from mewlith.providers import REGISTRY

    name = lambda x: REGISTRY[x].label if x in REGISTRY else x
    msg = f"Switched to {name(to)} ({name(frm)} {reason})"
    _EVENTS.appendleft({"at": time.time(), "from": frm, "to": to, "reason": reason, "message": msg})
    return msg


def reason_for(status: int | None) -> str:
    if status == 429:
        return "limit reached"
    if status and status >= 500:
        return "is having problems"
    if status is None:
        return "did not answer"
    return f"failed ({status})"


def events() -> list[dict[str, Any]]:
    return list(_EVENTS)


def usage() -> dict[str, Any]:
    u = _load_usage()
    now = time.time()
    with _lock:
        per_min = {k: sum(1 for t in q if now - t <= 60) for k, q in _minute.items()}
    return {"day": u["day"], "providers": {k: {**v, "last_minute": per_min.get(k, 0)} for k, v in u["providers"].items()}}


# -- router token (the local /v1 endpoint) -----------------------------------------------------------
def router_token() -> str:
    f = _usage_file().with_name("free_router_token")
    try:
        t = f.read_text(encoding="utf-8").strip()
        if len(t) >= 32:
            return t
    except OSError:
        pass
    t = secrets.token_urlsafe(32)
    f.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(f), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(t)
    return t


def check_token(given: str) -> bool:
    return bool(given) and secrets.compare_digest(given.encode(), router_token().encode())


# -- ordering ----------------------------------------------------------------------------------------
def tier_of(spec: Any, *, local_first: bool = False) -> int:
    """Provider tier for automatic ordering.

    When offline mode or explicit local_first is active: local (0) -> free cloud with headroom (1) -> others (2).
    When online (offline is off) and online providers are configured: fast free cloud with headroom (0) ->
    other online providers (1) -> local/custom fallback (2), so online chat never stalls waiting on local models.
    """
    from mewlith import local_llm

    if local_first or local_llm.offline():
        if spec.local or spec.id in ("custom", "freellmapi"):
            return 0
        return 1 if spec.id in added() and headroom(spec.id) else 2
    if spec.local or spec.id == "custom":
        return 2
    if spec.id == "freellmapi":
        return 0  # a configured gateway is tried with free cloud, not after a local model load
    return 0 if spec.id in added() and headroom(spec.id) else 1


def view() -> dict[str, Any]:
    c = catalog()
    have = set(added())
    u = usage()["providers"]
    rows = []
    for p in c["providers"]:
        rows.append({**{k: p.get(k) for k in ("id", "name", "tier", "signup_url", "tos_url", "source", "commercial",
                                              "commercial_note", "limits", "models", "wired_note")},
                     "routable": routable(p), "added": p["id"] in have, "usage": u.get(p["id"], {}),
                     "warning": p.get("commercial") in ("no", "restricted")})
    return {"checked": c["checked"], "note": c["note"], "providers": rows, "auto_failover": auto_failover(),
            "paid_allowed": sorted(paid_allowed()), "events": events(), "keychain": keychain_label(),
            "paid_candidates": _paid_candidates()}


def _paid_candidates() -> list[dict[str, str]]:
    from mewlith.providers import REGISTRY

    return [{"id": p.id, "label": p.label} for p in REGISTRY.values() if not p.free_tier and not p.local]
