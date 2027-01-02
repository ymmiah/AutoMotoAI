"""Mewlith API Forge: turn a browser network capture (.har) into a typed API client and a Mewlith Skill.

Mewlith API Forge is Mewlith's own built-in website-to-API tool. It reads a standard HTTP
Archive (.har) file saved from Chrome, Edge, Firefox or Safari DevTools (or from MewPaw),
finds the JSON / REST / GraphQL endpoints the page really calls, infers their parameters
and request/response shapes, and writes clean typed Python and TypeScript clients plus a
reusable Mewlith Skill.

Security (P0): every credential in the capture - Authorization, Cookie, Set-Cookie, API-key
and CSRF headers, bearer / JWT tokens, session ids and sensitive query or body fields - is
removed *before* anything is summarised, displayed, saved or handed to an AI model.
Generated clients read credentials from environment variables such as ``API_FORGE_TOKEN``;
captured values are never written into generated code.

The core uses the Python standard library only, on Windows, macOS and Linux. Live browser
capture is optional and uses Playwright only when it is installed.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import keyword
import re
from collections import Counter, OrderedDict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

MAX_HAR_CHARS = 60 * 1024 * 1024
MAX_ENTRIES = 20000
MAX_BODY_CHARS = 2_000_000
MAX_ENDPOINTS = 300
REDACTED = "[redacted]"

PLAYWRIGHT_INSTALL = "python -m pip install playwright && python -m playwright install chromium"
MANUAL_HAR_STEPS = [
    "Open the website in Chrome, Edge, Firefox or Safari.",
    "Press F12 (macOS: Cmd+Option+I) to open DevTools, then open the Network tab.",
    "Tick 'Preserve log' (Safari: keep recording on) and reload or use the page so its data loads.",
    "Chrome/Edge: click the Export HAR (download) icon, or right-click a request and choose 'Save all as HAR'.",
    "Firefox: click the gear icon in the Network tab and choose 'Save All As HAR'.",
    "Safari: click 'Export' at the top right of the Web Inspector.",
    "Come back here, choose the saved .har file (or paste its contents) and press Inspect.",
]


class ForgeError(ValueError):
    """The capture could not be read or used. The message is safe to show to the user."""


# --------------------------------------------------------------------------- secrets

_SENSITIVE_HEADERS = {
    "authorization", "proxy-authorization", "cookie", "set-cookie", "x-api-key", "api-key", "apikey",
    "x-auth-token", "x-access-token", "x-csrf-token", "x-xsrf-token", "csrf-token", "xsrf-token",
    "x-session-id", "x-session-token", "x-amz-security-token", "x-goog-api-key", "authentication",
    "x-shopify-access-token",
}
_SENSITIVE_NAME_RE = re.compile(
    r"(?:^|[\_\-.])(?:api[\_\-]?key|apikey|access[\_\-]?token|refresh[\_\-]?token|id[\_\-]?token|auth[\_\-]?token|"
    r"token|secret|client[\_\-]?secret|password|passwd|pwd|session|sessionid|session[\_\-]?id|sid|jwt|"
    r"csrf|xsrf|signature|sig|auth|authorization|credential|private[\_\-]?key|key)(?:$|[\_\-.])",
    re.IGNORECASE,
)
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\.[A-Za-z0-9_\-]{5,}\b")
_BEARER_RE = re.compile(r"\b(Bearer|Basic|Token|ApiKey)\s+[A-Za-z0-9._~+/=\-]{8,}", re.IGNORECASE)
_URL_USERINFO_RE = re.compile(r"(https?://)([^/\s:@]+:[^/\s@]+)@")
_KEYLIKE_RE = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}|"
    r"xox[abposr]-[A-Za-z0-9\-]{10,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{30,}|hf_[A-Za-z0-9]{30,})\b"
)


def is_sensitive_name(name: str) -> bool:
    """True for a header, cookie, query or body field name that usually carries a credential."""
    n = str(name or "").strip().lower()
    return n in _SENSITIVE_HEADERS or bool(_SENSITIVE_NAME_RE.search(n))


def env_name_for(name: str) -> str:
    """Environment variable a generated client reads this credential from."""
    n = str(name or "").lower()
    if "cookie" in n or n in ("session", "sessionid", "session_id", "sid"):
        return "API_FORGE_COOKIE"
    if "csrf" in n or "xsrf" in n:
        return "API_FORGE_CSRF_TOKEN"
    if "key" in n:
        return "API_FORGE_API_KEY"
    return "API_FORGE_TOKEN"


def scrub_text(text: str) -> str:
    """Remove token-shaped values (JWTs, bearer/basic credentials, URL userinfo, well-known key formats) from text."""
    if not text:
        return text
    text = _URL_USERINFO_RE.sub(r"\1", text)
    text = _JWT_RE.sub(REDACTED, text)
    text = _BEARER_RE.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
    return _KEYLIKE_RE.sub(REDACTED, text)


def _looks_secret_value(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    return bool(_JWT_RE.search(value) or _BEARER_RE.search(value) or _KEYLIKE_RE.search(value) or _URL_USERINFO_RE.search(value))


# --------------------------------------------------------------------------- HAR parsing

def parse_har(har: str | bytes | dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    """Return the entries of a HAR document given as JSON text, bytes or a parsed object."""
    if isinstance(har, bytes):
        if len(har) > MAX_HAR_CHARS:
            raise ForgeError("This capture is too large (over 60 MB). Record a shorter session and try again.")
        try:
            har = har.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ForgeError("The .har file is not UTF-8 text. Export it again from DevTools.") from None
    if isinstance(har, str):
        if len(har) > MAX_HAR_CHARS:
            raise ForgeError("This capture is too large (over 60 MB). Record a shorter session and try again.")
        text = har.lstrip("\ufeff").strip()
        if not text:
            raise ForgeError("The capture is empty. Upload or paste a .har file saved from DevTools.")
        try:
            har = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ForgeError(f"This is not valid HAR JSON (line {exc.lineno}, column {exc.colno}).") from None
    entries: Any = None
    if isinstance(har, list):
        entries = har
    elif isinstance(har, dict):
        log = har.get("log", har)
        if isinstance(log, dict):
            entries = log.get("entries")
    if not isinstance(entries, list):
        raise ForgeError("No HAR entries found. A .har file has a top-level 'log' object with an 'entries' list.")
    return [e for e in entries[:MAX_ENTRIES] if isinstance(e, dict) and isinstance(e.get("request"), dict)]


def _headers(items: Any) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(items, list):
        for h in items:
            if isinstance(h, dict) and "name" in h:
                out.append((str(h.get("name", "")), str(h.get("value", ""))))
    return out


def _decode_content(content: Any) -> str:
    if not isinstance(content, dict) or not isinstance(content.get("text"), str):
        return ""
    text = content["text"]
    if content.get("encoding") == "base64":
        try:
            text = base64.b64decode(text, validate=False).decode("utf-8", "replace")
        except (ValueError, TypeError):
            return ""
    return text[:MAX_BODY_CHARS]


def _json_or_none(text: str) -> Any:
    t = (text or "").strip()
    if not t:
        return None
    if t[0] not in "{[" and t not in ("true", "false", "null") and not re.fullmatch(r"-?\d+(\.\d+)?", t):
        return None
    try:
        return json.loads(t)
    except ValueError:
        return None


# --------------------------------------------------------------------------- filtering

_STATIC_EXT = re.compile(
    r"\.(?:css|js|mjs|cjs|map|png|jpe?g|gif|svg|webp|avif|ico|bmp|woff2?|ttf|otf|eot|mp4|webm|mp3|ogg|wav|"
    r"wasm|pdf|zip|gz|br|html?|txt)$",
    re.IGNORECASE,
)
_STATIC_MIME = re.compile(
    r"^(?:text/css|text/html|application/(?:javascript|x-javascript|ecmascript)|text/javascript|"
    r"image/|font/|audio/|video/|application/(?:font|x-font|vnd\.ms-fontobject)|application/wasm)",
    re.IGNORECASE,
)
_TRACKER_HOST = re.compile(
    r"(?:^|\.)(?:google-analytics\.com|analytics\.google\.com|googletagmanager\.com|doubleclick\.net|"
    r"googlesyndication\.com|googleadservices\.com|facebook\.net|scorecardresearch\.com|hotjar\.com|"
    r"hotjar\.io|segment\.io|segment\.com|mixpanel\.com|amplitude\.com|clarity\.ms|newrelic\.com|"
    r"nr-data\.net|sentry\.io|bugsnag\.com|fullstory\.com|mouseflow\.com|crazyegg\.com|optimizely\.com|"
    r"adsrvr\.org|adnxs\.com|criteo\.com|taboola\.com|outbrain\.com|quantserve\.com|chartbeat\.com|"
    r"ads-twitter\.com|bat\.bing\.com|mc\.yandex\.ru)$",
    re.IGNORECASE,
)
_TRACKER_PATH = re.compile(r"/(?:collect|g/collect|j/collect|beacon|pixel|track|tracking|telemetry)(?:/|$)", re.IGNORECASE)


def classify_entry(entry: dict[str, Any]) -> str:
    """'api', 'static', 'tracker' or 'other' for one HAR entry."""
    req = entry.get("request") if isinstance(entry.get("request"), dict) else {}
    resp = entry.get("response") if isinstance(entry.get("response"), dict) else {}
    parts = urlsplit(str(req.get("url", "")))
    if parts.scheme not in ("http", "https"):
        return "static"
    host = (parts.hostname or "").lower()
    if _TRACKER_HOST.search(host) or _TRACKER_PATH.search(parts.path):
        return "tracker"
    rtype = str(entry.get("_resourceType", "")).lower()
    if rtype in ("stylesheet", "script", "image", "font", "media", "manifest", "texttrack", "ping"):
        return "static"
    content = resp.get("content") if isinstance(resp.get("content"), dict) else {}
    mime = str(content.get("mimeType", "")).split(";")[0].strip().lower()
    post = req.get("postData") if isinstance(req.get("postData"), dict) else {}
    req_mime = str(post.get("mimeType", "")).split(";")[0].strip().lower()
    is_graphql = "graphql" in parts.path.lower()
    body_json = _json_or_none(_decode_content(content)) is not None
    if "json" in mime or is_graphql or (body_json and mime not in ("text/html", "application/xhtml+xml")):
        return "api"
    if _STATIC_EXT.search(parts.path) or _STATIC_MIME.search(mime):
        return "static"
    if "json" in req_mime:
        return "api"
    if rtype in ("xhr", "fetch") and mime in ("", "text/plain"):
        return "api"
    return "other"


# --------------------------------------------------------------------------- path templates

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_NUM_RE = re.compile(r"^\d+$")
_HEX_RE = re.compile(r"^(?=[0-9a-f]*\d)[0-9a-f]{12,}$", re.IGNORECASE)
_ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_MIXED_ID_RE = re.compile(r"^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9_\-]{10,}$")
_VERSION_RE = re.compile(r"^v\d+(?:\.\d+)*$", re.IGNORECASE)


def segment_is_id(seg: str) -> bool:
    if not seg or _VERSION_RE.match(seg):
        return False
    return bool(_NUM_RE.match(seg) or _UUID_RE.match(seg) or _HEX_RE.match(seg) or _ULID_RE.match(seg)
                or _looks_secret_value(seg) or (_MIXED_ID_RE.match(seg) and seg.count("-") <= 3))


def _singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 3:
        return word[:-3] + "y"
    if word.endswith(("ses", "xes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _id_param_name(prev: str | None) -> str:
    if not prev or segment_is_id(prev):
        return "id"
    base = _singular(re.sub(r"[^A-Za-z0-9_]", "_", prev).strip("_").lower())
    if not base or keyword.iskeyword(base):
        return "id"
    return "id" if base == "id" else f"{base}_id"


def normalize_path(path: str) -> tuple[str, list[dict[str, str]]]:
    """'/api/items/42' -> ('/api/items/{item_id}', [{'name': 'item_id', 'example': '42'}])."""
    out: list[str] = []
    params: list[dict[str, str]] = []
    used: Counter[str] = Counter()
    prev: str | None = None
    for seg in (path or "/").split("/"):
        if seg and segment_is_id(seg):
            name = _id_param_name(prev)
            used[name] += 1
            if used[name] > 1:
                name = f"{name}{used[name]}"
            params.append({"name": name, "example": seg})
            out.append("{" + name + "}")
            prev = None
        else:
            out.append(seg)
            if seg:
                prev = seg
    return "/".join(out) or "/", params


# --------------------------------------------------------------------------- schema inference

def _type_of(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "string"


def _merge_schema(a: dict[str, Any] | None, b: dict[str, Any]) -> dict[str, Any]:
    if a is None:
        return b
    types = list(OrderedDict.fromkeys([*a.get("types", []), *b.get("types", [])]))
    out: dict[str, Any] = {"types": types}
    if "object" in types:
        a_obj, b_obj = "properties" in a, "properties" in b
        props: dict[str, Any] = dict(a.get("properties", {}))
        for k, v in b.get("properties", {}).items():
            props[k] = _merge_schema(props.get(k), v)
        out["properties"] = props
        if a_obj and b_obj:
            out["required"] = sorted(set(a.get("required", [])) & set(b.get("required", [])))
        else:
            out["required"] = sorted(set(a.get("required", [])) | set(b.get("required", [])))
    if "array" in types:
        items = a.get("items")
        if b.get("items") is not None:
            items = _merge_schema(items, b["items"])
        if items is not None:
            out["items"] = items
    return out


def infer_schema(value: Any, depth: int = 0) -> dict[str, Any]:
    """A small JSON-schema-like description: types, object properties and array items."""
    t = _type_of(value)
    node: dict[str, Any] = {"types": [t]}
    if depth > 8:
        return node
    if t == "object":
        props: dict[str, Any] = {}
        for k, v in list(value.items())[:200]:
            key = str(k)
            if is_sensitive_name(key) or _looks_secret_value(v):
                props[key] = {"types": ["string"], "sensitive": True}
            else:
                props[key] = infer_schema(v, depth + 1)
        node["properties"] = props
        node["required"] = sorted(props)
    elif t == "array":
        items = None
        for v in value[:50]:
            items = _merge_schema(items, infer_schema(v, depth + 1))
        if items is not None:
            node["items"] = items
    return node


def _scalar_type(value: str) -> str:
    if re.fullmatch(r"-?\d+", value or ""):
        return "integer"
    if re.fullmatch(r"-?\d+\.\d+", value or ""):
        return "number"
    if (value or "").lower() in ("true", "false"):
        return "boolean"
    return "string"


_PAGINATION = {
    "page": "page", "page_number": "page", "pagenumber": "page",
    "page_size": "page_size", "pagesize": "page_size", "per_page": "page_size", "perpage": "page_size",
    "limit": "limit", "size": "limit", "take": "limit", "first": "limit",
    "offset": "offset", "skip": "offset",
    "cursor": "cursor", "after": "cursor", "before": "cursor", "next_cursor": "cursor",
    "page_token": "cursor", "pagetoken": "cursor", "continuation": "cursor",
}


# --------------------------------------------------------------------------- discovery

def _request_body(req: dict[str, Any]) -> tuple[Any, str]:
    post = req.get("postData")
    if not isinstance(post, dict):
        return None, ""
    mime = str(post.get("mimeType", "")).split(";")[0].strip().lower()
    text = post.get("text") if isinstance(post.get("text"), str) else ""
    if not text and isinstance(post.get("params"), list):
        return {str(p.get("name", "")): str(p.get("value", "")) for p in post["params"] if isinstance(p, dict)}, "form"
    if "json" in mime or text.strip()[:1] in ("{", "["):
        parsed = _json_or_none(text)
        if parsed is not None:
            return parsed, "json"
    if "x-www-form-urlencoded" in mime:
        return dict(parse_qsl(text, keep_blank_values=True)), "form"
    return (text[:2000] if text else None), mime or "text"


def _query_pairs(req: dict[str, Any]) -> list[tuple[str, str]]:
    qs = req.get("queryString")
    if isinstance(qs, list) and qs:
        return [(str(q.get("name", "")), str(q.get("value", ""))) for q in qs if isinstance(q, dict)]
    return parse_qsl(urlsplit(str(req.get("url", ""))).query, keep_blank_values=True)


def _graphql_info(body: Any) -> dict[str, Any] | None:
    for item in (body if isinstance(body, list) else [body]):
        if isinstance(item, dict) and isinstance(item.get("query"), str):
            m = re.search(r"\b(query|mutation|subscription)\b\s*([A-Za-z_][A-Za-z0-9_]*)?", item["query"])
            variables = item.get("variables")
            return {
                "operation": m.group(1) if m else "query",
                "operation_name": item.get("operationName") or (m.group(2) if m and m.group(2) else None),
                "variables": sorted(str(k) for k in variables) if isinstance(variables, dict) else [],
            }
    return None


_BORING_HEADERS = {
    "host", "content-length", "connection", "accept-encoding", "user-agent", "accept-language", "referer",
    "origin", "accept", "content-type", "pragma", "cache-control", "dnt", "upgrade-insecure-requests",
    "priority", "te", "if-none-match", "if-modified-since",
}


def _safe_origin(parts: Any) -> tuple[str, bool]:
    """Return (origin_without_userinfo, had_userinfo) from a urlsplit result."""
    had_userinfo = parts.username is not None or parts.password is not None
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port is not None else host
    return f"{parts.scheme}://{netloc}", had_userinfo


def inspect_har(har: str | bytes | dict[str, Any] | list[Any]) -> dict[str, Any]:
    """Discover API endpoints in a capture. The result is fully scrubbed of credentials."""
    entries = parse_har(har)
    counts: Counter[str] = Counter()
    groups: OrderedDict[tuple[str, str, str, str], dict[str, Any]] = OrderedDict()
    redacted: Counter[str] = Counter()
    env_vars: set[str] = set()

    for entry in entries:
        kind = classify_entry(entry)
        counts[kind] += 1
        if kind != "api":
            continue
        req = entry["request"]
        resp = entry.get("response") if isinstance(entry.get("response"), dict) else {}
        method = str(req.get("method", "GET")).upper()
        parts = urlsplit(str(req.get("url", "")))
        origin, had_userinfo = _safe_origin(parts)
        body, body_kind = _request_body(req)
        gql = _graphql_info(body) if body_kind == "json" else None
        if gql is None and "graphql" in parts.path.lower() and method == "GET":
            q = dict(_query_pairs(req)).get("query")
            gql = _graphql_info({"query": q, "operationName": dict(_query_pairs(req)).get("operationName")}) if q else None
        template, path_params = normalize_path(parts.path or "/")
        gql_key = f"{gql['operation']}:{gql['operation_name'] or ''}" if gql else ""
        key = (origin, method, template, gql_key)
        g = groups.get(key)
        if g is None:
            if len(groups) >= MAX_ENDPOINTS:
                continue
            g = groups[key] = {
                "origin": origin, "method": method, "path": template, "kind": "graphql" if gql else "rest",
                "calls": 0, "path_params": OrderedDict(), "query": OrderedDict(), "headers": OrderedDict(),
                "request_schema": None, "request_kind": body_kind, "response_schema": None,
                "statuses": Counter(), "response_mime": "", "graphql": gql, "auth": [],
            }
        g["calls"] += 1
        if had_userinfo:
            redacted["url:userinfo"] += 1
            env_vars.add("API_FORGE_TOKEN")
            if "API_FORGE_TOKEN" not in g["auth"]:
                g["auth"].append("API_FORGE_TOKEN")
        for p in path_params:
            if is_sensitive_name(p["name"]) or _looks_secret_value(p["example"]):
                g["path_params"].setdefault(p["name"], REDACTED)
                redacted[f"path:{p['name']}"] += 1
                env = env_name_for(p["name"])
                env_vars.add(env)
                if env not in g["auth"]:
                    g["auth"].append(env)
            else:
                g["path_params"].setdefault(p["name"], scrub_text(p["example"]))
        for name, value in _query_pairs(req):
            if not name:
                continue
            q = g["query"].setdefault(name, {"name": name, "types": set(), "sensitive": False, "example": None})
            if is_sensitive_name(name) or _looks_secret_value(value):
                q["sensitive"] = True
                redacted[f"query:{name}"] += 1
                env_vars.add(env_name_for(name))
            else:
                q["types"].add(_scalar_type(value))
                if q["example"] is None:
                    q["example"] = scrub_text(value)[:120]
        for name, value in _headers(req.get("headers")):
            low = name.lower()
            if low.startswith((":", "sec-", "x-forwarded")) or low in _BORING_HEADERS:
                continue
            if is_sensitive_name(low) or _looks_secret_value(value):
                redacted[f"header:{low}"] += 1
                env = env_name_for(low)
                env_vars.add(env)
                if env not in g["auth"]:
                    g["auth"].append(env)
                continue
            g["headers"].setdefault(low, scrub_text(value)[:120])
        if req.get("cookies"):
            redacted["cookie"] += len([c for c in req["cookies"] if isinstance(c, dict)]) or 1
            env_vars.add("API_FORGE_COOKIE")
            if "API_FORGE_COOKIE" not in g["auth"]:
                g["auth"].append("API_FORGE_COOKIE")
        for name, _v in _headers(resp.get("headers")):
            if name.lower() == "set-cookie":
                redacted["header:set-cookie"] += 1
        if body is not None and body_kind in ("json", "form"):
            g["request_schema"] = _merge_schema(g["request_schema"], infer_schema(body))
            _note_sensitive(body, redacted, env_vars, g)
        status = resp.get("status")
        if isinstance(status, int):
            g["statuses"][status] += 1
        content = resp.get("content") if isinstance(resp.get("content"), dict) else {}
        mime = str(content.get("mimeType", "")).split(";")[0].strip().lower()
        if mime and not g["response_mime"]:
            g["response_mime"] = mime
        rbody = _json_or_none(_decode_content(content))
        if rbody is not None:
            g["response_schema"] = _merge_schema(g["response_schema"], infer_schema(rbody))

    endpoints = []
    for i, g in enumerate(groups.values(), 1):
        query = []
        pagination: dict[str, str] = {}
        for q in g["query"].values():
            item: dict[str, Any] = {"name": q["name"], "type": _join_types(q["types"]), "sensitive": q["sensitive"]}
            if q["sensitive"]:
                item["env"] = env_name_for(q["name"])
            elif q["example"] is not None:
                item["example"] = q["example"]
            role = _PAGINATION.get(q["name"].lower())
            if role and not q["sensitive"]:
                pagination[role] = q["name"]
                item["pagination"] = role
            query.append(item)
        ep: dict[str, Any] = {
            "id": f"ep{i}",
            "origin": g["origin"],
            "method": g["method"],
            "path": g["path"],
            "kind": g["kind"],
            "calls": g["calls"],
            "path_params": [{"name": n, "type": "integer" if _NUM_RE.match(v) else "string", "example": v}
                            for n, v in g["path_params"].items()],
            "query": query,
            "headers": dict(g["headers"]),
            "auth_env": list(g["auth"]),
            "request_kind": g["request_kind"] if g["request_schema"] is not None else None,
            "request_schema": g["request_schema"],
            "response_schema": g["response_schema"],
            "response_mime": g["response_mime"],
            "statuses": {str(k): v for k, v in sorted(g["statuses"].items())},
            "pagination": pagination,
        }
        if g["graphql"]:
            ep["graphql"] = g["graphql"]
        ep["name"] = endpoint_name(ep)
        endpoints.append(ep)

    result = {
        "tool": "Mewlith API Forge",
        "entries_total": len(entries),
        "filtered": {"api": counts["api"], "static": counts["static"], "tracker": counts["tracker"],
                     "other": counts["other"]},
        "origins": sorted({e["origin"] for e in endpoints}),
        "endpoints": endpoints,
        "redaction": {
            "removed": dict(sorted(redacted.items())),
            "total": sum(redacted.values()),
            "env_vars": sorted(env_vars),
            "note": "Credentials were removed from this summary. Generated clients read them from environment variables.",
        },
    }
    # Belt and braces: nothing token-shaped may leave this function.
    return json.loads(scrub_text(json.dumps(result, default=str)))


def _note_sensitive(value: Any, redacted: Counter[str], env_vars: set[str], g: dict[str, Any]) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if is_sensitive_name(str(k)) or _looks_secret_value(v):
                redacted[f"body:{k}"] += 1
                env = env_name_for(str(k))
                env_vars.add(env)
                if env not in g["auth"]:
                    g["auth"].append(env)
            else:
                _note_sensitive(v, redacted, env_vars, g)
    elif isinstance(value, list):
        for v in value[:50]:
            _note_sensitive(v, redacted, env_vars, g)


def _join_types(types: set[str]) -> str:
    t = set(types) or {"string"}
    if t == {"integer"}:
        return "integer"
    if t <= {"integer", "number"}:
        return "number"
    if t == {"boolean"}:
        return "boolean"
    return "string"


def _ident(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", _camel_split(str(text))).strip("_").lower()
    if not s:
        s = "root"
    if s[0].isdigit():
        s = "n" + s
    if keyword.iskeyword(s):
        s += "_"
    return s


def _camel_split(s: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", s)


def endpoint_name(ep: dict[str, Any]) -> str:
    """A readable default method name, e.g. GET /api/items/{item_id} -> get_items_by_item_id."""
    if ep.get("kind") == "graphql" and ep.get("graphql"):
        g = ep["graphql"]
        prefix = {"mutation": "mutate", "subscription": "subscribe"}.get(g.get("operation"), "query")
        return _ident(f"{prefix}_{_camel_split(str(g.get('operation_name') or 'graphql'))}")
    words: list[str] = []
    id_tail = False
    for s in [s for s in ep["path"].split("/") if s]:
        if s.startswith("{") and s.endswith("}"):
            words.append("by_" + s[1:-1])
            id_tail = True
        elif s.lower() in ("api", "rest") or _VERSION_RE.match(s):
            continue
        else:
            words.append(s)
    method = ep["method"]
    verb = {"GET": "get", "POST": "create", "PUT": "update", "PATCH": "update", "DELETE": "delete",
            "HEAD": "head", "OPTIONS": "options"}.get(method, method.lower())
    if method == "GET" and not id_tail and ep.get("pagination"):
        verb = "list"
    return _ident("_".join([verb, *words]) if words else f"{verb}_root")


def _unique_names(endpoints: list[dict[str, Any]], overrides: dict[str, str] | None = None) -> dict[str, str]:
    names: dict[str, str] = {}
    used: Counter[str] = Counter()
    for ep in endpoints:
        name = _ident((overrides or {}).get(ep["id"]) or ep.get("name") or endpoint_name(ep))
        used[name] += 1
        names[ep["id"]] = name if used[name] == 1 else f"{name}_{used[name]}"
    return names


def _camel(s: str) -> str:
    parts = _ident(s).split("_")
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


# --------------------------------------------------------------------------- type rendering

def _pascal(s: str) -> str:
    parts = [p for p in re.split(r"[^A-Za-z0-9]+", s) if p]
    out = "".join(p[:1].upper() + p[1:] for p in parts) or "Value"
    return "N" + out if out[0].isdigit() else out


_PY = {"string": "str", "integer": "int", "number": "float", "boolean": "bool", "null": "None"}
_TS = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}


class _Types:
    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.defs: OrderedDict[str, str] = OrderedDict()

    @property
    def any(self) -> str:
        return "Any" if self.lang == "py" else "unknown"

    def render(self, schema: dict[str, Any] | None, hint: str) -> str:
        if not schema:
            return self.any
        types = [t for t in schema.get("types", []) if t != "null"]
        nullable = "null" in schema.get("types", [])
        if not types:
            return "None" if self.lang == "py" else "null"
        base = " | ".join(OrderedDict.fromkeys(self._one(t, schema, hint) for t in types))
        if nullable:
            base = f"{base} | None" if self.lang == "py" else f"{base} | null"
        return base

    def _one(self, t: str, schema: dict[str, Any], hint: str) -> str:
        if t == "object":
            props = schema.get("properties") or {}
            if not props:
                return "dict[str, Any]" if self.lang == "py" else "Record<string, unknown>"
            name, i = _pascal(hint), 2
            while name in self.defs:
                name = f"{_pascal(hint)}{i}"
                i += 1
            self.defs[name] = ""
            required = set(schema.get("required", props.keys()))
            lines = []
            for k, v in props.items():
                typ = self.render(v, f"{name}_{k}")
                opt = k not in required
                if self.lang == "py":
                    if k.isidentifier() and not keyword.iskeyword(k):
                        lines.append(f"    {k}: {typ}{' | None' if opt and 'None' not in typ else ''}")
                    else:
                        lines.append(f"    # field {json.dumps(k)}: {typ}")
                else:
                    key = k if re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", k) else json.dumps(k)
                    lines.append(f"  {key}{'?' if opt else ''}: {typ};")
            if self.lang == "py":
                self.defs[name] = f"class {name}(TypedDict, total=False):\n" + ("\n".join(lines) or "    pass") + "\n"
            else:
                self.defs[name] = f"export interface {name} {{\n" + "\n".join(lines) + "\n}\n"
            return name
        if t == "array":
            inner = self.render(schema.get("items"), hint + "Item") if schema.get("items") else self.any
            return f"list[{inner}]" if self.lang == "py" else f"Array<{inner}>"
        return (_PY if self.lang == "py" else _TS).get(t, self.any)


# --------------------------------------------------------------------------- generators

def _client_class(name: str | None, origins: list[str]) -> str:
    if name:
        p = _pascal(_ident(name))
        return p if p.endswith("Client") else p + "Client"
    host = (urlsplit(origins[0]).hostname or "") if origins else ""
    host = re.sub(r"^(?:www|api)\.", "", host)
    return _pascal(host.split(".")[0] if host else "site") + "ApiClient"


def _envs(eps: list[dict[str, Any]]) -> list[str]:
    return sorted({e for ep in eps for e in ep.get("auth_env", [])}
                  | {q["env"] for ep in eps for q in ep.get("query", []) if q.get("sensitive")})


def _py_doc(doc: str) -> str:
    clean = scrub_text(str(doc)).replace('"""', "'''").replace("\\", "/").replace("\n", " ").strip()[:300]
    return f'"""{clean.rstrip(chr(34))}"""'


