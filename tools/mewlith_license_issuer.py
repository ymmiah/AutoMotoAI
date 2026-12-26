#!/usr/bin/env python3
"""Private Mewlith Enterprise licence issuer (run locally by Yasin only).

    python tools/mewlith_license_issuer.py keygen --out-dir ~/mewlith-licence-keys
    python tools/mewlith_license_issuer.py issue --private-key ~/mewlith-licence-keys/mewlith-enterprise-private.pem \
        --org "Example Ltd" --days 365 --seats 10 --entitlements enterprise.audit_export [--machine-id <fingerprint>]
    python tools/mewlith_license_issuer.py verify --public-key ~/mewlith-licence-keys/mewlith-enterprise-public.txt --token MEWLITH-ENT-1...

Keep the private key offline. Never commit it, upload it, or ship it in the app.
This tool is not imported by Mewlith and is not part of the installed package.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from mewlith import enterprise_license as ent

PRIVATE_NAME = "mewlith-enterprise-private.pem"
PUBLIC_PEM_NAME = "mewlith-enterprise-public.pem"
PUBLIC_TXT_NAME = "mewlith-enterprise-public.txt"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover
        pass


def cmd_keygen(args: argparse.Namespace) -> int:
    out = Path(args.out_dir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    priv_path = out / PRIVATE_NAME
    if priv_path.exists() and not args.force:
        print(f"Refusing to overwrite existing private key {priv_path} (use --force).", file=sys.stderr)
        return 2
    if priv_path.exists():
        priv_path.unlink()
    key = Ed25519PrivateKey.generate()
    if args.password_env:
        password = os.environ.get(args.password_env, "")
        if not password:
            print(f"Environment variable {args.password_env} is empty.", file=sys.stderr)
            return 2
        enc: serialization.KeySerializationEncryption = serialization.BestAvailableEncryption(password.encode())
    else:
        enc = serialization.NoEncryption()
    _write_private(priv_path, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, enc))
    pub = key.public_key()
    (out / PUBLIC_PEM_NAME).write_bytes(pub.public_bytes(serialization.Encoding.PEM,
                                                         serialization.PublicFormat.SubjectPublicKeyInfo))
    raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    (out / PUBLIC_TXT_NAME).write_text(ent.b64url_encode(raw) + "\n", encoding="ascii")
    print(f"Private key: {priv_path} (permissions 0600)")
    print(f"Public key:  {out / PUBLIC_TXT_NAME}")
    print(f"Public key (base64url): {ent.b64url_encode(raw)}")
    print("WARNING: never commit, share or ship the private key. Keep an offline backup.")
    return 0


def load_private_key(path: Path, password_env: str | None) -> Ed25519PrivateKey:
    data = path.expanduser().read_bytes()
    password = os.environ.get(password_env, "").encode() if password_env else None
    key = serialization.load_pem_private_key(data, password=password or None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SystemExit("The private key is not an Ed25519 key.")
    return key


def sign_claims(private_key: Ed25519PrivateKey, claims: dict) -> str:
    payload = json.dumps(claims, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8")
    payload_b64 = ent.b64url_encode(payload)
    sig = private_key.sign(payload_b64.encode("ascii"))
    return f"{ent.TOKEN_PREFIX}.{payload_b64}.{ent.b64url_encode(sig)}"


def cmd_issue(args: argparse.Namespace) -> int:
    key = load_private_key(Path(args.private_key), args.password_env)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if args.days < 1:
        print("--days must be at least 1", file=sys.stderr)
        return 2
    if args.seats < 1:
        print("--seats must be at least 1", file=sys.stderr)
        return 2
    not_before = now
    if args.not_before:
        not_before = datetime.fromisoformat(args.not_before)
        if not_before.tzinfo is None:
            not_before = not_before.replace(tzinfo=timezone.utc)
    ents = sorted({e.strip() for e in (args.entitlements or "").split(",") if e.strip()})
    claims = {
        "v": 1,
        "lic_id": args.lic_id or ("lic_" + uuid.uuid4().hex),
        "org": args.org,
        "tier": "enterprise",
        "issued_at": _iso(now),
        "not_before": _iso(not_before),
        "expires_at": _iso(not_before + timedelta(days=args.days)),
        "seats": args.seats,
        "entitlements": ents,
    }
    if args.machine_id:
        claims["machine_fingerprint"] = args.machine_id.strip().lower()
    token = sign_claims(key, claims)
    try:
        ent.verify_token(token, public_key=key.public_key(), now=max(now, not_before),
                        fingerprint=claims.get("machine_fingerprint"))
    except ent.LicenseError as exc:
        print(f"Issued token failed self-check: {exc.message}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).expanduser().write_text(token + "\n", encoding="ascii")
        print(f"Licence written to {args.out} (id {claims['lic_id']})", file=sys.stderr)
    else:
        print(token)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    pub_text = Path(args.public_key).expanduser().read_text(encoding="utf-8") if args.public_key else ent.EMBEDDED_PUBLIC_KEY
    token = args.token or (Path(args.token_file).expanduser().read_text(encoding="utf-8") if args.token_file else "")
    try:
        pub = ent.parse_public_key(pub_text.strip() if "-----BEGIN" not in pub_text else pub_text)
        lic = ent.verify_token(token, public_key=pub)
    except ent.LicenseError as exc:
        print(json.dumps({"valid": False, "reason": exc.reason, "message": exc.message}, indent=2))
        return 1
    except (ValueError, OSError) as exc:
        print(json.dumps({"valid": False, "reason": "bad_public_key", "message": str(exc)}, indent=2))
        return 1
    print(json.dumps({"valid": True, "claims": lic.claims}, indent=2, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Private Mewlith Enterprise licence issuer.")
    sub = p.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("keygen", help="Generate an Ed25519 keypair")
    k.add_argument("--out-dir", required=True)
    k.add_argument("--force", action="store_true", help="Replace an existing private key in --out-dir")
    k.add_argument("--password-env", help="Encrypt the private key with the password in this environment variable")
    k.set_defaults(func=cmd_keygen)

    i = sub.add_parser("issue", help="Mint a signed MEWLITH-ENT-1 licence token")
    i.add_argument("--private-key", required=True)
    i.add_argument("--password-env", help="Environment variable holding the private key password")
    i.add_argument("--org", required=True)
    i.add_argument("--days", type=int, default=365)
    i.add_argument("--seats", type=int, default=1)
    i.add_argument("--entitlements", default="", help="Comma-separated feature IDs")
    i.add_argument("--machine-id", help="Machine fingerprint from Settings > Enterprise Licence > Copy Machine ID")
    i.add_argument("--not-before", help="ISO-8601 start time (default: now)")
    i.add_argument("--lic-id", help="Licence ID (default: random)")
    i.add_argument("--out", help="Write the token to this file instead of stdout")
    i.set_defaults(func=cmd_issue)

    v = sub.add_parser("verify", help="Verify a token and print its claims")
    v.add_argument("--public-key", help="Public key file (base64url or PEM). Default: the key embedded in Mewlith")
    v.add_argument("--token")
    v.add_argument("--token-file")
    v.set_defaults(func=cmd_verify)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
