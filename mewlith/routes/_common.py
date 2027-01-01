"""Shared state and helpers for the Mewlith web API routers.

This module is the canonical home for the session token, task manager,
scheduler, MCP tool lists, request guard and authorisation helpers that
``mewlith.server`` used to define inline. Routers read mutable state through
this module (for example ``_common.TASKS``) so rebinding it in tests or at
runtime is seen by every handler.
"""

from __future__ import annotations

import hmac
import ipaddress
import secrets
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

# CODENAME, OS_LABEL, TOOLS, classify_task, recommend_provider, status and execute
# are re-exported here for the routers that used them from server.py.
from mewlith import CODENAME, accounts, config, hosted, lan_access, legacy, tenancy  # noqa: F401
from mewlith import routines as routines_mod
from mewlith.conversations import Conversations
from mewlith import tools as tools_mod
from mewlith.agent import split_actions, system_prompt
from mewlith.desktop import OS_LABEL, TOOLS, execute  # noqa: F401
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.router import AllProvidersFailed, NoProviderError, ask, classify_task, recommend_provider, status  # noqa: F401
from mewlith.tasks import TaskManager

WEB_DIR = Path(__file__).parent.parent / "web"
SESSION_TOKEN = secrets.token_urlsafe(32)  # per launch; header X-Mewlith-Token or the HttpOnly cookie
COOKIE = "mewlith_session"
_LAUNCH: dict[str, float] = {}  # one-time launch tokens -> expiry
_LAUNCH_LOCK = threading.Lock()
MAX_IMAGES = 4
_CODING_START_LOCK = threading.Lock()  # serialize one bounded session start at a time

MCP_TOOLS: list[tools_mod.Tool] = []
MCP_ERRORS: list[str] = []


# load_skill only reads SKILL.md text (bundled or the user's own); it lets a review - for example "Ask Mew" -
# open one section of a long skill such as mew-pipeline. It can't write, run or send anything.
STUDIO_REVIEW_TOOLS = frozenset({"project_inspect", "list_dir", "search_files",
                                  "web_search", "fetch_url", "load_skill"})

def _agent_factory(desktop: bool = False, client: str = "web", workspace: str | None = None,
                   local_apps: bool = False, meter: Any = None,
                   review_only: bool = False, coding_budget: Any = None, agent_id: str | None = None,
                   active_agents: list[str] | None = None, session: str | None = None) -> Agent:
    if tenancy.current() is not None:  # hosted user: tenant-specific safe tool registry and quota
        registry = hosted.hosted_tools()
        if review_only:
            registry = {n: t for n, t in registry.items()
                        if n in STUDIO_REVIEW_TOOLS and t.level == "safe"}
        return Agent(tools=registry, desktop=False, client="web", workspace=None, meter=meter, agent_id=agent_id,
                     active_agents=active_agents, session=session)
    tl = tools_mod.build(desktop=desktop, extra=MCP_TOOLS, local_apps=local_apps)
    if coding_budget is not None:
        # V53: fail-closed registry for bounded coding. None of the general
        # shell, app, memory, network, file-write, remote-share or expansion
        # tools can be called, even if the model invents their names or the
        # user's global approval mode is "auto".
        from mewlith.developer_coding_budget import READ_ONLY
        from mewlith.developer_agent_patch import patch_tool, create_tool
        tl = {name: tool for name, tool in tl.items()
              if name in READ_ONLY and tool.level == "safe"}
        transaction = patch_tool()
        tl[transaction.name] = transaction
        create_transaction = create_tool()
        tl[create_transaction.name] = create_transaction
    if review_only:
        # Do not rely on auto_deny alone: global approval_mode=auto may bypass
        # the approval callback. Removing tools from the registry makes writes,
        # shell access, publishing, deployment and installations unavailable.
        tl = {n: t for n, t in tl.items()
              if n in STUDIO_REVIEW_TOOLS and t.level == "safe"}
    return Agent(tools=tl, desktop=desktop and not review_only, client=client,
                 workspace=workspace, meter=meter, coding_budget=coding_budget,
                 agent_id=None if coding_budget is not None else agent_id,
                 active_agents=active_agents, session=session)


def _local(request: Request) -> bool:
    """A client on this computer in single-user mode (hosted mode never trusts loopback)."""
    return not tenancy.multiuser() and _is_loopback(request)


def _local_apps_ok(request: Request, client: str) -> bool:
    """Local apps (ffmpeg, Photoshop, …) only for clients on this computer, never the LAN/mobile app."""
    return _local(request) and client not in ("mobile", "routine")


