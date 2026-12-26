"""Mewlith Enterprise licensing: signed Ed25519 tokens, API routes and Settings-only UI."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from mewlith import enterprise_license as ent
from mewlith import server

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mewlith" / "web" / "static"
ISSUER = ROOT / "tools" / "mewlith_license_issuer.py"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _pub_b64(key: Ed25519PrivateKey) -> str:
    return ent.b64url_encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def make_token(key: Ed25519PrivateKey, **overrides) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "v": 1, "lic_id": "lic_test_001", "org": "Example Ltd", "tier": "enterprise",
        "issued_at": _iso(now - timedelta(minutes=1)), "not_before": _iso(now - timedelta(minutes=1)),
        "expires_at": _iso(now + timedelta(days=30)), "seats": 5,
        "entitlements": ["enterprise.audit_export", "enterprise.sso"],
    }
    claims.update(overrides)
    payload = ent.b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
    sig = key.sign(payload.encode("ascii"))
    return f"MEWLITH-ENT-1.{payload}.{ent.b64url_encode(sig)}"


@pytest.fixture
def signer(monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setenv(ent.PUBLIC_KEY_ENV, _pub_b64(key))
    return key


@pytest.fixture
def client():
    return TestClient(server.app, headers={"X-Mewlith-Token": server.SESSION_TOKEN})


def run_issuer(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ISSUER), *args], capture_output=True, text=True, check=False)


# ------------------------------------------------------------------ issuer + crypto

def test_keygen_issue_verify_round_trip(tmp_path, monkeypatch):
    keys = tmp_path / "keys"
    r = run_issuer("keygen", "--out-dir", str(keys))
    assert r.returncode == 0, r.stderr
    priv = keys / "mewlith-enterprise-private.pem"
    assert priv.is_file() and (keys / "mewlith-enterprise-public.txt").is_file()
    if os.name != "nt":
        assert stat.S_IMODE(priv.stat().st_mode) == 0o600
    assert "never commit" in r.stdout.lower()
    assert run_issuer("keygen", "--out-dir", str(keys)).returncode == 2  # refuses to overwrite

    r = run_issuer("issue", "--private-key", str(priv), "--org", "Example Ltd", "--days", "90",
                   "--seats", "12", "--entitlements", "enterprise.audit_export,enterprise.sso")
    assert r.returncode == 0, r.stderr
    token = r.stdout.strip()
    assert token.startswith("MEWLITH-ENT-1.") and token.count(".") == 2

    r = run_issuer("verify", "--public-key", str(keys / "mewlith-enterprise-public.txt"), "--token", token)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["valid"] is True
    assert out["claims"]["org"] == "Example Ltd" and out["claims"]["seats"] == 12
    assert out["claims"]["entitlements"] == ["enterprise.audit_export", "enterprise.sso"]

    # machine-bound issue for another computer still self-checks
    r = run_issuer("issue", "--private-key", str(priv), "--org", "Bound Ltd", "--days", "5", "--seats", "1",
                   "--entitlements", "enterprise.sso", "--machine-id", "a" * 64)
    assert r.returncode == 0, r.stderr

    pub = (keys / "mewlith-enterprise-public.txt").read_text().strip()
    monkeypatch.setenv(ent.PUBLIC_KEY_ENV, pub)
    status = ent.activate(token)
    assert status["active"] is True and status["org"] == "Example Ltd"
    assert ent.has_entitlement("enterprise.audit_export") is True
    assert ent.has_entitlement("enterprise.policy_lock") is False


def test_tampered_payload_rejected(signer):
    token = make_token(signer)
    prefix, payload, sig = token.split(".")
    claims = json.loads(ent.b64url_decode(payload))
    claims["seats"] = 9999
    forged = ent.b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(f"{prefix}.{forged}.{sig}")
    assert exc.value.reason == "bad_signature"


def test_invalid_signature_and_wrong_key_rejected(signer):
    token = make_token(Ed25519PrivateKey.generate())  # signed by some other key
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(token)
    assert exc.value.reason == "bad_signature"
    good = make_token(signer)
    prefix, payload, sig = good.split(".")
    raw = bytearray(ent.b64url_decode(sig))
    raw[0] ^= 0xFF
    with pytest.raises(ent.LicenseError):
        ent.verify_token(f"{prefix}.{payload}.{ent.b64url_encode(bytes(raw))}")
    for bad in ("", "hello", "MEWLITH-ENT-1.abc", f"{prefix}.{payload}.", f"OTHER.{payload}.{sig}"):
        with pytest.raises(ent.LicenseError):
            ent.verify_token(bad)


def test_expired_token_rejected(signer):
    now = datetime.now(timezone.utc)
    token = make_token(signer, issued_at=_iso(now - timedelta(days=10)), not_before=_iso(now - timedelta(days=10)),
                       expires_at=_iso(now - timedelta(days=1)))
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(token)
    assert exc.value.reason == "expired"


def test_future_not_before_rejected(signer):
    now = datetime.now(timezone.utc)
    token = make_token(signer, not_before=_iso(now + timedelta(days=2)), expires_at=_iso(now + timedelta(days=30)))
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(token)
    assert exc.value.reason == "not_yet_valid"


def test_schema_violations_rejected(signer):
    for bad in ({"v": 2}, {"tier": "pro"}, {"seats": 0}, {"seats": True}, {"entitlements": "enterprise.sso"},
                {"org": ""}, {"expires_at": "2030-01-01T00:00:00"}, {"extra": 1}):
        with pytest.raises(ent.LicenseError) as exc:
            ent.verify_token(make_token(signer, **bad))
        assert exc.value.reason == "bad_schema", bad


def test_machine_bound_token(signer):
    mine = ent.machine_fingerprint()
    assert len(mine) == 64 and mine == ent.machine_fingerprint()
    assert ent.verify_token(make_token(signer, machine_fingerprint=mine)).claims["machine_fingerprint"] == mine
    other = "0" * 64 if mine != "0" * 64 else "1" * 64
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(make_token(signer, machine_fingerprint=other))
    assert exc.value.reason == "wrong_machine"
    assert ent.verify_token(make_token(signer)).claims.get("machine_fingerprint") is None


def test_revoked_license_rejected(signer, monkeypatch):
    token = make_token(signer, lic_id="lic_revoked_1")
    assert ent.verify_token(token)
    monkeypatch.setattr(ent, "REVOKED_LICENSE_IDS", frozenset({"lic_revoked_1"}))
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(token)
    assert exc.value.reason == "revoked"
    with pytest.raises(ent.LicenseError):
        ent.activate(token)


def test_no_bypass_and_override_only_changes_trusted_key(signer, monkeypatch):
    token = make_token(signer)
    for flag in ("MEWLITH_ENTERPRISE_BYPASS", "MEWLITH_ENTERPRISE_UNLOCK", "MEWLITH_LICENSE_BYPASS"):
        monkeypatch.setenv(flag, "1")
    assert ent.license_status()["active"] is False
    monkeypatch.setenv(ent.PUBLIC_KEY_ENV, _pub_b64(Ed25519PrivateKey.generate()))
    with pytest.raises(ent.LicenseError):
        ent.verify_token(token)
    monkeypatch.setenv(ent.PUBLIC_KEY_ENV, "not-a-key")
    with pytest.raises(ent.LicenseError) as exc:
        ent.verify_token(token)
    assert exc.value.reason == "bad_public_key"
    assert len(ent.b64url_decode(ent.EMBEDDED_PUBLIC_KEY)) == 32


def test_no_private_key_in_repo():
    for path in [ROOT / "mewlith" / "enterprise_license.py", ISSUER]:
        assert "PRIVATE KEY-----" not in path.read_text(encoding="utf-8")
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=False).stdout
    assert "mewlith-enterprise-private" not in tracked


# ------------------------------------------------------------------ state + storage

def test_unactivated_state(signer):
    status = ent.license_status()
    assert status["active"] is False and status["entitlements"] == []
    assert ent.has_entitlement("enterprise.audit_export") is False
    with pytest.raises(ent.EntitlementRequired) as exc:
        ent.require_entitlement("enterprise.audit_export")
    assert exc.value.status_code == 403
    assert exc.value.detail()["error"] == "enterprise_entitlement_required"


def test_activation_stores_token_privately_and_rechecks_every_time(signer):
    token = make_token(signer)
    assert ent.activate(token)["active"] is True
    path = ent.license_path()
    assert path.read_text(encoding="utf-8").strip() == token
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    ent.require_entitlement("enterprise.sso")
    prefix, payload, sig = token.split(".")
    claims = json.loads(ent.b64url_decode(payload))
    claims["entitlements"].append("enterprise.policy_lock")
    forged = ent.b64url_encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode())
    path.write_text(f"{prefix}.{forged}.{sig}\n", encoding="utf-8")
    status = ent.license_status()
    assert status["active"] is False and status["reason"] == "bad_signature"
    assert ent.has_entitlement("enterprise.policy_lock") is False
    path.write_text(json.dumps({"active": True, "entitlements": ["enterprise.sso"]}), encoding="utf-8")
    assert ent.license_status()["active"] is False
    assert ent.deactivate()["active"] is False and not path.exists()


def test_mask_never_shows_token(signer):
    token = make_token(signer)
    masked = ent.mask_token(token)
    assert token.split(".")[1] not in masked and token.split(".")[2] not in masked


def test_existing_features_not_gated():
    """No existing Mewlith route or feature calls require_entitlement yet."""
    hits = []
    for path in (ROOT / "mewlith").rglob("*.py"):
        if path.name == "enterprise_license.py":
            continue
        if "require_entitlement(" in path.read_text(encoding="utf-8", errors="ignore"):
            hits.append(str(path.relative_to(ROOT)))
    assert hits == []


# ------------------------------------------------------------------ API

def test_api_requires_auth():
    anon = TestClient(server.app)
    assert anon.get("/api/enterprise/status").status_code in (401, 403)
    assert anon.post("/api/enterprise/activate", json={"token": "x"}).status_code in (401, 403)


def test_api_activate_status_deactivate(signer, client):
    r = client.get("/api/enterprise/status")
    assert r.status_code == 200 and r.json()["active"] is False
    m = client.get("/api/enterprise/machine-id")
    assert m.status_code == 200 and m.json()["machine_fingerprint"] == ent.machine_fingerprint()

    token = make_token(signer)
    r = client.post("/api/enterprise/activate", json={"token": token})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["active"] is True and body["org"] == "Example Ltd" and body["seats"] == 5
    assert body["entitlements"] == ["enterprise.audit_export", "enterprise.sso"]
    assert token not in r.text and "token" not in body

    r = client.get("/api/enterprise/status")
    assert r.json()["active"] is True and token not in r.text

    r = client.post("/api/enterprise/deactivate", json={})
    assert r.status_code == 200 and r.json()["active"] is False
    assert client.get("/api/enterprise/status").json()["active"] is False


def test_api_activate_rejects_invalid_with_reason(signer, client):
    now = datetime.now(timezone.utc)
    mine = ent.machine_fingerprint()
    cases = {
        "expired": make_token(signer, issued_at=_iso(now - timedelta(days=9)), not_before=_iso(now - timedelta(days=9)),
                              expires_at=_iso(now - timedelta(days=2))),
        "bad_signature": make_token(Ed25519PrivateKey.generate()),
        "wrong_machine": make_token(signer, machine_fingerprint="f" * 64 if mine != "f" * 64 else "e" * 64),
        "malformed": "not-a-licence",
    }
    for reason, token in cases.items():
        r = client.post("/api/enterprise/activate", json={"token": token})
        assert r.status_code == 400, (reason, r.text)
        assert r.json()["reason"] == reason
        assert r.json()["active"] is False
    assert not ent.license_path().exists()


def test_api_machine_bound_activation(signer, client):
    token = make_token(signer, machine_fingerprint=ent.machine_fingerprint())
    r = client.post("/api/enterprise/activate", json={"token": token})
    assert r.status_code == 200 and r.json()["machine_bound"] is True



# ------------------------------------------------------------------ UI

def test_zero_enterprise_ui_outside_settings_when_unactivated():
    index = (ROOT / "mewlith" / "web" / "index.html").read_text(encoding="utf-8")
    assert "enterprise" not in index.lower()
    for js in STATIC.glob("*.js"):
        if js.name in ("app-settings.js", "app-settings-enterprise.js", "app.js"):
            continue
        text = js.read_text(encoding="utf-8").lower()
        for marker in ("enterprise licence", "enterprise license", "/api/enterprise", "enterprise-", "mewlithenterprise"):
            assert marker not in text, (js.name, marker)
    settings = (STATIC / "app-settings.js").read_text(encoding="utf-8")
    assert "enterpriseSection(ctx)" in settings
    nav = settings[settings.index("set-nav"):settings.index("set-main")]
    assert "nterprise" not in nav
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "window.mewlithEnterpriseHas = mewlithEnterpriseHas" in app


def test_settings_enterprise_section_is_flat_and_has_copy_buttons():
    js = (STATIC / "app-settings-enterprise.js").read_text(encoding="utf-8")
    for needle in ("Enterprise Licence", "Activate", "Deactivate", "Copy", "https://ymmiah.com",
                   "mwCopyBtn", "/api/enterprise/activate", "/api/enterprise/deactivate",
                   "/api/enterprise/machine-id", "export function mewlithEnterpriseHas"):
        assert needle in js, needle
    assert "innerHTML" not in js and "gradient" not in js
    assert "clipboard" not in js