def generate_python(summary: dict[str, Any], *, client_name: str | None = None,
                    names: dict[str, str] | None = None, docs: dict[str, str] | None = None) -> str:
    """Typed Python client: uses httpx when installed, otherwise standard-library urllib."""
    eps = summary.get("endpoints", [])
    origins = summary.get("origins", [])
    cls = _client_class(client_name, origins)
    names = names or _unique_names(eps)
    docs = docs or {}
    types = _Types("py")
    methods: list[str] = []
    helpers = False
    base = origins[0] if origins else "https://example.com"
    envs = _envs(eps)
    auth = sorted({e for ep in eps for e in ep.get("auth_env", [])})

    for ep in eps:
        mname = names[ep["id"]]
        hint = _pascal(mname)
        ret = types.render(ep.get("response_schema"), hint + "Response")
        req_t = types.render(ep.get("request_schema"), hint + "Request") if ep.get("request_schema") else None
        args = ["self"]
        for p in ep.get("path_params", []):
            args.append(f"{p['name']}: {'int | str' if p['type'] == 'integer' else 'str'}")
        if req_t:
            args.append(f"body: {req_t}")
        plain = [q for q in ep.get("query", []) if not q.get("sensitive")]
        secret = [q for q in ep.get("query", []) if q.get("sensitive")]
        if plain:
            args.append("*")
            for q in plain:
                qt = {"integer": "int", "number": "float", "boolean": "bool"}.get(q["type"], "str")
                args.append(f"{_ident(q['name'])}: {qt} | None = None")
        doc = docs.get(ep["id"]) or f"{ep['method']} {ep['path']}"
        if ep.get("kind") == "graphql" and ep.get("graphql"):
            doc += f" (GraphQL {ep['graphql'].get('operation')} {ep['graphql'].get('operation_name') or ''})".replace(" )", ")")
        path = ep["path"]
        lines = [f"    def {mname}({', '.join(args)}) -> {ret}:", f"        {_py_doc(doc)}",
                 "        path = " + ("f" if "{" in path else "") + json.dumps(path),
                 "        params: dict[str, Any] = {}"]
        for q in plain:
            lines += [f"        if {_ident(q['name'])} is not None:",
                      f"            params[{json.dumps(q['name'])}] = {_ident(q['name'])}"]
        for q in secret:
            lines += [f"        if os.environ.get({json.dumps(q['env'])}):",
                      f"            params[{json.dumps(q['name'])}] = os.environ[{json.dumps(q['env'])}]"]
        lines.append(f"        return self._request({json.dumps(ep['method'])}, path, params=params"
                     + (", body=body" if req_t else "") + ")")
        methods.append("\n".join(lines))
        if ep.get("pagination") and ep["method"] == "GET":
            methods.append(_py_pagination(ep, mname, plain))
            helpers = True

    head = ['"""Typed API client generated by Mewlith API Forge.', "",
            "Credentials are read from environment variables and are never stored in this file:"]
    head += [f"  {e}" for e in (envs or ["API_FORGE_TOKEN"])]
    head += ['"""', "", "from __future__ import annotations", "", "import json", "import os",
             "from typing import Any" + (", Iterator" if helpers else "") + ", TypedDict",
             "from urllib import error, parse, request", "",
             "try:  # httpx is optional; urllib from the standard library is the fallback.",
             "    import httpx  # type: ignore[import-not-found]",
             "except ImportError:  # pragma: no cover",
             "    httpx = None  # type: ignore[assignment]", "",
             f'BASE_URL = os.environ.get("API_FORGE_BASE_URL", {json.dumps(base)})', ""]
    cls_lines = [
        f"class {cls}:",
        f'    """Client for {", ".join(origins) or base}."""',
        "",
        "    def __init__(self, base_url: str = BASE_URL, timeout: float = 30.0) -> None:",
        '        self.base_url = base_url.rstrip("/")',
        "        self.timeout = timeout",
        "",
        "    def _headers(self) -> dict[str, str]:",
        '        headers = {"Accept": "application/json"}',
    ]
    if "API_FORGE_TOKEN" in auth:
        cls_lines += ['        token = os.environ.get("API_FORGE_TOKEN", "")', "        if token:",
                      '            headers["Authorization"] = f"Bearer {token}"']
    if "API_FORGE_API_KEY" in auth:
        cls_lines += ['        api_key = os.environ.get("API_FORGE_API_KEY", "")', "        if api_key:",
                      '            headers["X-API-Key"] = api_key']
    if "API_FORGE_CSRF_TOKEN" in auth:
        cls_lines += ['        csrf = os.environ.get("API_FORGE_CSRF_TOKEN", "")', "        if csrf:",
                      '            headers["X-CSRF-Token"] = csrf']
    if "API_FORGE_COOKIE" in auth:
        cls_lines += ['        cookie = os.environ.get("API_FORGE_COOKIE", "")', "        if cookie:",
                      '            headers["Cookie"] = cookie']
    cls_lines += [
        "        return headers",
        "",
        "    def _request(self, method: str, path: str, *, params: dict[str, Any] | None = None,",
        "                 body: Any = None) -> Any:",
        "        query = {k: v for k, v in (params or {}).items() if v is not None}",
        '        url = self.base_url + path + (("?" + parse.urlencode(query)) if query else "")',
        "        headers = self._headers()",
        "        if httpx is not None:",
        "            resp = httpx.request(method, url, headers=headers, json=body, timeout=self.timeout)",
        "            resp.raise_for_status()",
        "            return resp.json() if resp.content else None",
        "        data = None",
        "        if body is not None:",
        '            data = json.dumps(body).encode("utf-8")',
        '            headers["Content-Type"] = "application/json"',
        "        req = request.Request(url, data=data, method=method, headers=headers)",
        "        try:",
        "            with request.urlopen(req, timeout=self.timeout) as resp:  # nosec B310 - http(s) URL chosen by you",
        "                raw = resp.read()",
        "        except error.HTTPError as exc:",
        '            raise RuntimeError(f"{method} {path} failed: HTTP {exc.code}") from None',
        "        return json.loads(raw) if raw else None",
    ]
    text = "\n".join(head) + "\n" + "\n".join(types.defs.values()) + ("\n" if types.defs else "")
    text += "\n".join(cls_lines)
    if methods:
        text += "\n\n" + "\n\n".join(methods)
    if helpers:
        text += ("\n\n\ndef _page_items(data: Any) -> list[Any]:\n"
                 '    """The list inside a page response (the response itself, or a common wrapper key)."""\n'
                 "    if isinstance(data, list):\n        return data\n"
                 "    if isinstance(data, dict):\n"
                 '        for key in ("items", "results", "data", "records", "rows"):\n'
                 "            if isinstance(data.get(key), list):\n                return data[key]\n"
                 "    return []\n")
    return scrub_text(text.rstrip("\n") + "\n")