def _owner(request: Request) -> str | None:
    """Hosted mode: the signed-in user's id (tasks are filtered by it). Local mode: None (all tasks)."""
    if tenancy.multiuser():
        return request.state.user.id
    return None


def _hosted_gate(request: Request) -> Any:
    """Hosted mode: refuse to start AI work when the user is over quota or running too many tasks."""
    if not tenancy.multiuser():
        return None
    user = request.state.user
    q = accounts.quota(user)
    if q["blocked"]:
        raise HTTPException(429, {"message": accounts.limit_message(q), "quota": q})
    if TASKS.running(user.id) >= int(accounts.get_setting("max_tasks_per_user")):
        raise HTTPException(429, "you already have the maximum number of runs going - wait or stop one")
    return accounts.Meter(user.id)


TASKS = TaskManager(_agent_factory)
SCHEDULER: routines_mod.Scheduler | None = None


def routine_runner(prompt: str) -> dict[str, Any]:
    task = TASKS.start([{"role": "user", "content": prompt}], source="routine", auto_deny=True,
                       agent_kwargs={"desktop": False, "client": "routine"})
    done = TASKS.wait(task.id, timeout=1800)
    res = (done.result if done else None) or {"text": "timed out", "stopped": "error"}
    return {**res, "task_id": task.id}


MAX_UPLOAD = 50 * 1024 * 1024
# Largest request body the server will buffer: twice the largest legitimate upload
# (a 50 MB file is ~67 MB base64-encoded JSON). Anything bigger is refused with 413
# before it is read; see the Content-Length check in guard() and _BodyLimitMiddleware.
MAX_REQUEST_BODY = MAX_UPLOAD * 2


LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
EXPENSIVE = ("/api/agent", "/api/chat", "/api/conversations/chat", "/api/screen/explain", "/api/doctor", "/api/local/doctor", "/api/ai/models", "/api/media/test", "/api/media/catalog", "/api/free/test", "/api/freellmapi/test", "/api/freellmapi/models", "/v1/chat/completions",
             "/api/visual/studio/preview", "/api/visual/studio/export", "/api/visual/studio/generate",
             "/api/visual/studio/repair", "/api/visual/studio/ai-review",
             "/api/visual/studio/animation-preview",
             "/api/visual/studio/document/export",
             "/api/documents/open", "/api/documents/export", "/api/documents/preflight", "/api/documents/replace-copy",
             "/api/documents/ai/review", "/api/documents/write/ai", "/api/documents/docx/structure", "/api/documents/docx/revise",
             "/api/documents/research/query", "/api/research/studio/query", "/api/research/studio/save",
             "/api/research/studio/discovery/search", "/api/research/studio/discovery/verify-doi",
             "/api/research/studio/discovery/save-doi", "/api/research/studio/discovery/capture-page",
             "/api/research/studio/compare/prepare", "/api/research/studio/compare/preview",
             "/api/research/studio/compare/save",
             "/api/research/studio/publish/preflight", "/api/research/studio/publish/export",
             "/api/research/studio/publish/save-draft",
             "/api/research/studio/ai/generate", "/api/research/studio/ai/save-review",
             "/api/research/studio/handoff/preview", "/api/research/studio/handoff/save",
             "/api/research/studio/acceptance/audit", "/api/research/studio/acceptance/snapshot",
             "/api/research/studio/acceptance/verify", "/api/research/studio/acceptance/stage",
             "/api/research/studio/portable/create", "/api/research/studio/portable/inspect",
             "/api/research/studio/portable/stage", "/api/research/studio/portable/download",
             "/api/spreadsheets/import", "/api/spreadsheets/export", "/api/spreadsheets/calculate", "/api/spreadsheets/invoice/export", "/api/spreadsheets/commercial/export", "/api/spreadsheets/finance/export", "/api/spreadsheets/ai/review", "/api/spreadsheets/release/create", "/api/spreadsheets/release/restore", "/api/documents/recovery/save", "/api/documents/recovery/load",
             "/api/documents/quality/audit", "/api/director/storyboard/render", "/api/director/storyboard/preview",
             "/api/director/storyboard/visuals", "/api/director/storyboard/regenerate",
             "/api/director/storyboard/quickstart")
_HITS: dict[tuple[str, str], deque] = {}
_HITS_LOCK = threading.Lock()


