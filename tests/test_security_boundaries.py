"""Security boundary tests: session-token auth, Host/DNS-rebinding, LAN HTTPS pinning, enterprise licence, and CVE hygiene."""
from __future__ import annotations

import ast
import base64
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from mewlith import enterprise_license as ent
from mewlith import lan_access, server

ROOT = Path(__file__).resolve().parents[1]
AUTH = {"X-Mewlith-Token": server.SESSION_TOKEN}


# ---------------------------------------------------------------- session token & auth boundaries

def test_protected_endpoints_require_valid_session_token_or_cookie():
    client = TestClient(server.app)
    bad_cookie_client = TestClient(server.app, cookies={"mewlith_session": "wrong-cookie"})
    for path in ("/api/forge/status", "/api/enterprise/status", "/api/lan/status", "/api/settings"):
        assert client.get(path).status_code in (401, 403)
        assert client.get(path, headers={"X-Mewlith-Token": "wrong-token"}).status_code in (401, 403)
        assert bad_cookie_client.get(path).status_code in (401, 403)
        assert client.get(path, headers=AUTH).status_code == 200

    # Valid HttpOnly session cookie is accepted on loopback
    client.cookies.set("mewlith_session", server.SESSION_TOKEN)
    assert client.get("/api/forge/status").status_code == 200


def test_local_only_endpoints_reject_lan_paired_phone_tokens(monkeypatch):
    lan_access.set_enabled(True)
    pairing = lan_access.new_pairing(8765)
    phone_tok = lan_access.pair(pairing["code"], "Test Phone")
    assert phone_tok is not None
    phone_headers = {"X-Mewlith-Token": phone_tok, "Host": "192.168.1.50:8765"}

    # Simulate a request arriving from a LAN IP (not loopback)
    client = TestClient(server.app, client=("192.168.1.44", 54321))

    # Paired phone can reach general endpoints, but local-only admin/forge/license endpoints return 403
    for local_only_path in ("/api/forge/status", "/api/lan/status"):
        r = client.get(local_only_path, headers=phone_headers)
        assert r.status_code in (401, 403), f"{local_only_path} should reject paired LAN phone, got {r.status_code}"
    r_act = client.post("/api/enterprise/activate", headers=phone_headers, json={"token": "x"})
    assert r_act.status_code in (401, 403)


# ---------------------------------------------------------------- Host / DNS-rebinding & Origin CSRF

@pytest.mark.parametrize(
    "evil_host",
    [
        "attacker.com",
        "attacker.com:8765",
        "127.0.0.1.attacker.com",
        "localhost.evil.org:8765",
        "sub.localhost",
        "evil.local:8765",
    ],
)
def test_dns_rebinding_rejects_unexpected_host_headers_with_421(evil_host):
    client = TestClient(server.app)
    r = client.get("/api/health", headers={"Host": evil_host})
    assert r.status_code == 421
    assert "Host" in r.json().get("detail", "")


@pytest.mark.parametrize("good_host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765"])
def test_loopback_host_headers_are_allowed(good_host):
    client = TestClient(server.app)
    r = client.get("/api/health", headers={"Host": good_host})
    assert r.status_code == 200


def test_private_lan_host_header_only_allowed_when_lan_enabled():
    client = TestClient(server.app)
    lan_access.set_enabled(False)
    assert client.get("/api/health", headers={"Host": "192.168.1.50:8765"}).status_code == 421

    lan_access.set_enabled(True)
    assert client.get("/api/health", headers={"Host": "192.168.1.50:8765"}).status_code == 200


def test_cross_origin_requests_refused_with_403():
    client = TestClient(server.app)
    r = client.post(
        "/api/forge/inspect",
        headers={**AUTH, "Host": "127.0.0.1:8765", "Origin": "https://evil.example"},
        json={"har": "{}"},
    )
    assert r.status_code == 403
    assert "cross-origin" in r.json().get("detail", "").lower()


# ---------------------------------------------------------------- LAN HTTPS cert & QR pinning (#237)