def _py_pagination(ep: dict[str, Any], mname: str, plain: list[dict[str, Any]]) -> str:
    pg = ep["pagination"]
    rest = [q for q in plain if q["name"] not in pg.values()]
    extra = ("*, " + ", ".join(f"{_ident(q['name'])}: Any = None" for q in rest) + ", ") if rest else ""
    passed = "".join(f", {_ident(q['name'])}={_ident(q['name'])}" for q in rest)
    lines = [f"    def {mname}_all(self, {extra}max_pages: int = 50) -> Iterator[Any]:",
             f'        """Yield every page of {ep["method"]} {ep["path"]}."""']
    if "page" in pg:
        pn = _ident(pg["page"])
        lines += ["        for page in range(1, max_pages + 1):",
                  f"            data = self.{mname}({pn}=page{passed})",
                  "            if not _page_items(data):",
                  "                return",
                  "            yield data"]
    elif "offset" in pg:
        on = _ident(pg["offset"])
        lines += ["        offset = 0",
                  "        for _ in range(max_pages):",
                  f"            data = self.{mname}({on}=offset{passed})",
                  "            items = _page_items(data)",
                  "            if not items:",
                  "                return",
                  "            yield data",
                  "            offset += len(items)"]
    elif "cursor" in pg:
        cn = _ident(pg["cursor"])
        lines += ["        cursor: Any = None",
                  "        for _ in range(max_pages):",
                  f"            data = self.{mname}({cn}=cursor{passed})",
                  "            yield data",
                  '            cursor = (data.get("next_cursor") or data.get("next")) if isinstance(data, dict) else None',
                  "            if not cursor:",
                  "                return"]
    else:
        lines.append(f"        yield self.{mname}({passed.lstrip(', ')})")
    return "\n".join(lines)