def new_launch_token(ttl: float = 600) -> str:
    """A one-time token that turns into the session cookie when the UI is opened with ?launch=."""
    tok = secrets.token_urlsafe(32)
    with _LAUNCH_LOCK:
        now = time.time()
        for k in [k for k, exp in _LAUNCH.items() if exp < now]:
            _LAUNCH.pop(k, None)
        _LAUNCH[tok] = now + ttl
    return tok


def _use_launch_token(tok: str) -> bool:
    fixed = config.env("MEWLITH_LAUNCH_TOKEN")  # set by the desktop shell; valid for this process only
    if fixed and len(fixed) >= 24 and hmac.compare_digest(tok, fixed):
        return True
    with _LAUNCH_LOCK:
        exp = _LAUNCH.pop(tok, None)
    return bool(exp and exp >= time.time())


PLATFORM_HOST_VARS = ("RENDER_EXTERNAL_HOSTNAME", "KOYEB_PUBLIC_DOMAIN", "SPACE_HOST")


def _allowed_hosts() -> set[str]:
    extra = {h.strip().lower() for h in (config.env("MEWLITH_ALLOWED_HOSTS", "") or "").split(",") if h.strip()}
    # public host names that free hosts set for you (Render, Koyeb, Hugging Face Spaces)
    for var in PLATFORM_HOST_VARS:
        v = (config.env(var, "") or "").strip().lower()
        if v:
            extra.add(_host_name(v.split("://")[-1].split("/")[0]))
    return LOCAL_HOSTS | extra


def _host_name(hostport: str) -> str:
    hp = (hostport or "").strip().lower()
    if hp.startswith("["):
        return hp.split("]")[0] + "]"
    return hp.rsplit(":", 1)[0] if hp.count(":") == 1 else hp


def _origin_ok(origin: str, host_header: str) -> bool:
    origin = origin.strip().lower()
    extra = {o.strip().lower() for o in (config.env("MEWLITH_ALLOWED_ORIGINS", "") or "").split(",") if o.strip()}
    if origin in extra:
        return True
    if not origin.startswith("http://") and not origin.startswith("https://"):
        return False
    netloc = origin.split("://", 1)[1].rstrip("/")
    if netloc != (host_header or "").strip().lower():
        return False
    name = _host_name(netloc)
    return name in _allowed_hosts() or (lan_access.enabled() and lan_access.is_private_client(name.strip("[]")))


def _bearer_ok(request: Request) -> bool:
    if tenancy.multiuser():
        return False  # hosted mode: people sign in with accounts, there is no master token
    api_tok = config.env("MEWLITH_API_TOKEN")
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    return bool(api_tok and bearer and hmac.compare_digest(bearer, api_tok))


