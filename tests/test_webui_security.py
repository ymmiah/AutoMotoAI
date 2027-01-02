"""Regression & CI guard tests for F-01: strict CSP/security headers, innerHTML lint, and LAN opt-in HTTPS."""

from __future__ import annotations

import pathlib
import re
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from mewlith import lan_access, server

STATIC_DIR = pathlib.Path(__file__).resolve().parent.parent / "mewlith" / "web" / "static"


def _is_pure_static_string_expr(expr: str) -> bool:
    s = expr.strip()
    if not s:
        return False
    i, n = 0, len(s)
    expect_str = True
    while i < n:
        while i < n and s[i].isspace():
            i += 1
        if i >= n:
            break
        if s[i:i + 2] == "//":
            nl = s.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if s[i:i + 2] == "/*":
            end = s.find("*/", i + 2)
            if end == -1:
                return False
            i = end + 2
            continue
        if expect_str:
            q = s[i]
            if q not in ("'", '"', "`"):
                return False
            i += 1
            while i < n:
                ch = s[i]
                if ch == "\\":
                    i += 2
                    continue
                if q == "`" and ch == "$" and i + 1 < n and s[i + 1] == "{":
                    return False
                if ch == q:
                    i += 1
                    break
                i += 1
            else:
                return False
            expect_str = False
        else:
            if s[i] == "+":
                i += 1
                expect_str = True
            else:
                return False
    return not expect_str


def _find_stmt_end(src: str, start: int) -> int:
    i, n = start, len(src)
    dp = db = dc = 0
    in_str = None
    tpl_stack: list[int] = []
    while i < n:
        ch = src[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if in_str == "`" and ch == "$" and i + 1 < n and src[i + 1] == "{":
                tpl_stack.append(dc)
                dc += 1
                in_str = None
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            nl = src.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            end = src.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            i += 1
            continue
        if ch == "(":
            dp += 1
        elif ch == ")":
            if dp == db == dc == 0:
                return i
            dp = max(0, dp - 1)
        elif ch == "[":
            db += 1
        elif ch == "]":
            db = max(0, db - 1)
        elif ch == "{":
            dc += 1
        elif ch == "}":
            if dp == db == dc == 0:
                return i
            dc -= 1
            if tpl_stack and dc == tpl_stack[-1]:
                tpl_stack.pop()
                in_str = "`"
        elif ch == ";" and dp == db == dc == 0:
            return i
        i += 1
    return n


def test_security_headers_and_csp_on_every_response():
    client = TestClient(server.app, base_url="http://127.0.0.1")
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    for path in ("/api/health", "/api/status", "/pair", "/static/safe-html.js", "/does-not-exist-404"):
        r = client.get(path, headers=headers)
        csp = r.headers.get("content-security-policy", "")
        assert "default-src 'self'" in csp, (path, csp)
        assert "script-src 'self'" in csp, (path, csp)
        assert "frame-ancestors 'none'" in csp, (path, csp)
        assert "object-src 'none'" in csp, (path, csp)
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert r.headers.get("referrer-policy") == "no-referrer"
        assert r.headers.get("x-frame-options") == "DENY"
        assert "camera=()" in r.headers.get("permissions-policy", "")


def test_no_unsafe_dynamic_innerhtml_in_webui_js():
    """CI guard: block any new dynamic/interpolated .innerHTML assignment in non-vendor JS."""
    pattern = re.compile(r"\.innerHTML\s*=\s*(?!=)")
    violations: list[str] = []
    static_count = 0
    for p in sorted(STATIC_DIR.glob("*.js")):
        if p.name == "safe-html.js":
            continue  # vetted sanitizer fallback (runs only when DOMPurify is absent)
        src = p.read_text(encoding="utf-8")
        for m in pattern.finditer(src):
            line_start = src.rfind("\n", 0, m.start()) + 1
            if "//" in src[line_start:m.start()]:
                continue
            rhs_end = _find_stmt_end(src, m.end())
            rhs = src[m.end():rhs_end].strip()
            if _is_pure_static_string_expr(rhs):
                static_count += 1
            else:
                lineno = src.count("\n", 0, m.start()) + 1
                violations.append(f"{p.name}:{lineno}: {rhs[:80]}")
    assert violations == [], f"Unsafe dynamic innerHTML sink(s) found: {violations}"
    assert static_count <= 70  # only documented static HTML literal panel skeletons remain


def test_lan_opt_in_https_generates_cert_and_pins_fingerprint_in_qr(monkeypatch):
    """Opt-in LAN HTTPS generates a valid ECDSA cert with SANs and embeds SHA-256 fp in pairing URL."""
    monkeypatch.setattr(lan_access, "lan_addresses", lambda: ["192.168.1.42"])

    # Default: plain HTTP with explicit warning
    lan_access.set_enabled(True)
    st_http = lan_access.status(8765)
    assert st_http["tls_enabled"] is False
    assert st_http["warning"] and "plain http" in st_http["warning"].lower()
    pair_http = lan_access.new_pairing(8765)
    assert pair_http["tls"] is False
    assert pair_http["urls"][0].startswith("http://192.168.1.42:8765/pair?t=")
    assert pair_http["warning"]

    # Opt-in HTTPS: self-signed cert + SHA-256 fingerprint pinned in pairing URL
    lan_access.set_tls_enabled(True)
    cert_info = lan_access.ensure_tls_cert(["192.168.1.42"])
    assert pathlib.Path(cert_info["cert_path"]).is_file()
    assert pathlib.Path(cert_info["key_path"]).is_file()
    assert len(cert_info["fingerprint_hex"]) == 64

    # Reusing the cert when IPs haven't changed returns the exact same fingerprint
    cert_info2 = lan_access.ensure_tls_cert(["192.168.1.42"])
    assert cert_info2["fingerprint_hex"] == cert_info["fingerprint_hex"]

    pair_https = lan_access.new_pairing(8765)
    assert pair_https["tls"] is True
    assert pair_https["warning"] is None
    assert pair_https["fingerprint"] == cert_info["fingerprint"]
    parsed = urlparse(pair_https["urls"][0])
    assert parsed.scheme == "https"
    qs = parse_qs(parsed.query)
    assert qs["fp"] == [cert_info["fingerprint_hex"]]
    assert qs["t"]

    st_https = lan_access.status(8765)
    assert st_https["tls_enabled"] is True
    assert st_https["tls_fingerprint"] == cert_info["fingerprint"]
    assert st_https["warning"] is None