def generate_typescript(summary: dict[str, Any], *, client_name: str | None = None,
                        names: dict[str, str] | None = None, docs: dict[str, str] | None = None) -> str:
    """Typed TypeScript client using the standard fetch API and interfaces."""
    eps = summary.get("endpoints", [])
    origins = summary.get("origins", [])
    cls = _client_class(client_name, origins)
    names = names or _unique_names(eps)
    docs = docs or {}
    types = _Types("ts")
    methods: list[str] = []
    helpers = False
    base = origins[0] if origins else "https://example.com"
    envs = _envs(eps)
    auth = sorted({e for ep in eps for e in ep.get("auth_env", [])})

    for ep in eps:
        mname = _camel(names[ep["id"]])
        hint = _pascal(names[ep["id"]])
        ret = types.render(ep.get("response_schema"), hint + "Response")
        req_t = types.render(ep.get("request_schema"), hint + "Request") if ep.get("request_schema") else None
        args = [f"{_camel(p['name'])}: {'number | string' if p['type'] == 'integer' else 'string'}"
                for p in ep.get("path_params", [])]
        if req_t:
            args.append(f"body: {req_t}")
        plain = [q for q in ep.get("query", []) if not q.get("sensitive")]
        if plain:
            fields = "; ".join(f"{_camel(q['name'])}?: " + {"integer": "number", "number": "number",
                                                            "boolean": "boolean"}.get(q["type"], "string")
                              for q in plain)
            args.append(f"query: {{ {fields} }} = {{}}")
        doc = scrub_text(docs.get(ep["id"]) or f"{ep['method']} {ep['path']}").replace("*/", "* /").replace("\n", " ")
        path = ep["path"]
        for p in ep.get("path_params", []):
            path = path.replace("{" + p["name"] + "}", "${encodeURIComponent(String(" + _camel(p["name"]) + "))}")
        lines = [f"  /** {doc[:300]} */", f"  async {mname}({', '.join(args)}): Promise<{ret}> {{",
                 "    const params = new URLSearchParams();"]
        for q in plain:
            c = _camel(q["name"])
            lines.append(f"    if (query.{c} !== undefined) params.set({json.dumps(q['name'])}, String(query.{c}));")
        for q in ep.get("query", []):
            if q.get("sensitive"):
                lines.append(f"    if (env({json.dumps(q['env'])})) params.set({json.dumps(q['name'])}, env({json.dumps(q['env'])}));")
        lines.append(f"    return this.request<{ret}>({json.dumps(ep['method'])}, `{path}`, params"
                     + (", body" if req_t else "") + ");")
        lines.append("  }")
        methods.append("\n".join(lines))
        if ep.get("pagination") and ep["method"] == "GET":
            methods.append(_ts_pagination(ep, mname, ret, bool(plain)))
            helpers = True

    hdr = ['    const headers: Record<string, string> = { Accept: "application/json" };']
    if "API_FORGE_TOKEN" in auth:
        hdr += ['    const token = env("API_FORGE_TOKEN");',
                '    if (token) headers["Authorization"] = `Bearer ${token}`;']
    if "API_FORGE_API_KEY" in auth:
        hdr += ['    const apiKey = env("API_FORGE_API_KEY");', '    if (apiKey) headers["X-API-Key"] = apiKey;']
    if "API_FORGE_CSRF_TOKEN" in auth:
        hdr += ['    const csrf = env("API_FORGE_CSRF_TOKEN");', '    if (csrf) headers["X-CSRF-Token"] = csrf;']
    if "API_FORGE_COOKIE" in auth:
        hdr += ['    const cookie = env("API_FORGE_COOKIE");',
                "    // Browsers forbid setting Cookie from fetch; this works in Node and other runtimes.",
                '    if (cookie) headers["Cookie"] = cookie;']
    out = ["/**", " * Typed API client generated by Mewlith API Forge.",
           " * Credentials are read from environment variables and never stored in this file:",
           *[f" *   {e}" for e in (envs or ["API_FORGE_TOKEN"])], " */", "",
           f'export const BASE_URL = env("API_FORGE_BASE_URL") || {json.dumps(base)};', "",
           "function env(name: string): string {",
           "  const g = globalThis as { process?: { env?: Record<string, string | undefined> } };",
           '  return g.process?.env?.[name] ?? "";', "}", ""]
    if types.defs:
        out += list(types.defs.values())
    out += [f"export class {cls} {{",
            "  constructor(private readonly baseUrl: string = BASE_URL) {}", "",
            "  private async request<T>(method: string, path: string, params: URLSearchParams, body?: unknown): Promise<T> {",
            "    const qs = params.toString();",
            '    const url = this.baseUrl.replace(/\\/$/, "") + path + (qs ? `?${qs}` : "");',
            *hdr,
            "    const init: RequestInit = { method, headers };",
            "    if (body !== undefined) {",
            '      headers["Content-Type"] = "application/json";',
            "      init.body = JSON.stringify(body);",
            "    }",
            "    const resp = await fetch(url, init);",
            "    if (!resp.ok) throw new Error(`${method} ${path} failed: HTTP ${resp.status}`);",
            "    const text = await resp.text();",
            "    return (text ? JSON.parse(text) : null) as T;",
            "  }"]
    if methods:
        out += ["", "\n\n".join(methods)]
    out += ["}", ""]
    if helpers:
        out += ["function pageItems(data: unknown): unknown[] {",
                "  if (Array.isArray(data)) return data;",
                '  if (data && typeof data === "object") {',
                '    for (const key of ["items", "results", "data", "records", "rows"]) {',
                "      const v = (data as Record<string, unknown>)[key];",
                "      if (Array.isArray(v)) return v;",
                "    }",
                "  }",
                "  return [];",
                "}", ""]
    return scrub_text("\n".join(out))