def test_lan_tls_cert_generation_permissions_sans_and_reuse():
    info = lan_access.ensure_tls_cert(addresses=["192.168.1.25", "10.0.0.5"])
    cert_path = Path(info["cert_path"])
    key_path = Path(info["key_path"])
    assert cert_path.is_file() and key_path.is_file()

    if os.name == "posix":
        assert (key_path.stat().st_mode & 0o777) == 0o600

    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    expected_hex = cert.fingerprint(hashes.SHA256()).hex()
    assert info["fingerprint_hex"] == expected_hex
    assert lan_access.tls_fingerprint() == info["fingerprint"]

    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    dns_names = san.get_values_for_type(x509.DNSName)
    ip_strs = {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}
    assert "localhost" in dns_names
    assert {"127.0.0.1", "::1", "192.168.1.25", "10.0.0.5"} <= ip_strs

    # Second call reuses the exact same cert without rotating fingerprint
    info2 = lan_access.ensure_tls_cert(addresses=["192.168.1.25"])
    assert info2["fingerprint_hex"] == expected_hex

    # Corrupt cert triggers clean regeneration
    cert_path.write_text("corrupt-pem", encoding="utf-8")
    info3 = lan_access.ensure_tls_cert(addresses=["192.168.1.25"])
    assert len(info3["fingerprint_hex"]) == 64
    assert info3["fingerprint_hex"] != expected_hex


def test_lan_pairing_url_pins_tls_fingerprint_when_enabled_and_warns_on_http(monkeypatch):
    monkeypatch.setattr(lan_access, "lan_addresses", lambda: ["192.168.1.25"])
    lan_access.set_enabled(True)

    # Plain HTTP fallback includes explicit warning and no fp=
    lan_access.set_tls_enabled(False)
    p_http = lan_access.new_pairing(8765)
    assert p_http["tls"] is False
    assert p_http["urls"][0].startswith("http://192.168.1.25:8765/pair?")
    assert "fp" not in parse_qs(urlparse(p_http["urls"][0]).query)
    assert p_http.get("warning")

    # Opt-in HTTPS pins 64-char SHA-256 fingerprint in QR URL and clears warning
    lan_access.set_tls_enabled(True)
    p_https = lan_access.new_pairing(8765)
    assert p_https["tls"] is True
    assert p_https["warning"] is None
    assert p_https["urls"][0].startswith("https://192.168.1.25:8765/pair?")
    qs = parse_qs(urlparse(p_https["urls"][0]).query)
    assert "fp" in qs and len(qs["fp"][0]) == 64
    expected_fp = lan_access.tls_fingerprint().replace(":", "").lower()
    assert qs["fp"][0].lower() == expected_fp


# ---------------------------------------------------------------- enterprise licence signature boundaries

def _sign_claims(claims: dict, priv: Ed25519PrivateKey) -> str:
    payload_b64 = ent.b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = priv.sign(payload_b64.encode("ascii"))
    return f"{ent.TOKEN_PREFIX}.{payload_b64}.{ent.b64url_encode(sig)}"


def _issue_sample_token(monkeypatch) -> tuple[str, dict, Ed25519PrivateKey]:
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    monkeypatch.setattr(ent, "verification_key", lambda: pub)
    now = datetime.now(timezone.utc)
    claims = {
        "v": 1,
        "lic_id": "lic-boundary-001",
        "org": "Acme Test Ltd",
        "tier": "enterprise",
        "issued_at": (now - timedelta(minutes=1)).isoformat(),
        "not_before": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(days=30)).isoformat(),
        "seats": 5,
        "entitlements": ["enterprise.audit_export"],
    }
    tok = _sign_claims(claims, priv)
    return tok, claims, priv


