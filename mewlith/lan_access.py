"""Optional phone access on the same private network (off by default).

Security model: enabling is a loopback-only settings action; pairing uses a
short-lived one-time token (QR/link) or 6-digit code; each phone gets its own
revocable token, stored only as a SHA-256 hash. Only private/loopback client
addresses are accepted directly. An address does not prove the device is on
the same Wi-Fi; do not forward ports or put the desktop server behind a proxy.
Traffic is plain HTTP on the local network, so use a trusted network only.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Any

from mewlith import home

COOKIE = "mewlith_lan"
_LOCK = threading.Lock()
PAIR_TTL = 600
MAX_ATTEMPTS = 5
# Restrict phone access to actual private unicast ranges, not every address
# that Python classifies as non-global (e.g. reserved/documentation ranges).
_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "169.254.0.0/16", "fc00::/7", "fe80::/10",
))


def _path() -> Path:
    return home.base() / "lan_access.json"


def _load() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("enabled", False)
            data.setdefault("devices", [])
            data.setdefault("pairing", None)
            return data
    except (OSError, ValueError):
        pass
    return {"enabled": False, "devices": [], "pairing": None}


def _save(data: dict[str, Any]) -> None:
    p = _path()
    tmp = p.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def enabled() -> bool:
    return bool(_load()["enabled"])


def set_enabled(on: bool) -> dict[str, Any]:
    with _LOCK:
        data = _load()
        data["enabled"] = bool(on)
        if not on:
            data["pairing"] = None  # phones stop working at once; devices kept for re-enable
        _save(data)
        return data


def is_private_client(host: str) -> bool:
    if host in ("testclient", "localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback or any(ip in network for network in _PRIVATE_NETWORKS)


def lan_addresses() -> list[str]:
    """This computer's private IPv4 addresses (best effort, no traffic sent)."""
    found: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if is_private_client(ip) and not ip.startswith("127.") and ip not in found:
                found.append(ip)
    except OSError:
        pass
    if not found:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("192.168.0.1", 9))  # route lookup only, nothing is sent
                ip = s.getsockname()[0]
                if is_private_client(ip) and not ip.startswith("127."):
                    found.append(ip)
        except OSError:
            pass
    return found


def new_pairing(port: int) -> dict[str, Any]:
    """One-time pairing token + code. Only hashes are stored."""
    token = secrets.token_urlsafe(24)
    code = f"{secrets.randbelow(1_000_000):06d}"
    with _LOCK:
        data = _load()
        data["enabled"] = True
        data["pairing"] = {"token_hash": _hash(token), "code_hash": _hash(code),
                           "expires": time.time() + PAIR_TTL, "attempts": 0}
        _save(data)
    urls = [f"http://{ip}:{port}/pair?t={token}" for ip in lan_addresses()]
    return {"code": code, "urls": urls, "expires_in": PAIR_TTL,
            "qr_svg": qr_svg(urls[0]) if urls else None}


def qr_svg(url: str) -> str | None:
    try:
        import io

        import segno  # BSD-3, pure Python; optional at runtime
    except ImportError:
        return None
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=6, border=2,
                                    dark="#111827", light="#ffffff")
    return buf.getvalue().decode()


def pair(secret: str, device_name: str) -> str | None:
    """Exchange a pairing token/code for a per-phone token (returned once)."""
    secret = (secret or "").strip()
    if not secret:
        return None
    with _LOCK:
        data = _load()
        pairing = data.get("pairing")
        if not data["enabled"] or not pairing or pairing.get("expires", 0) < time.time():
            return None
        if pairing.get("attempts", 0) >= MAX_ATTEMPTS:
            data["pairing"] = None
            _save(data)
            return None
        # Preserve URL-safe random tokens exactly (hyphens are valid).
        # Only normalise spacing/dashes for the user-entered numeric code.
        code = secret.replace(" ", "").replace("-", "")
        ok = hmac.compare_digest(_hash(secret), pairing.get("token_hash", "")) or (
            len(code) == 6 and code.isascii() and code.isdigit() and
            hmac.compare_digest(_hash(code), pairing.get("code_hash", ""))
        )
        if not ok:
            pairing["attempts"] = pairing.get("attempts", 0) + 1
            _save(data)
            return None
        token = secrets.token_urlsafe(32)
        data["devices"] = [d for d in data["devices"] if isinstance(d, dict)][-19:]
        data["devices"].append({
            "id": secrets.token_hex(6), "name": (device_name or "Phone")[:60],
            "token_hash": _hash(token), "created": int(time.time()),
            "last_seen": int(time.time())})
        data["pairing"] = None  # one-time
        _save(data)
        return token


def device_for_token(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    data = _load()
    if not data["enabled"]:
        return None
    digest = _hash(token)
    for device in data["devices"]:
        if isinstance(device, dict) and hmac.compare_digest(digest, device.get("token_hash", "")):
            return device
    return None


def revoke(device_id: str) -> bool:
    with _LOCK:
        data = _load()
        before = len(data["devices"])
        data["devices"] = [d for d in data["devices"] if d.get("id") != device_id]
        _save(data)
        return len(data["devices"]) < before


def status(port: int) -> dict[str, Any]:
    data = _load()
    return {"enabled": bool(data["enabled"]), "addresses": lan_addresses(), "port": port,
            "devices": [{"id": d.get("id"), "name": d.get("name"), "created": d.get("created"),
                         "last_seen": d.get("last_seen")} for d in data["devices"] if isinstance(d, dict)]}