def _ts_pagination(ep: dict[str, Any], mname: str, ret: str, has_query: bool) -> str:
    pg = ep["pagination"]
    sig = "query: Record<string, string | number | boolean | undefined> = {}, " if has_query else ""
    spread = "...query, " if has_query else ""
    lines = [f"  /** Yield every page of {ep['method']} {ep['path']}. */",
             f"  async *{mname}All({sig}maxPages = 50): AsyncGenerator<{ret}> {{"]
    if "page" in pg:
        lines += ["    for (let page = 1; page <= maxPages; page++) {",
                  f"      const data = await this.{mname}({{ {spread}{_camel(pg['page'])}: page }});",
                  "      if (!pageItems(data).length) return;",
                  "      yield data;", "    }"]
    elif "offset" in pg:
        lines += ["    let offset = 0;", "    for (let i = 0; i < maxPages; i++) {",
                  f"      const data = await this.{mname}({{ {spread}{_camel(pg['offset'])}: offset }});",
                  "      const items = pageItems(data);",
                  "      if (!items.length) return;",
                  "      yield data;",
                  "      offset += items.length;", "    }"]
    elif "cursor" in pg:
        cn = _camel(pg["cursor"])
        lines += ["    let cursor: string | undefined = undefined;", "    for (let i = 0; i < maxPages; i++) {",
                  f"      const data = await this.{mname}({{ {spread}...(cursor ? {{ {cn}: cursor }} : {{}}) }});",
                  "      yield data;",
                  "      const d = data as unknown as Record<string, unknown> | null;",
                  '      const nxt = d && typeof d === "object" ? (d.next_cursor ?? d.next) : undefined;',
                  '      cursor = typeof nxt === "string" && nxt ? nxt : undefined;',
                  "      if (!cursor) return;", "    }"]
    else:
        lines.append(f"    yield this.{mname}({'query' if has_query else ''});")
    lines.append("  }")
    return "\n".join(lines)