def test_enterprise_license_rejects_signature_and_format_attacks(monkeypatch):
    tok, claims, priv_pem = _issue_sample_token(monkeypatch)
    prefix, payload_b64, sig_b64 = tok.split(".")

    # Valid baseline passes
    verified = ent.verify_token(tok)
    assert verified.claims["lic_id"] == "lic-boundary-001"

    # 1. Tampered payload with original signature
    tampered_claims = dict(claims, seats=9999)
    tampered_b64 = base64.urlsafe_b64encode(json.dumps(tampered_claims).encode()).decode().rstrip("=")
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(f"{prefix}.{tampered_b64}.{sig_b64}")
    assert exc.value.reason == "bad_signature"

    # 2. Truncated signature (32 bytes instead of 64)
    short_sig = base64.urlsafe_b64encode(b"\x00" * 32).decode().rstrip("=")
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(f"{prefix}.{payload_b64}.{short_sig}")
    assert exc.value.reason in ("bad_signature", "malformed")

    # 3. All-zero 64-byte signature
    zero_sig = base64.urlsafe_b64encode(b"\x00" * 64).decode().rstrip("=")
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(f"{prefix}.{payload_b64}.{zero_sig}")
    assert exc.value.reason == "bad_signature"

    # 4. Signed by a different (attacker) Ed25519 keypair
    attacker_priv = Ed25519PrivateKey.generate()
    forged = _sign_claims(claims, attacker_priv)
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(forged)
    assert exc.value.reason == "bad_signature"

    # 5. Wrong prefix, extra dot segment, oversized token
    for bad_tok in (
        f"MEWLITH-ENT-2.{payload_b64}.{sig_b64}",
        f"{tok}.extra",
        f"{prefix}.{'A' * (ent.MAX_TOKEN_CHARS + 10)}.{sig_b64}",
    ):
        with pytest.raises(ent.LicenseError) as exc:
            ent.verify_token(bad_tok)
        assert exc.value.reason == "malformed"

    # 6. Schema violations signed with the real key: inverted window, bad seats, non-UTC
    bad_schema_cases = [
        dict(claims, seats=0),
        dict(claims, seats=-3),
        dict(claims, entitlements=["INVALID SPACE!!"]),
        dict(claims, expires_at="2028-01-01T00:00:00+02:00"),  # non-UTC offset
        dict(claims, not_before=claims["expires_at"], expires_at=claims["not_before"]),
    ]
    for bad_claims in bad_schema_cases:
        bad_tok = _sign_claims(bad_claims, priv_pem)
        with pytest.raises(ent.LicenseError) as exc:
            ent.verify_token(bad_tok)
        assert exc.value.reason in ("bad_schema", "expired", "not_yet_valid")


# ---------------------------------------------------------------- Pillow CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9 guards

def test_pil_imagemath_is_ast_unreachable_across_mewlith():
    """Prove PIL.ImageMath (Pillow CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9) is never imported or referenced."""
    violations: list[str] = []
    for py_file in sorted((ROOT / "mewlith").rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "imagemath" in alias.name.lower():
                        violations.append(f"{py_file}:{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = (node.module or "").lower()
                if "imagemath" in mod or any(a.name.lower() == "imagemath" for a in node.names):
                    violations.append(f"{py_file}:{node.lineno}: from {node.module} import ...")
            elif isinstance(node, ast.Attribute) and node.attr.lower() == "imagemath":
                violations.append(f"{py_file}:{node.lineno}: .{node.attr}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if "imagemath" in node.value.lower():
                    violations.append(f"{py_file}:{node.lineno}: string {node.value!r}")
    assert violations == [], f"PIL.ImageMath references found: {violations}"


def test_workflow_pip_audit_ignores_are_narrow_and_have_expiry_dates():
    """Every --ignore-vuln in GitHub workflows must be documented with a Review-by expiry date."""
    allowed_aliases = {"CVE-2026-137940", "GHSA-rr9w-vmjp-9cg9"}
    wf_dir = ROOT / ".github" / "workflows"
    found_any = False
    for wf in sorted(wf_dir.glob("*.yml")):
        lines = wf.read_text(encoding="utf-8").splitlines()
        for idx, line in enumerate(lines):
            ignores = re.findall(r"--ignore-vuln\s+([A-Za-z0-9-]+)", line)
            if not ignores:
                continue
            found_any = True
            unexpected = set(ignores) - allowed_aliases
            assert not unexpected, f"Undocumented pip-audit ignore(s) {unexpected} in {wf.name}:{idx + 1}"
            # Require a Review-by: YYYY-MM-DD comment in the 8 lines preceding the command
            context = "\n".join(lines[max(0, idx - 8):idx])
            assert re.search(r"Review-by:\s*\d{4}-\d{2}-\d{2}", context), (
                f"{wf.name}:{idx + 1} has --ignore-vuln without a 'Review-by: YYYY-MM-DD' expiry comment"
            )
    assert found_any

    # Remind immediately once Pillow ships a patched release (>13.0.0)
    import PIL
    ver_parts = tuple(int(p) for p in PIL.__version__.split(".")[:3] if p.isdigit())
    assert ver_parts <= (13, 0, 0), (
        f"Pillow {PIL.__version__} is installed (>13.0.0); verify CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9 "
        "is fixed and remove the temporary --ignore-vuln flags from ci.yml and security-guard.yml!"
    )