def _rate_limited(client: str, path: str) -> bool:
    try:
        per_min = int(config.env("MEWLITH_RATE_LIMIT", "600") or 600)
    except ValueError:
        per_min = 600
    if per_min <= 0:
        return False
    bucket, limit = ("expensive", max(5, per_min // 20)) if path.startswith(EXPENSIVE) or path.endswith("/run") \
        else ("all", per_min)
    now = time.monotonic()
    with _HITS_LOCK:
        q = _HITS.setdefault((client, bucket), deque())
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
    return False


class _BodyTooLarge(Exception):
    pass


class _BodyLimitMiddleware:
    """Cap request bodies while they stream in, before Starlette buffers them.

    A body with no Content-Length (chunked upload) would otherwise be read in full
    before any endpoint sees it; one oversized body can exhaust server memory.
    Raises once the cap is passed; FastAPI turns the aborted read into a 400 for
    JSON endpoints, while a declared Content-Length is refused with 413 in guard().
    Either way the body is never buffered past the cap.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        total = 0

        async def capped_receive():
            nonlocal total
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > MAX_REQUEST_BODY:
                    raise _BodyTooLarge()
            return message

        try:
            await self.app(scope, capped_receive, send)
        except _BodyTooLarge:
            response = JSONResponse({"detail": "request body too large"}, status_code=413)
            await response(scope, receive, send)


async def guard(request: Request, call_next):
    tenancy.set_current(None)  # never inherit a tenant; _authorise sets it per request
    # Reject an oversized declared body before anything buffers it: Starlette only
    # parses the JSON body inside the endpoint, so without this a single huge upload
    # balloons server memory first and is rejected only afterwards. Chunked bodies
    # (no Content-Length) are capped by _BodyLimitMiddleware below.
    if request.method in ("POST", "PUT", "PATCH"):
        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > MAX_REQUEST_BODY:
                    return JSONResponse({"detail": "request body too large"}, status_code=413)
            except ValueError:
                pass
    origin = request.headers.get("origin")
    # hosted mode: the desktop/phone apps' own pages may call a few sign-in paths (no cookies), see hosted.CORS_PATHS
    cors = origin is not None and tenancy.multiuser() and hosted.cors_allowed(origin, request.url.path)
    if tenancy.multiuser():
        if not hosted.path_allowed(request.method, request.url.path) and not (cors and request.method == "OPTIONS"):
            return JSONResponse({"detail": "not available on this hosted Mewlith server"}, status_code=404)
    elif hosted.is_hosted_only(request.url.path):  # local mode has no accounts
        return JSONResponse({"detail": "only in hosted mode (MEWLITH_MODE=multiuser)"}, status_code=404)
    host = request.headers.get("host", "")
    client = request.client.host if request.client else ""
    if not tenancy.multiuser() and not _is_loopback(request):
        # Reject non-private direct socket peers. Local mode ignores forwarded
        # headers; private addresses alone cannot prove same-Wi-Fi membership.
        if not lan_access.is_private_client(client):
            return JSONResponse({"detail": "only your own network can reach this server"}, status_code=403)
        # Only the pairing page and its exact static script are available
        # before pairing; never make the rest of the app's assets public.
        pairing_request = lan_access.enabled() and (
            (request.method in ("GET", "HEAD") and request.url.path in ("/pair", "/static/lan-pair.js"))
            or (request.method == "POST" and request.url.path == "/api/lan/pair")
        )
        health_request = request.method in ("GET", "HEAD") and request.url.path == "/api/health"
        if not (pairing_request or health_request) and not _lan_ok(request) and not _bearer_ok(request):
            return JSONResponse({"detail": "pair this phone first"}, status_code=401)
    # DNS rebinding: a web page that re-points its domain at 127.0.0.1 still sends its own Host header.
    lan_host = lan_access.enabled() and lan_access.is_private_client(_host_name(host).strip("[]"))
    if _host_name(host) not in _allowed_hosts() and not lan_host and not _bearer_ok(request):
        return JSONResponse({"detail": "unexpected Host header"}, status_code=421)
    if cors and request.method == "OPTIONS":
        return Response(status_code=204, headers=hosted.cors_headers(origin, preflight=True))  # type: ignore[arg-type]
    # CSRF / cross-site requests: only this server's own pages (or configured origins) may call it.
    if origin is not None and not cors and not _origin_ok(origin, host) and not _bearer_ok(request):
        return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
    if request.url.path.startswith(("/api/", "/v1/")) and _rate_limited(request.client.host if request.client else "?",
                                                               request.url.path):
        return JSONResponse({"detail": "too many requests - slow down"}, status_code=429,
                            headers={"Retry-After": "10"})
    response = await call_next(request)
    if cors:
        response.headers.update(hosted.cors_headers(origin))  # type: ignore[arg-type]
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), payment=(), usb=()")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    elif request.url.path.startswith("/static/"):
        # Revalidate on every load (cheap: ETag / 304). Without it a browser or the app's WebView may keep serving
        # an old copy of an un-versioned module (icons.js, copy.js, shell.js...) after an upgrade, so the window
        # could look like the previous release (old name, old logo) until the cache happens to expire.
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


def _is_loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    if host in ("testclient", "localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _desktop_shell(request: Request) -> bool:
    return "desktop" in (request.cookies.get("mewlith_shell"), request.cookies.get(legacy.LEGACY_SHELL_COOKIE))


def _session_ok(request: Request) -> bool:
    # AutoMoto-era apps and VS Code extensions still send the old header name
    tok = request.headers.get("x-mewlith-token", "") or request.headers.get(legacy.LEGACY_TOKEN_HEADER, "")
    if tok and hmac.compare_digest(tok, SESSION_TOKEN):
        return True
    cookie = request.cookies.get(COOKIE, "")
    if cookie and hmac.compare_digest(cookie, SESSION_TOKEN):
        # Cookie auth is for the browser UI only: state-changing calls must come from our own page.
        if request.method in ("GET", "HEAD"):
            return True
        origin = request.headers.get("origin")
        return bool(origin) and _origin_ok(origin, request.headers.get("host", ""))
    return False


def _lan_ok(request: Request) -> bool:
    """A paired phone on a private network. Public clients are never accepted."""
    client = request.client.host if request.client else ""
    if tenancy.multiuser() or _is_loopback(request) or not lan_access.is_private_client(client):
        return False
    if not lan_access.device_for_token(request.cookies.get(lan_access.COOKIE, "")):
        return False
    if request.method in ("GET", "HEAD"):
        return True
    origin = request.headers.get("origin")
    return bool(origin) and _origin_ok(origin, request.headers.get("host", ""))


def _authorise(request: Request, *, local_only: bool = False) -> None:
    if tenancy.multiuser():
        if local_only:
            raise HTTPException(403, "not available on a hosted Mewlith server")
        # Studio tools call endpoints with a synthetic request. Accept it only when this
        # task already belongs to a signed-in tenant. HTTP clients cannot set the flag.
        if getattr(request.state, "mewlith_agent_call", False):
            tenant = tenancy.current()
            if tenant is None:
                raise HTTPException(403, "hosted studio tools need a signed-in session")
            request.state.user = tenant
            account = accounts.get_user(tenant.id)
            if account is not None:
                hosted.block_until_password_changed(request, account)
            return
        user = hosted.authenticate(request)
        hosted.block_until_password_changed(request, user)
        return
    if _is_loopback(request):
        if _session_ok(request) or _bearer_ok(request):
            return
        raise HTTPException(403, "missing session token (open the UI with the link `mewlith serve` printed, "
                                 "or run `python -m mewlith open`)")
    if local_only:
        raise HTTPException(403, "desktop tools are only available on this computer")
    if _lan_ok(request):
        return
    if not lan_access.is_private_client(request.client.host if request.client else ""):
        raise HTTPException(403, "remote access is only for your own network")
    api_tok = config.env("MEWLITH_API_TOKEN")
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not api_tok or not hmac.compare_digest(bearer, api_tok):
        raise HTTPException(401, "remote access needs Authorization: Bearer <MEWLITH_API_TOKEN>")


class ChatIn(BaseModel):
    messages: list[dict[str, Any]] = Field(..., min_length=1, max_length=60)
    prefer: str | None = None
    model: str | None = Field(None, max_length=160)
    need_vision: bool = False
    keys: dict[str, str] | None = None  # BYOK, per request only
    client: str = "web"  # web | desktop | mobile | cli


class RecommendIn(BaseModel):
    task: str = ""
    has_image: bool = False
    keys: dict[str, str] | None = None
    only: str | None = None   # /api/doctor: test one provider (the per-provider Test button)


class ExecuteIn(BaseModel):
    action: dict[str, Any]
    confirmed: bool = False


class ScreenIn(BaseModel):
    question: str = "What's on my screen? Summarise it and point out anything I should act on."
    prefer: str | None = None
    keys: dict[str, str] | None = None
    confirmed: bool = False


def _count_images(messages: list[dict[str, Any]]) -> int:
    n = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            n += sum(1 for p in c if isinstance(p, dict) and p.get("type") == "image_url")
    return n


def _run_chat(messages, *, prefer, need_vision, keys, client, desktop: bool, meter: Any = None,
              model: str | None = None) -> dict[str, Any]:
    msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
    learnt = []
    if msgs and msgs[-1].get("role") == "user":
        from mewlith import automemory

        try:
            learnt = automemory.learn(Memory(), automemory.user_text(msgs[-1].get("content")), source="chat")
        except Exception:
            learnt = []
    t0 = time.monotonic()
    try:
        ans = ask(msgs, need_vision=need_vision, prefer=prefer, keys=keys, model=model,
                  system=system_prompt(desktop=desktop, client=client))
    except NoProviderError as exc:
        raise HTTPException(400, str(exc)) from None
    except AllProvidersFailed as exc:
        if meter:
            meter.add(time.monotonic() - t0, requests=1, kind="chat", detail="failed")
        return JSONResponse(status_code=502, content={"error": str(exc), "tried": exc.tried, "error_info": exc.structured()})  # type: ignore[return-value]
    if meter:
        chars = sum(len(m["content"]) if isinstance(m.get("content"), str) else 2000 for m in msgs) + len(ans.text)
        meter.add(time.monotonic() - t0, requests=1, tokens=chars // 4, kind="chat", detail=f"{ans.provider}/{ans.model}")
    text, actions = split_actions(ans.text) if desktop else (ans.text, [])
    return {**ans.as_dict(), "text": text, "actions": actions, "learnt": learnt}


class CodingRunIn(BaseModel):
    """V52 developer-only limits tied to a current, source-verified V50 plan."""
    plan_id: str = Field(..., min_length=64, max_length=64)
    request: str = Field(..., min_length=5, max_length=2000)
    max_steps: int = Field(8, ge=1, le=12)
    max_operations: int = Field(20, ge=1, le=30)
    max_seconds: int = Field(300, ge=30, le=600)


class AgentIn(BaseModel):
    messages: list[dict[str, Any]] | None = Field(None, max_length=60)
    workspace: str | None = Field(None, max_length=1024)  # an allowed folder to work in (VS Code project)
    conversation_id: str | None = None  # GUI: server keeps the history
    message: Any = None  # GUI: the new user message (str or content parts)
    prefer: str | None = None
    model: str | None = Field(None, max_length=160)  # tried first on prefer, for chat and assistant steps
    keys: dict[str, str] | None = None  # BYOK, kept only for the task's lifetime
    client: str = "web"
    max_steps: int | None = Field(None, ge=1, le=50)
    coding: CodingRunIn | None = None  # local-only, plan-bound V52 session
    agent: str | None = Field(None, max_length=40)  # force one agent (agents.py id or name) for this run
    agents: list[str] | None = Field(None, max_length=12)  # active agents; None = the project's saved selection
    session: str | None = Field(None, max_length=120)  # suggestion de-dupe key (defaults to the conversation)


class ChatConvIn(BaseModel):
    conversation_id: str
    message: Any
    prefer: str | None = None
    model: str | None = Field(None, max_length=160)
    keys: dict[str, str] | None = None
    client: str = "web"


class ConvIn(BaseModel):
    title: str = "New chat"
    mode: str = "agent"


class ConvPatch(BaseModel):
    title: str | None = None
    mode: str | None = None


class SkillIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=50_000)
    description: str = ""


class RoutinePatch(BaseModel):
    schedule: str | None = None
    prompt: str | None = None
    enabled: bool | None = None


class ApproveIn(BaseModel):
    call_id: str
    approve: bool


class FactIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    tags: str = ""


class RoutineIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    schedule: str = Field(..., min_length=3, max_length=80)
    prompt: str = Field(..., min_length=1, max_length=4000)


CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
       # V44 live preview: only apps the user started, on this computer's loopback address.
       "frame-src 'self' http://127.0.0.1:* http://localhost:*; "
       "form-action 'self'")


LOCKED_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Mewlith - locked</title>
<meta name="viewport" content="width=device-width, initial-scale=1"><style>body{font:16px system-ui;background:#0b0f14;
color:#e6edf3;display:grid;place-items:center;min-height:100vh;margin:0}main{max-width:520px;padding:24px}
code{background:#161b22;padding:2px 6px;border-radius:6px}</style></head><body><main><h1>🔒 Mewlith is locked</h1>
<p>For your safety this page only opens from the one-time link Mewlith gives you.</p>
<p>Use the link printed by <code>python -m mewlith serve</code>, or run <code>python -m mewlith open</code>.</p>
</main></body></html>"""


def _check_message(message: Any) -> None:
    if isinstance(message, str):
        if not message.strip():
            raise HTTPException(422, "empty message")
        return
    if not isinstance(message, list) or not message:
        raise HTTPException(422, "message must be text or a list of content parts")
    if _count_images([{"content": message}]) > MAX_IMAGES:
        raise HTTPException(413, f"max {MAX_IMAGES} images per request")


def _saver(conv_id: str):
    def save(task) -> None:
        res = task.result or {}
        meta = {"provider": res.get("provider"), "model": res.get("model"), "steps": res.get("steps"),
                "stopped": res.get("stopped") or task.status, "task_id": task.id, "mode": "agent",
                "events": [e for e in task.events if e.get("type") != "delta"]}
        Conversations().add_message(conv_id, "assistant", res.get("text") or "(no answer)", meta)
    return save


def max_upload() -> int:
    if tenancy.multiuser():
        try:
            mb = float(config.env("MEWLITH_HOSTED_MAX_UPLOAD_MB", "20") or 20)
        except ValueError:
            mb = 20
        return int(max(1, min(mb, MAX_UPLOAD / 1048576)) * 1048576)
    return MAX_UPLOAD


def _dir_size(root: Path, cap: int = 200_000) -> int:
    total, n = 0, 0
    for p in root.rglob("*"):
        n += 1
        if n > cap:
            break
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            pass
    return total