def example_usage(summary: dict[str, Any], *, language: str = "python", client_name: str | None = None,
                  names: dict[str, str] | None = None) -> str:
    eps = summary.get("endpoints", [])
    cls = _client_class(client_name, summary.get("origins", []))
    names = names or _unique_names(eps)
    envs = _envs(eps)
    first = next((e for e in eps if e["method"] == "GET" and not e.get("request_schema")), None) \
        or next((e for e in eps if e["method"] == "GET"), eps[0] if eps else None)
    ts = language == "typescript"
    lines = [f'import {{ {cls} }} from "./client";', "", f"const client = new {cls}();"] if ts else [
        f"from client import {cls}", "", f"client = {cls}()"]
    if first:
        call_args = [("1" if p["type"] == "integer" else json.dumps(p.get("example", "id")))
                     for p in first.get("path_params", [])]
        if first.get("request_schema"):
            call_args.append("{}")
        m = _camel(names[first["id"]]) if ts else names[first["id"]]
        if ts:
            lines += [f"const data = await client.{m}({', '.join(call_args)});", "console.log(data);"]
        else:
            lines += [f"data = client.{m}({', '.join(call_args)})", "print(data)"]
    pre = []
    for e in envs:
        pre.append(("// " if ts else "# ") + f"set {e} in your environment first - never commit credentials")
    return scrub_text("\n".join([*pre, *lines]) + "\n")


