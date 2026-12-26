"""Mewlith Enterprise licensing: offline-verifiable Ed25519 signed licence tokens.

Token format
------------
``MEWLITH-ENT-1.<base64url(payload JSON)>.<base64url(Ed25519 signature)>``

The signature covers the ASCII bytes of the base64url payload segment exactly as
it appears in the token, so any change to the payload breaks verification.

Security model
--------------
* Only the **public** verification key ships in the app (``EMBEDDED_PUBLIC_KEY``).
  The private signing key stays with Yasin and is never committed or bundled.
* Every status / entitlement check re-reads the stored token and re-verifies the
  Ed25519 signature and all claims. No cached "active" flag or editable JSON
  status is ever trusted.
* There is no bypass flag and no unsigned licence path. An environment override
  of the public key (``MEWLITH_ENTERPRISE_PUBLIC_KEY``) only swaps which public
  key is trusted (for deployments and tests); it can never skip verification.
* The stored token lives in Mewlith's data folder with ``0o600`` permissions and
  is never logged or returned by the API (diagnostics get a masked form).

Nothing in the free / AGPL Mewlith feature set is gated by this module. The
``ENTITLEMENT_CATALOG`` lists enterprise capability IDs that are ready to be
attached to features once Yasin decides which ones need an Enterprise licence.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import platform
import re
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from mewlith import config

log = logging.getLogger(__name__)

TOKEN_PREFIX = "MEWLITH-ENT-1"
TOKEN_VERSION = 1
TIER = "enterprise"
MAX_TOKEN_CHARS = 8192
LICENSE_FILENAME = "enterprise-license.token"
PUBLIC_KEY_ENV = "MEWLITH_ENTERPRISE_PUBLIC_KEY"
COMMERCIAL_URL = "https://ymmiah.com"

#: Production Ed25519 public verification key (raw 32 bytes, base64url, no padding).
#: The matching private key is kept offline by Yasin and is NOT in this repository.
EMBEDDED_PUBLIC_KEY = "kqKsUFqlP7I0XrM59aN700Rk5jK4nsa4o3zRW-QnTAg"

#: Licence IDs revoked by a Mewlith release. A revoked licence is rejected even if
#: its signature and dates are valid.
REVOKED_LICENSE_IDS: frozenset[str] = frozenset()

#: Enterprise capabilities ready to be gated later. Listing an ID here does NOT
#: lock anything today: a feature is only enterprise-only once code calls
#: ``require_entitlement("<id>")`` for it. Yasin decides which ones to attach.
ENTITLEMENT_CATALOG: dict[str, str] = {
    "enterprise.policy_lock": "Organisation-managed policy lock (admin-enforced approval and tool policy).",
    "enterprise.audit_export": "Exportable audit trail of agent actions and approvals.",
    "enterprise.sso": "Single sign-on for organisation accounts.",
    "enterprise.team_connectors": "Shared team connectors and workspace presets.",
    "enterprise.priority_routing": "Priority provider routing profile for organisation deployments.",
}

_REQUIRED_CLAIMS = ("v", "lic_id", "org", "tier", "issued_at", "not_before", "expires_at", "seats", "entitlements")
_OPTIONAL_CLAIMS = ("machine_fingerprint",)
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_LIC_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_FEATURE_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_CLOCK_SKEW = timedelta(minutes=5)
_LOCK = threading.Lock()


class LicenseError(Exception):
    """A licence token failed verification. ``reason`` is a short machine code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message


class EntitlementRequired(Exception):
    """Raised by :func:`require_entitlement` when an enterprise feature is locked."""

    status_code = 403

    def __init__(self, feature_id: str) -> None:
        super().__init__(f"Enterprise entitlement required: {feature_id}")
        self.feature_id = feature_id

    def detail(self) -> dict[str, Any]:
        return {"error": "enterprise_entitlement_required", "feature": self.feature_id,
                "message": "This feature needs an active Mewlith Enterprise licence that includes it. "
                           "Activate one in Settings > Enterprise Licence.",
                "commercial_url": COMMERCIAL_URL}


# ---------------------------------------------------------------- encoding helpers

def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def b64url_decode(text: str) -> bytes:
    if not text or not _B64URL_RE.match(text):
        raise ValueError("not base64url")
    pad = "=" * (-len(text) % 4)
    out = base64.urlsafe_b64decode(text + pad)
    if b64url_encode(out) != text:  # reject non-canonical encodings
        raise ValueError("non-canonical base64url")
    return out


def mask_token(token: str | None) -> str:
    """Safe-to-show form of a token for diagnostics: prefix and a short digest only."""
    if not token:
        return "-"
    digest = hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()[:8]
    return f"{TOKEN_PREFIX}.****.{digest}"


# ---------------------------------------------------------------- keys

