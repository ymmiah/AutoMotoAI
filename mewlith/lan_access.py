"""Optional phone access on the same private network (off by default).

Security model: enabling is a loopback-only settings action; pairing uses a
short-lived one-time token (QR/link) or 6-digit code; each phone gets its own
revocable token, stored only as a SHA-256 hash. Only private/loopback client
addresses are accepted directly. An address does not prove the device is on
the same Wi-Fi; do not forward ports or put the desktop server behind a proxy.

Opt-in HTTPS ('tls_enabled'): generates a local ECDSA P-256 self-signed
certificate with SANs for localhost and the machine's current LAN IPs, and
embeds the SHA-256 certificate fingerprint ('fp=...') in the pairing QR URL
for certificate pinning. Plain HTTP remains available as a fallback with an
explicit warning when TLS is disabled or unavailable.
"""
from __future__ import annotations

import datetime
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
PLAIN_HTTP_WARNING = (
    "Plain HTTP on your local network. Enable LAN HTTPS in Settings > Phone "
    "to encrypt traffic and pin the certificate fingerprint."
)
# Restrict phone access to actual private unicast ranges, not every address
# that Python classifies as non-global (e.g. reserved/documentation ranges).
_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "169.254.0.0/16", "fc00::/7", "fe80::/10",
))


def _path() -> Path:
    return home.base() / "lan_access.json"


def _tls_dir() -> Path:
    return home.base() / "lan_tls"


def _load() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("enabled", False)
            data.setdefault("tls_enabled", False)
            data.setdefault("devices", [])
            data.setdefault("pairing", None)
            return data
    except (OSError, ValueError):
        pass
    return {"enabled": False, "tls_enabled": False, "devices": [], "pairing": None}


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


def tls_enabled() -> bool:
    return bool(_load().get("tls_enabled", False))


def set_enabled(on: bool) -> dict[str, Any]:
    with _LOCK:
        data = _load()
        data["enabled"] = bool(on)
        if not on:
            data["pairing"] = None  # phones stop working at once; devices kept for re-enable
        _save(data)
        return data


def set_tls_enabled(on: bool) -> dict[str, Any]:
    with _LOCK:
        data = _load()
        data["tls_enabled"] = bool(on)
        _save(data)
        return data


def _format_fingerprint(hex_digest: str) -> str:
    h = hex_digest.upper()
    return ":".join(h[i:i + 2] for i in range(0, len(h), 2))


def tls_fingerprint() -> str | None:
    """Return the formatted SHA-256 fingerprint of the current LAN TLS cert, if present."""
    cert_path = _tls_dir() / "cert.pem"
    if not cert_path.is_file():
        return None
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes

        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        return _format_fingerprint(cert.fingerprint(hashes.SHA256()).hex())
    except Exception:
        return None


def ensure_tls_cert(addresses: list[str] | None = None) -> dict[str, str]:
    """Generate or reuse a cross-platform self-signed ECDSA P-256 cert for LAN HTTPS.

    Covers localhost, 127.0.0.1, ::1, and all current LAN IPv4 addresses in SANs.
    Returns 'cert_path', 'key_path', 'fingerprint' (colon-hex), and 'fingerprint_hex'.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    addrs = list(addresses) if addresses is not None else lan_addresses()
    tls_dir = _tls_dir()
    tls_dir.mkdir(parents=True, exist_ok=True)
    cert_path = tls_dir / "cert.pem"
    key_path = tls_dir / "key.pem"

    expected_ips = {"127.0.0.1", "::1"}
    for a in addrs:
        try:
            expected_ips.add(str(ipaddress.ip_address(a)))
        except ValueError:
            pass

    if cert_path.is_file() and key_path.is_file():
        try:
            existing = x509.load_pem_x509_certificate(cert_path.read_bytes())
            now = datetime.datetime.now(datetime.timezone.utc)
            san = existing.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            have_ips = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
            not_after = getattr(existing, "not_valid_after_utc", None) or existing.not_valid_after.replace(tzinfo=datetime.timezone.utc)
            if expected_ips.issubset(have_ips) and (not_after - now).days > 30:
                fp_hex = existing.fingerprint(hashes.SHA256()).hex()
                return {
                    "cert_path": str(cert_path),
                    "key_path": str(key_path),
                    "fingerprint": _format_fingerprint(fp_hex),
                    "fingerprint_hex": fp_hex,
                }
        except Exception:
            pass  # regenerate cleanly

    key = ec.generate_private_key(ec.SECP256R1())
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Mewlith Local LAN")])
    san_entries: list[x509.GeneralName] = [x509.DNSName("localhost")]
    for ip_str in sorted(expected_ips):
        san_entries.append(x509.IPAddress(ipaddress.ip_address(ip_str)))

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    key_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)

    # Write private key with restrictive permissions (0600 on POSIX)
    fd = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key_pem)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    cert_path.write_bytes(cert_pem)

    fp_hex = cert.fingerprint(hashes.SHA256()).hex()
    return {
        "cert_path": str(cert_path),
        "key_path": str(key_path),
        "fingerprint": _format_fingerprint(fp_hex),
        "fingerprint_hex": fp_hex,
    }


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
    """One-time pairing token + code. Only hashes are stored.

    When opt-in LAN HTTPS is enabled, pairing URLs use 'https://' and embed
    '&fp=<sha256_hex>' so mobile clients can pin the local self-signed cert.
    """
    token = secrets.token_urlsafe(24)
    code = f"{secrets.randbelow(1_000_000):06d}"
    with _LOCK:
        data = _load()
        data["enabled"] = True
        data["pairing"] = {"token_hash": _hash(token), "code_hash": _hash(code),
                           "expires": time.time() + PAIR_TTL, "attempts": 0}
        _save(data)
        use_tls = bool(data.get("tls_enabled", False))

    addrs = lan_addresses()
    scheme = "http"
    fingerprint = None
    fp_query = ""
    warning: str | None = PLAIN_HTTP_WARNING
    if use_tls:
        try:
            cert_info = ensure_tls_cert(addrs)
            scheme = "https"
            fingerprint = cert_info["fingerprint"]
            fp_query = f"&fp={cert_info['fingerprint_hex']}"
            warning = None
        except Exception:
            scheme = "http"
            warning = "TLS certificate generation failed; falling back to plain HTTP on your local network."

    urls = [f"{scheme}://{ip}:{port}/pair?t={token}{fp_query}" for ip in addrs]
    return {
        "code": code,
        "urls": urls,
        "expires_in": PAIR_TTL,
        "qr_svg": qr_svg(urls[0]) if urls else None,
        "tls": scheme == "https",
        "fingerprint": fingerprint,
        "warning": warning,
    }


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
    use_tls = bool(data.get("tls_enabled", False))
    return {
        "enabled": bool(data["enabled"]),
        "tls_enabled": use_tls,
        "tls_fingerprint": tls_fingerprint() if use_tls else None,
        "warning": None if (not data["enabled"] or use_tls) else PLAIN_HTTP_WARNING,
        "addresses": lan_addresses(),
        "port": port,
        "devices": [{"id": d.get("id"), "name": d.get("name"), "created": d.get("created"),
                     "last_seen": d.get("last_seen")} for d in data["devices"] if isinstance(d, dict)],
    }