def generate_skill(summary: dict[str, Any], *, skill_name: str | None = None, client_name: str | None = None,
                   names: dict[str, str] | None = None) -> str:
    """A reusable Mewlith Skill (SKILL.md) describing the discovered API and its generated client."""
    eps = summary.get("endpoints", [])
    origins = summary.get("origins", [])
    host = (urlsplit(origins[0]).hostname or "site") if origins else "site"
    name = _ident(skill_name or f"api_forge_{host}").replace("_", "-")
    names = names or _unique_names(eps)
    envs = _envs(eps)
    lines = [
        "---", f"name: {name}",
        f"description: Call the {host} API through the typed client generated by Mewlith API Forge.",
        "category: coding", "tools: run_shell, write_file", "status: live", "---",
        f"# {host} API client (Mewlith API Forge)", "",
        f"- Base URL: {', '.join(origins) or 'set API_FORGE_BASE_URL'}",
        "- Use the generated client (`client.py` or `client.ts`) instead of driving a browser.",
        "- Only call endpoints the user is allowed to use, and respect the site's terms and rate limits.",
    ]
    if envs:
        lines.append("- Credentials come from environment variables only: " + ", ".join(f"`{e}`" for e in envs)
                     + ". Never print, log or paste their values.")
    else:
        lines.append("- No credentials were needed by the captured calls.")
    lines += ["", "## Endpoints", ""]
    for ep in eps:
        bits = [f"`{ep['method']} {ep['path']}`", f"-> `{names[ep['id']]}()`"]
        if ep.get("kind") == "graphql" and ep.get("graphql"):
            g = ep["graphql"]
            bits.append(f"(GraphQL {g.get('operation')} {g.get('operation_name') or ''})".replace(" )", ")"))
        qs = [q["name"] for q in ep.get("query", [])]
        if qs:
            bits.append("query: " + ", ".join(qs))
        if ep.get("pagination"):
            bits.append("pagination: " + ", ".join(f"{k}={v}" for k, v in ep["pagination"].items()))
        lines.append("- " + "; ".join(bits))
    lines += ["", "## Example", "", "```python",
              example_usage(summary, client_name=client_name, names=names).rstrip(), "```", ""]
    return scrub_text("\n".join(lines))