def parse_public_key(value: str | bytes) -> Ed25519PublicKey:
    """Accept a raw base64url key, raw 32 bytes, or a PEM SubjectPublicKeyInfo."""
    if isinstance(value, bytes) and value.lstrip().startswith(b"-----BEGIN"):
        value = value.decode("ascii", "replace")
    if isinstance(value, str) and "-----BEGIN" in value:
        from cryptography.hazmat.primitives import serialization

        key = serialization.load_pem_public_key(value.encode("ascii"))
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("public key is not Ed25519")
        return key
    raw = value if isinstance(value, bytes) else b64url_decode(value.strip())
    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def verification_key() -> Ed25519PublicKey:
    """The trusted public key: the embedded one, or a trusted deployment override.

    The override is read with ``config.env_trusted`` so a repository's ``.env``
    cannot swap the key. A malformed override fails closed (nothing verifies).
    """
    override = config.env_trusted(PUBLIC_KEY_ENV)
    source = override.strip() if override else EMBEDDED_PUBLIC_KEY
    try:
        return parse_public_key(source)
    except Exception as exc:  # any malformed key fails closed
        raise LicenseError("bad_public_key", "The Enterprise verification key is not configured correctly.") from exc


# ---------------------------------------------------------------- machine fingerprint

def _machine_identifier() -> str | None:
    try:
        if sys.platform == "win32":
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)) as key:
                value, _ = winreg.QueryValueEx(key, "MachineGuid")
                if str(value).strip():
                    return "win:" + str(value).strip().lower()
        elif sys.platform == "darwin":
            out = subprocess.run(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                                 capture_output=True, text=True, timeout=5, check=False).stdout
            m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
            if m:
                return "mac:" + m.group(1).strip().lower()
        else:
            for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                try:
                    value = Path(p).read_text(encoding="utf-8").strip()
                except OSError:
                    continue
                if value:
                    return "linux:" + value.lower()
    except (OSError, ValueError, subprocess.SubprocessError):  # pragma: no cover - platform failures fall through
        return None
    return None


def _fallback_identifier() -> str:
    """Per-install random ID, used only when the OS exposes no stable machine ID."""
    from mewlith import home

    path = home.base() / "enterprise-machine-id"
    try:
        value = path.read_text(encoding="utf-8").strip()
        if value:
            return "install:" + value
    except OSError:
        pass
    import secrets

    value = secrets.token_hex(16)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(value)
    return "install:" + value


def machine_fingerprint() -> str:
    """Stable SHA-256 hex fingerprint of this computer (Windows, macOS, Linux)."""
    ident = _machine_identifier() or _fallback_identifier()
    node = platform.node().strip().lower() if ident.startswith("install:") else ""
    return hashlib.sha256(f"mewlith-enterprise-machine-v1|{ident}|{node}".encode()).hexdigest()


# ---------------------------------------------------------------- verification

@dataclass(frozen=True)
class VerifiedLicense:
    claims: dict[str, Any]
    token: str


def _parse_time(claims: dict[str, Any], name: str) -> datetime:
    value = claims.get(name)
    if not isinstance(value, str) or len(value) > 40:
        raise LicenseError("bad_schema", f"Licence field {name} must be an ISO-8601 UTC time.")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise LicenseError("bad_schema", f"Licence field {name} is not a valid ISO-8601 time.") from None
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise LicenseError("bad_schema", f"Licence field {name} must be in UTC.")
    return dt


def split_token(token: str) -> tuple[str, bytes]:
    if not isinstance(token, str):
        raise LicenseError("malformed", "Licence key must be text.")
    token = token.strip()
    if not token:
        raise LicenseError("malformed", "Paste the Enterprise licence key first.")
    if len(token) > MAX_TOKEN_CHARS:
        raise LicenseError("malformed", "Licence key is too long.")
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise LicenseError("malformed", "Licence key format is not recognised (expected MEWLITH-ENT-1...).")
    try:
        sig = b64url_decode(parts[2])
    except ValueError:
        raise LicenseError("malformed", "Licence key signature is not valid base64url.") from None
    if len(sig) != 64:
        raise LicenseError("malformed", "Licence key signature has the wrong length.")
    return parts[1], sig


