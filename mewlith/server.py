"""Local web API + browser UI for Mewlith v5 (the shared "brain" for every client).

Security model
--------------
* Binds to 127.0.0.1 by default.
* Browser requests must carry the per-launch session token that is injected into the
  served page (``X-Mewlith-Token``), so other websites can't drive your local API.
* Local mode defaults to loopback. Optional private network access requires explicit
  enablement and a paired phone cookie or a configured API bearer token.
  Local-mode network decisions use the actual socket peer, not proxy headers.
* Desktop actions and screen capture are loopback-only and always need ``confirmed: true``.
* BYOK keys sent by a client are used for that request / agent task only - never stored,
  logged or echoed back in task events.
* Agent runs are background tasks; risky tool calls pause until approved via
  ``POST /api/tasks/{id}/approve``.

The handlers live in ``mewlith.routes`` (MEW-02); this module is the app
factory, middleware wiring, the run tail and the re-export surface that
production code and tests already import from ``mewlith.server``. Mutable
state (``TASKS``, ``ask``, ``SCHEDULER``, ``MAX_REQUEST_BODY``) is canonical
in ``mewlith.routes._common`` and delegated below, so rebinding it there is
seen here and by every handler.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import ipaddress
import time  # re-exported: tests patch server.time.monotonic
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from mewlith import CODENAME, __version__, accounts, brand, config, policy, sandbox, studio_queue, tenancy
from mewlith import mcp as mcp_mod
from mewlith import routines as routines_mod
from mewlith.routes import _common
from mewlith.routes import api_forge, auth, chat, doctor, enterprise_license, files, hindsight, lan, library, local, settings, studios
from mewlith.routes._common import (  # noqa: F401  (re-export surface)
    COOKIE, CSP, EXPENSIVE, LOCAL_HOSTS, LOCKED_PAGE, MAX_IMAGES, MAX_UPLOAD,
    MCP_ERRORS, MCP_TOOLS, PLATFORM_HOST_VARS, SESSION_TOKEN, STUDIO_REVIEW_TOOLS,
    WEB_DIR, AgentIn, ApproveIn, ChatConvIn, ChatIn, CodingRunIn, ConvIn, ConvPatch,
    ExecuteIn, FactIn, RecommendIn, RoutineIn, RoutinePatch, ScreenIn, SkillIn,
    _BodyLimitMiddleware, _BodyTooLarge, _CODING_START_LOCK, _HITS, _HITS_LOCK,
    _LAUNCH, _LAUNCH_LOCK, _agent_factory, _allowed_hosts, _authorise, _bearer_ok,
    _check_message, _count_images, _desktop_shell, _dir_size, _host_name,
    _hosted_gate, _is_loopback, _local, _local_apps_ok, _origin_ok, _owner,
    _rate_limited, _run_chat, _saver, _session_ok, _use_launch_token, guard,
    max_upload, new_launch_token, routine_runner,
)
from mewlith.conversations import Conversations  # noqa: F401  (re-export: studio_agent_bridge)
from mewlith.routes.files import _next_upload_path  # noqa: F401  (re-export)
from mewlith.static_assets import VersionedStaticFiles

# Names delegated to _common on every access, so rebinding them there (the
# patch site for tests, and where run() sets the scheduler) is seen here.
_DELEGATED = frozenset({"TASKS", "ask", "SCHEDULER", "MAX_REQUEST_BODY"})


def __getattr__(name: str) -> Any:
    if name in _DELEGATED:
        return getattr(_common, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *_DELEGATED})


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _common.TASKS.init()
    studio_queue.init()
    yield


def create_app() -> FastAPI:
    """Build the app: lazy external studio groups first, middleware, then the split routers and static files."""
    # Swagger UI loads scripts from a CDN, so it is off unless you opt in (MEWLITH_API_DOCS=1).
    docs = config.env("MEWLITH_API_DOCS", "") in ("1", "true", "yes")
    app = FastAPI(title=brand.name(), version=__version__, docs_url="/api/docs" if docs else None,
                  redoc_url=None, openapi_url="/api/openapi.json" if docs else None,
                  lifespan=_lifespan)
    studios.register_external(app)  # lazy studio family groups (imported on first request)
    # Middleware order is preserved from the pre-split server: the body cap is
    # added first and the guard second, so the guard stays the outer layer.
    app.add_middleware(_BodyLimitMiddleware)
    app.middleware("http")(guard)
    for module in (auth, lan, doctor, settings, chat, studios, local, library, hindsight, files, api_forge, enterprise_license):
        app.include_router(module.router)
    app.mount("/static", VersionedStaticFiles(directory=WEB_DIR / "static", version=__version__), name="static")
    def _lazy_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        from fastapi.openapi.utils import get_openapi

        expanded: list[Any] = []
        for route in app.routes:
            if isinstance(route, studios.LazyStudioGroup):
                expanded.extend(route.ensure_loaded().routes)
            else:
                expanded.append(route)
        app.openapi_schema = get_openapi(
            title=app.title,
            version=app.version,
            openapi_version=app.openapi_version,
            description=app.description,
            routes=expanded,
        )
        return app.openapi_schema

    app.openapi = _lazy_openapi  # type: ignore[method-assign]
    return app


app = create_app()


def check_port(host: str, port: int) -> None:
    """Fail early with a clear message when the port is taken (usually Mewlith is already running)."""
    import socket

    fam = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(fam, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: don't share a port someone else holds
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # like uvicorn: ignore TIME_WAIT leftovers from a restart, still fails if something listens
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as exc:
            raise SystemExit(f"Port {port} on {host} is already in use ({exc.strerror or exc}). Mewlith may already "
                             f"be running - try `mewlith open` - or start on another port: "
                             f"`mewlith serve --port {port + 1}`.") from None


def session_file() -> Path:
    from mewlith import home

    return home.home() / "session.json"


def write_session_file(url: str, port: int) -> None:
    """Let local clients (VS Code extension, ``mewlith open``) find this server and its token.
    The file is readable by this user only (0600 on macOS/Linux; the user profile ACL on Windows)."""
    import json
    import os

    p = session_file()
    data = json.dumps({"url": url, "port": port, "token": SESSION_TOKEN, "pid": os.getpid(), "version": __version__})
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(data)
    try:
        os.chmod(p, 0o600)
    except OSError:  # pragma: no cover
        pass

def remove_session_file() -> None:
    import json

    p = session_file()
    try:
        if json.loads(p.read_text(encoding="utf-8")).get("token") == SESSION_TOKEN:
            p.unlink()
    except (OSError, ValueError):
        pass


def _is_unspecified_address(host: str) -> bool:
    """Identify a wildcard address for the displayed URL, not for binding."""
    try:
        return ipaddress.ip_address(host).is_unspecified
    except ValueError:
        return False


def run(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    import threading
    import webbrowser

    import uvicorn

    if tenancy.multiuser():
        check_port(host, port)
        return run_hosted(host, port)
    from mewlith import lan_access
    if host not in ("127.0.0.1", "localhost", "::1") and not config.env("MEWLITH_API_TOKEN") \
            and not lan_access.enabled():
        raise SystemExit("Refusing to listen on a network interface: turn on phone access in "
                         "Settings first, or set MEWLITH_API_TOKEN.")
    check_port(host, port)
    wildcard = _is_unspecified_address(host)
    display_host = "127.0.0.1" if wildcard else host
    url = f"http://{display_host}:{port}/"
    launch = f"{url}?launch={new_launch_token(ttl=3600)}"
    write_session_file(url, port)
    print(f"{brand.name()} {__version__} is ready: {url}", flush=True)
    ssl_kwargs: dict[str, Any] = {}
    lan_scheme = "http"
    if wildcard and lan_access.enabled():
        if lan_access.tls_enabled():
            try:
                cert_info = lan_access.ensure_tls_cert()
                ssl_kwargs = {"ssl_certfile": cert_info["cert_path"], "ssl_keyfile": cert_info["key_path"]}
                lan_scheme = "https"
                fp = cert_info["fingerprint"]
                print(f"Phone HTTPS enabled · cert SHA-256: {fp}", flush=True)
            except Exception as exc:
                print(f"WARNING: Could not initialise LAN HTTPS ({exc}); falling back to plain HTTP.", flush=True)
        else:
            print("WARNING: Phone LAN access is using plain HTTP. Enable LAN HTTPS in Settings > Phone to encrypt traffic.", flush=True)
        for ip in lan_access.lan_addresses():
            print(f"Phone (same Wi-Fi): {lan_scheme}://{ip}:{port}/pair  - pair in Settings > Phone", flush=True)
    print(f"Open (one-time link): {launch}", flush=True)
    tools, errors = mcp_mod.connect_all()
    _common.MCP_TOOLS[:] = tools
    _common.MCP_ERRORS[:] = errors
    if tools:
        print(f"MCP: {len(tools)} tool(s) connected")
    for e in errors:
        print(f"MCP error: {e}")
    _common.SCHEDULER = routines_mod.Scheduler(routine_runner)
    _common.SCHEDULER.start()
    print(f"Workspace: {sandbox.root()}  ·  sandbox: {sandbox.mode()}  ·  approvals: {policy.mode()}  ·  routines: on", flush=True)
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(launch)).start()
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning", server_header=False,
                    proxy_headers=False, **ssl_kwargs)
    finally:
        remove_session_file()


def run_hosted(host: str, port: int) -> None:
    """Hosted mode: accounts and quotas, no launch link, no MCP servers, no routines, no desktop."""
    import uvicorn

    accounts.prune()
    hosts = sorted(_allowed_hosts() - LOCAL_HOSTS)
    print(f"{brand.name()} {__version__} is ready: hosted (multi-user) mode on {host}:{port}", flush=True)
    shown = "/setup"
    if host not in ("0.0.0.0", "::"):  # nosec B104 - choosing a log URL, not binding
        shown_host = "127.0.0.1" if host == "localhost" else host
        shown = f"http://{shown_host}:{port}/setup"
    for line in accounts.startup_admin_access(shown):
        print(line, flush=True)
    st = accounts.settings()
    print(f"Sign-up: {st['signup']}  ·  default quota: {st['default_quota_minutes']:g} min per "
          f"{'day' if st['period_days'] == 1 else str(st['period_days']) + ' days'}  ·  allowed hosts: "
          f"{', '.join(hosts) or '(local only - set MEWLITH_ALLOWED_HOSTS=your.domain)'}", flush=True)
    if config.env("MEWLITH_NET_ALLOW_CIDRS"):
        print("WARNING: MEWLITH_NET_ALLOW_CIDRS is set - hosted users can reach those private networks.", flush=True)
    fwd = config.env("MEWLITH_FORWARDED_ALLOW_IPS", "127.0.0.1") or "127.0.0.1"
    uvicorn.run(app, host=host, port=port, log_level="warning", server_header=False, proxy_headers=True,
                forwarded_allow_ips=fwd)