# --------------------------------------------------------------------------- optional AI refinement

def refinement_prompt(summary: dict[str, Any]) -> list[dict[str, str]]:
    """Messages for optional AI refinement, built only from the already scrubbed summary."""
    compact = [{
        "id": ep["id"], "name": ep.get("name"), "method": ep["method"], "path": ep["path"],
        "kind": ep.get("kind"), "query": [q["name"] for q in ep.get("query", [])],
        "pagination": ep.get("pagination", {}),
        "response_fields": sorted(((ep.get("response_schema") or {}).get("properties") or {}).keys())[:30],
    } for ep in summary.get("endpoints", [])]
    return [
        {"role": "system", "content": (
            "You name API client methods. Given scrubbed endpoint summaries, reply with JSON only: "
            '{"names": {"ep1": "snake_case_name"}, "docs": {"ep1": "one short sentence"}}. '
            "Use clear verb-first snake_case names. Never include credentials.")},
        {"role": "user", "content": scrub_text(json.dumps(compact, indent=1))},
    ]


def refine_with_ai(summary: dict[str, Any], ask: Any = None) -> dict[str, Any]:
    """Ask Mewlith's router for better method names and docstrings; fall back to defaults on any failure."""
    if ask is None:
        from mewlith import router
        ask = router.ask
    try:
        answer = ask(refinement_prompt(summary), ai_task="code")
        text = str(getattr(answer, "text", answer))
        m = re.search(r"\{.*\}", text, re.DOTALL)
        data = json.loads(m.group(0)) if m else {}
        if not isinstance(data, dict):
            data = {}
    except Exception as exc:  # noqa: BLE001 - refinement is optional; generation must still succeed
        return {"names": {}, "docs": {}, "refined": False,
                "reason": f"AI refinement unavailable ({type(exc).__name__}); used the built-in names."}
    ids = {ep["id"] for ep in summary.get("endpoints", [])}
    raw_names = data.get("names") if isinstance(data.get("names"), dict) else {}
    raw_docs = data.get("docs") if isinstance(data.get("docs"), dict) else {}
    names = {k: _ident(v) for k, v in raw_names.items() if k in ids and isinstance(v, str) and len(v) <= 80}
    docs = {k: scrub_text(v)[:300] for k, v in raw_docs.items() if k in ids and isinstance(v, str)}
    return {"names": names, "docs": docs, "refined": bool(names or docs)}


# --------------------------------------------------------------------------- top level

def generate(har: str | bytes | dict[str, Any] | list[Any] | None = None, *, summary: dict[str, Any] | None = None,
             languages: list[str] | None = None, skill: bool = True, refine: bool = False,
             client_name: str | None = None, ask: Any = None) -> dict[str, Any]:
    """Inspect (if needed) and generate clients, examples and an optional Mewlith Skill."""
    if summary is None:
        if har is None:
            raise ForgeError("Provide a .har capture.")
        summary = inspect_har(har)
    if not summary.get("endpoints"):
        raise ForgeError("No JSON, REST or GraphQL API calls were found in this capture. "
                         "Record the page while its data loads, including XHR/fetch requests.")
    languages = [str(x).lower() for x in (languages or ["python", "typescript"])]
    if not languages or any(x not in ("python", "typescript") for x in languages):
        raise ForgeError("languages must be 'python' and/or 'typescript'.")
    refinement: dict[str, Any] = {"refined": False}
    if refine:
        refinement = refine_with_ai(summary, ask)
    names = _unique_names(summary["endpoints"], refinement.get("names"))
    docs = refinement.get("docs") or {}
    files: OrderedDict[str, str] = OrderedDict()
    examples: dict[str, str] = {}
    if "python" in languages:
        files["client.py"] = generate_python(summary, client_name=client_name, names=names, docs=docs)
        examples["python"] = example_usage(summary, language="python", client_name=client_name, names=names)
    if "typescript" in languages:
        files["client.ts"] = generate_typescript(summary, client_name=client_name, names=names, docs=docs)
        examples["typescript"] = example_usage(summary, language="typescript", client_name=client_name, names=names)
    skill_md = generate_skill(summary, client_name=client_name, names=names) if skill else None
    if skill_md:
        files["SKILL.md"] = skill_md
    env_vars = summary.get("redaction", {}).get("env_vars", [])
    return {
        "tool": "Mewlith API Forge",
        "summary": summary,
        "files": dict(files),
        "examples": examples,
        "skill": skill_md,
        "method_names": names,
        "refinement": {k: v for k, v in refinement.items() if k in ("refined", "reason")},
        "env_vars": env_vars,
    }


# --------------------------------------------------------------------------- optional live capture

def playwright_available() -> bool:
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):
        return False


def capture_status() -> dict[str, Any]:
    ok = playwright_available()
    return {
        "tool": "Mewlith API Forge",
        "har_upload": True,
        "live_capture": ok,
        "install_command": None if ok else PLAYWRIGHT_INSTALL,
        "manual_steps": list(MANUAL_HAR_STEPS),
        "message": ("Live browser capture is available." if ok else
                    "Live browser capture needs the optional Playwright package. Install it with the command "
                    "below, or save a .har file from your browser's DevTools and upload it here."),
        "privacy": "Credentials in captures are removed before anything is shown, saved or sent to an AI.",
    }


def _validate_har_out_path(out_path: str | Path, base_dir: str | Path | None = None) -> Path:
    raw = str(out_path or "")
    if not raw.strip():
        raise ForgeError("Choose a destination .har file path.")
    if "\x00" in raw:
        raise ForgeError("Output path contains an invalid null byte.")
    path = Path(raw)
    if ".." in path.parts:
        raise ForgeError("Output path must not contain '..' parent directory traversal.")
    if path.suffix.lower() != ".har":
        raise ForgeError("Output path must end with .har.")
    if base_dir is not None:
        base = Path(base_dir).resolve()
        candidate = (base / path) if not path.is_absolute() else path
        resolved = candidate.resolve()
        if not resolved.is_relative_to(base):
            raise ForgeError("Output path escapes the allowed capture directory.")
        return resolved
    return path


def capture_har(
    url: str,
    out_path: str,
    *,
    wait_ms: int = 5000,
    headless: bool = True,
    base_dir: str | Path | None = None,
) -> str:
    """Optional live capture: open ``url`` in Playwright Chromium and save a .har to ``out_path``.

    The saved file is raw browser output; it is scrubbed when it is inspected or generated from.
    """
    if not re.match(r"^https?://", url or ""):
        raise ForgeError("Enter a full http:// or https:// address.")
    safe_path = _validate_har_out_path(out_path, base_dir=base_dir)
    if not playwright_available():
        raise ForgeError("Live capture needs Playwright. Install it with: " + PLAYWRIGHT_INSTALL)
    from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        try:
            context = browser.new_context(record_har_path=str(safe_path))
            page = context.new_page()
            page.goto(url, wait_until="networkidle")
            page.wait_for_timeout(max(0, min(int(wait_ms), 60000)))
            context.close()  # flushes the HAR
        finally:
            browser.close()
    return str(safe_path)