def verify_token(token: str, *, public_key: Ed25519PublicKey | None = None,
                 now: datetime | None = None, fingerprint: str | None = None,
                 revoked: frozenset[str] | None = None) -> VerifiedLicense:
    """Fully verify a token: signature first, then schema, dates, machine and revocation."""
    payload_b64, sig = split_token(token)
    token = token.strip()
    key = public_key or verification_key()
    try:
        key.verify(sig, payload_b64.encode("ascii"))
    except (InvalidSignature, UnicodeEncodeError):
        raise LicenseError("bad_signature", "Licence key signature is invalid or the key was changed.") from None
    try:
        claims = json.loads(b64url_decode(payload_b64).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise LicenseError("malformed", "Licence key payload could not be read.") from None
    if not isinstance(claims, dict):
        raise LicenseError("bad_schema", "Licence key payload must be an object.")
    missing = [c for c in _REQUIRED_CLAIMS if c not in claims]
    if missing:
        raise LicenseError("bad_schema", "Licence key is missing: " + ", ".join(missing) + ".")
    unknown = set(claims) - set(_REQUIRED_CLAIMS) - set(_OPTIONAL_CLAIMS)
    if unknown:
        raise LicenseError("bad_schema", "Licence key has unknown fields.")
    if claims["v"] != TOKEN_VERSION or isinstance(claims["v"], bool):
        raise LicenseError("bad_schema", "Unsupported licence version.")
    if not isinstance(claims["lic_id"], str) or not _LIC_ID_RE.match(claims["lic_id"]):
        raise LicenseError("bad_schema", "Licence ID is invalid.")
    if not isinstance(claims["org"], str) or not claims["org"].strip() or len(claims["org"]) > 200:
        raise LicenseError("bad_schema", "Organisation name is invalid.")
    if claims["tier"] != TIER:
        raise LicenseError("bad_schema", "Licence tier is not enterprise.")
    seats = claims["seats"]
    if isinstance(seats, bool) or not isinstance(seats, int) or seats < 1 or seats > 1_000_000:
        raise LicenseError("bad_schema", "Seat count must be a whole number of at least 1.")
    ents = claims["entitlements"]
    if not isinstance(ents, list) or len(ents) > 256 or not all(
            isinstance(e, str) and _FEATURE_RE.match(e) for e in ents):
        raise LicenseError("bad_schema", "Entitlements must be a list of feature IDs.")
    issued = _parse_time(claims, "issued_at")
    not_before = _parse_time(claims, "not_before")
    expires = _parse_time(claims, "expires_at")
    if expires <= not_before or issued > expires:
        raise LicenseError("bad_schema", "Licence dates are inconsistent.")
    now = now or datetime.now(timezone.utc)
    if now + _CLOCK_SKEW < not_before:
        raise LicenseError("not_yet_valid", "This Enterprise licence is not valid yet.")
    if now >= expires:
        raise LicenseError("expired", "This Enterprise licence has expired.")
    bound = claims.get("machine_fingerprint")
    if bound is not None:
        if not isinstance(bound, str) or not _HEX64_RE.match(bound):
            raise LicenseError("bad_schema", "Machine fingerprint in the licence is invalid.")
        local = fingerprint or machine_fingerprint()
        if not hmac.compare_digest(bound, local):
            raise LicenseError("wrong_machine", "This Enterprise licence is bound to a different computer.")
    if claims["lic_id"] in (REVOKED_LICENSE_IDS if revoked is None else revoked):
        raise LicenseError("revoked", "This Enterprise licence has been revoked.")
    return VerifiedLicense(claims=claims, token=token)


# ---------------------------------------------------------------- storage

def license_path() -> Path:
    from mewlith import home

    return home.base() / LICENSE_FILENAME


def _read_stored_token() -> str | None:
    path = license_path()
    try:
        if path.is_symlink() or not path.is_file():
            return None
        if path.stat().st_size > MAX_TOKEN_CHARS:
            return None
        return path.read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def _write_stored_token(token: str) -> None:
    path = license_path()
    tmp = path.with_name(path.name + ".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(tmp), flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token.strip() + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    try:
        os.chmod(tmp, 0o600)
    except OSError:  # pragma: no cover - Windows uses the profile ACL
        pass
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover
        pass


# ---------------------------------------------------------------- public API

def _inactive(reason: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"active": False, "entitlements": []}
    if reason:
        out["reason"] = reason
    return out


def license_status() -> dict[str, Any]:
    """Current Enterprise status. Re-verifies the stored signed token on every call."""
    token = _read_stored_token()
    if token is None:
        return _inactive("not_activated")
    try:
        lic = verify_token(token)
    except LicenseError as exc:
        log.info("Stored Enterprise licence is not valid (%s, %s)", exc.reason, mask_token(token))
        return _inactive(exc.reason)
    c = lic.claims
    return {"active": True, "lic_id": c["lic_id"], "org": c["org"], "tier": c["tier"],
            "issued_at": c["issued_at"], "expires_at": c["expires_at"], "seats": c["seats"],
            "entitlements": sorted(set(c["entitlements"])),
            "machine_bound": c.get("machine_fingerprint") is not None}


def activate(token: str) -> dict[str, Any]:
    """Verify ``token`` and store it only if it is fully valid. Raises :class:`LicenseError`."""
    if not isinstance(token, str):
        raise LicenseError("malformed", "Licence key must be text.")
    lic = verify_token(token)
    with _LOCK:
        _write_stored_token(lic.token)
    log.info("Enterprise licence activated (%s)", mask_token(lic.token))
    return license_status()


def deactivate() -> dict[str, Any]:
    with _LOCK:
        try:
            license_path().unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise LicenseError("storage_error", f"Could not remove the stored licence: {exc.strerror}") from None
    return license_status()


def has_entitlement(feature_id: str) -> bool:
    """True only when a freshly verified active licence lists ``feature_id``."""
    if not isinstance(feature_id, str) or not feature_id:
        return False
    status = license_status()
    return bool(status["active"]) and feature_id in status["entitlements"]


def require_entitlement(feature_id: str) -> None:
    """Raise :class:`EntitlementRequired` (HTTP 403 shape) unless the feature is unlocked."""
    if not has_entitlement(feature_id):
        raise EntitlementRequired(feature_id)
