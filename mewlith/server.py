"""Local web API + browser UI for Mewlith v5 (the shared "brain" for every client).

Security model
--------------
* Binds to 127.0.0.1 by default.
* Browser requests must carry the per-launch session token that is injected into the
  served page (``X-Mewlith-Token``), so other websites can't drive your local API.
* Non-loopback clients (e.g. the mobile app on your LAN) must send
  ``Authorization: Bearer $MEWLITH_API_TOKEN``; without that env var remote access is off.
* Desktop actions and screen capture are loopback-only and always need ``confirmed: true``.
* BYOK keys sent by a client are used for that request / agent task only - never stored,
  logged or echoed back in task events.
* Agent runs are background tasks; risky tool calls pause until approved via
  ``POST /api/tasks/{id}/approve``.
"""

from __future__ import annotations

from mewlith import brand  # product display name (one place)

import base64
import hmac
import ipaddress
import secrets
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from mewlith import CODENAME, __version__, accounts, config, hosted, legacy, policy, sandbox, tenancy
from mewlith import mcp as mcp_mod
from mewlith import routines as routines_mod
from mewlith import settings as settings_mod
from mewlith.conversations import Conversations
from mewlith import skills as skills_mod
from mewlith import tools as tools_mod
from mewlith.agent import split_actions, system_prompt
from mewlith.desktop import OS_LABEL, TOOLS, execute
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.static_assets import VersionedStaticFiles
from mewlith.router import AllProvidersFailed, NoProviderError, ask, classify_task, recommend_provider, status
from mewlith.tasks import TaskManager

WEB_DIR = Path(__file__).parent / "web"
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


# Swagger UI loads scripts from a CDN, so it is off unless you opt in (MEWLITH_API_DOCS=1).
_DOCS = config.env("MEWLITH_API_DOCS", "") in ("1", "true", "yes")
app = FastAPI(title=brand.name(), version=__version__, docs_url="/api/docs" if _DOCS else None,
              redoc_url=None, openapi_url="/api/openapi.json" if _DOCS else None)
app.include_router(hosted.router)  # hosted-mode auth/admin API (only reachable when MEWLITH_MODE=multiuser)
from mewlith import visual_studio
app.include_router(visual_studio.router)  # authenticated, per-workspace visual editor
from mewlith import developer_studio
app.include_router(developer_studio.router)  # V1 local-only read-only trusted source explorer
from mewlith import developer_editor
app.include_router(developer_editor.router)  # V2 explicit, conflict-safe local source edits
from mewlith import developer_lifecycle
app.include_router(developer_lifecycle.router)  # V3 local-only file lifecycle and private recovery
from mewlith import developer_navigation
app.include_router(developer_navigation.router)  # V4 bounded source search and review-only replacements
from mewlith import developer_languages
app.include_router(developer_languages.router)  # V5 read-only language and framework intelligence
from mewlith import developer_lsp
app.include_router(developer_lsp.router)  # V6 explicit trusted LSP lifecycle and read-only code intelligence
from mewlith import developer_index
app.include_router(developer_index.router)  # V7 private bounded source symbol and lexical index
from mewlith import developer_grounding
app.include_router(developer_grounding.router)  # V49 read-only file-and-line evidence for coding help
from mewlith import developer_task_plan
app.include_router(developer_task_plan.router)  # V50 read-only pre-approval coding task plans
from mewlith import developer_safe_patch
app.include_router(developer_safe_patch.router)  # V51 explicit-preview small patches and conflict-safe undo
from mewlith import developer_safe_create
app.include_router(developer_safe_create.router)  # V54 no-clobber reviewed new-source creation
from mewlith import developer_adapters
app.include_router(developer_adapters.router)  # V8 explicit permissioned external toolchain & DAP adapter SDK
from mewlith import developer_latex
app.include_router(developer_latex.router)  # V9 read-only LaTeX thesis graph, completions and templates
from mewlith import developer_bibliography
app.include_router(developer_bibliography.router)  # V10 local citation preflight and explicit DOI registry verification
from mewlith import developer_texbuild
app.include_router(developer_texbuild.router)  # V11 consent-bound local TeX builds, ephemeral PDF previews and SyncTeX
from mewlith import developer_manuscripts, developer_research_transfer
app.include_router(developer_manuscripts.router)  # V12 read-only Typst/Quarto project intelligence
app.include_router(developer_research_transfer.router)  # V12 source-reverified review-only research manuscripts
from mewlith import developer_javascript
app.include_router(developer_javascript.router)  # V13 explicit JS/TS testing, typechecks and project-script workflows
from mewlith import developer_frontend
app.include_router(developer_frontend.router)  # V14 non-executing web UI, accessibility and sandboxed static preview
from mewlith import developer_sql, developer_data, studio_agent_bridge
app.include_router(developer_sql.router)  # V15 SQL read-only snapshots and migration preview
app.include_router(developer_data.router)  # V15 SQL dialect and GraphQL static inspection
app.include_router(studio_agent_bridge.router)  # shared central agent linkage across all five Studios
from mewlith import studio_queue as _studio_queue  # noqa: E402  # one queue shared by every studio
from mewlith import developer_php
app.include_router(developer_php.router)  # V16 PHP/WordPress security inspection and explicitly approved local tooling
from mewlith import developer_python
app.include_router(developer_python.router)  # V17 Python/uv/type checking and approved virtualenv tests
from mewlith import developer_go
app.include_router(developer_go.router)  # V18 Go workspaces, bounded build/test/vet/profile and gopls discovery
from mewlith import developer_rust
app.include_router(developer_rust.router)  # V19 Rust Cargo, Clippy, frozen builds, formatter and existing LSP/DAP
from mewlith import developer_native
app.include_router(developer_native.router)  # V20 C/C++ CMake, CTest, compiler and sanitiser evidence
from mewlith import developer_jvm
app.include_router(developer_jvm.router)  # V21 JDK, Maven, Gradle, JUnit and source compatibility evidence
from mewlith import developer_dotnet
app.include_router(developer_dotnet.router)  # V22 C#/.NET SDK, NuGet, MSBuild and tests
from mewlith import developer_android
app.include_router(developer_android.router)  # V23 Kotlin/JVM Android SDK, Compose, Gradle and emulator evidence
from mewlith import developer_swift
app.include_router(developer_swift.router)  # V24 Swift SwiftPM Xcode simulator build evidence and SourceKit-LSP discovery
from mewlith import developer_mobile
app.include_router(developer_mobile.router)  # V25 Flutter/Dart, React Native, locked package evidence and consented offline tasks
from mewlith import developer_shell
app.include_router(developer_shell.router)  # V26 Bash/Zsh/Fish/PowerShell/Batch inspection, syntax checks, literal fixtures
from mewlith import developer_run
app.include_router(developer_run.router)  # V41/V44 approved real runs, test results and loopback-only live preview
from mewlith import developer_git
app.include_router(developer_git.router)  # V45 local Git confined to the project; never pushes
from mewlith import git_auth
app.include_router(git_auth.router)  # V46-V48 PR 2: GitHub/GitLab sign-in, tokens only in the OS keychain
from mewlith import developer_remote
app.include_router(developer_remote.router)  # V46-V48 PR 3: share/get latest with a single-use credential, pre-push scan, .patch fallback
from mewlith import developer_pulls
app.include_router(developer_pulls.router)  # V46-V48 PR 4: draft pull/merge requests (click-only, never merges) and read-only checks
from mewlith import developer_polyglot
app.include_router(developer_polyglot.router)  # V37-V40: polyglot project map, API trace, safe rename, monorepo packages (static, never runs code)
from mewlith import developer_scripting
app.include_router(developer_scripting.router)  # V27 Ruby Lua Perl Groovy package and explicit toolchain adapters
from mewlith import developer_science
app.include_router(developer_science.router)  # V28 inert scientific data/notebooks and SHA-pinned R Julia Octave reproduction
from mewlith import developer_functional
app.include_router(developer_functional.router)  # V29 inert Scala F# Clojure projects and approved fixed fixtures
from mewlith import developer_beam
app.include_router(developer_beam.router)  # V30 inert Elixir Erlang Gleam and SHA-pinned fixed BEAM tool tasks
from mewlith import developer_logic
app.include_router(developer_logic.router)  # V31 static Haskell OCaml Lisp Scheme Prolog and approved local fixture tests
from mewlith import developer_emerging
app.include_router(developer_emerging.router)  # V35 Zig Nim Crystal Odin Mojo MoonBit inspection and bundled toolchain checks
from mewlith import developer_infra
app.include_router(developer_infra.router)  # V36 Terraform Nix Bicep CUE Dockerfile Kubernetes shader checks, never deploys
from mewlith import developer_ios
app.include_router(developer_ios.router)  # iPhone toolchain, local-only, upload only after the on-screen button
from mewlith import developer_phone
app.include_router(developer_phone.router)  # Android phone control over adb, local-only, on only after the on-screen button
from mewlith import developer_legacy
app.include_router(developer_legacy.router)  # V32 inert legacy source and approved compilation
from mewlith import developer_wasm
from mewlith import developer_review
app.include_router(developer_wasm.router)  # V33 inert WebAssembly source and component evidence
app.include_router(developer_review.router)  # Keep or Undo what one coding task changed
from mewlith import developer_debug
app.include_router(developer_debug.router)  # V42 DAP debugger host: breakpoints, stack, variables, watch, crash recovery, profiling
from mewlith import developer_devices
app.include_router(developer_devices.router)  # V43 device and simulator diagnostics, explicit verification, signing prerequisites
from mewlith import visual_documents
app.include_router(visual_documents.router)  # bounded multi-page drafts and PDF/PPTX exports
from mewlith import visual_brand_kits
app.include_router(visual_brand_kits.router)  # private validated reusable design brand kits
from mewlith import document_workspace
app.include_router(document_workspace.router)  # private document library and Office-backed drafts
from mewlith import document_ai
app.include_router(document_ai.router)  # explicitly requested, local-only AI document suggestions
from mewlith import document_rich
app.include_router(document_rich.router)  # authenticated non-destructive DOCX editing
from mewlith import document_research
app.include_router(document_research.router)  # source-verified, read-only local academic evidence
from mewlith import research_studio
app.include_router(research_studio.router)  # private research projects, source fingerprints and grounded evidence
from mewlith import research_plan
app.include_router(research_plan.router)  # V9 human-authored research plans (question decomposition, search strategy, source plan)
from mewlith import research_board
app.include_router(research_board.router)  # V10 cross-claim evidence board over saved comparisons
from mewlith import research_discovery
app.include_router(research_discovery.router)  # V2 SSRF-guarded scholarly lookup, DOI provenance and approved webpage imports
from mewlith import research_comparison
app.include_router(research_comparison.router)  # V3 source-audited manual evidence comparison
from mewlith import research_publishing
app.include_router(research_publishing.router)  # V4 source-checked Harvard/IEEE Office publication
from mewlith import research_ai
app.include_router(research_ai.router)  # V5 opt-in loopback-only grounded research suggestions
from mewlith import research_handoffs
app.include_router(research_handoffs.router)  # V6 verified cross-studio transfers with separate audit
from mewlith import research_acceptance
app.include_router(research_acceptance.router)  # V7 acceptance checks and private, non-destructive recovery
from mewlith import research_portable
app.include_router(research_portable.router)  # V8 encrypted portable recovery with isolated import
from mewlith import document_recovery
app.include_router(document_recovery.router)  # private, source-preserving recovery points
from mewlith import document_quality
app.include_router(document_quality.router)  # local no-write publication/structure acceptance checks
from mewlith import spreadsheet_workspace
app.include_router(spreadsheet_workspace.router)  # offline private spreadsheet/invoice workspace
from mewlith import spreadsheet_ai
app.include_router(spreadsheet_ai.router)  # V6 local-only spreadsheet intelligence and read-only audit
from mewlith import commercial_documents
app.include_router(commercial_documents.router)  # V4 private invoice, quotation and contact drafts
from mewlith import financial_intelligence
app.include_router(financial_intelligence.router)  # V5 private manual cash ledger and reports
from mewlith import business_workflows
app.include_router(business_workflows.router)  # V7 private review-only business workflow audit
from mewlith import invoice_processing
app.include_router(invoice_processing.router)  # Phase 2 invoice extraction, validation and approval
from mewlith import spreadsheet_release
app.include_router(spreadsheet_release.router)  # V8 private recovery, verification and readiness
from mewlith import director_storyboard
app.include_router(director_storyboard.router)  # Director PR 3: storyboard screen (local desktop only)


# -- request guard: Host / Origin checks, rate limits, security headers ------------------
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
EXPENSIVE = ("/api/agent", "/api/chat", "/api/conversations/chat", "/api/screen/explain", "/api/doctor", "/api/local/doctor", "/api/ai/models", "/api/media/test", "/api/media/catalog", "/api/free/test", "/v1/chat/completions",
             "/api/visual/studio/preview", "/api/visual/studio/export",
             "/api/visual/studio/repair", "/api/visual/studio/ai-review",
             "/api/visual/studio/animation-preview",
             "/api/visual/studio/document/export",
             "/api/documents/open", "/api/documents/export", "/api/documents/preflight", "/api/documents/replace-copy",
             "/api/documents/ai/review", "/api/documents/docx/structure", "/api/documents/docx/revise",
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
    return netloc == (host_header or "").strip().lower() and _host_name(netloc) in _allowed_hosts()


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


app.add_middleware(_BodyLimitMiddleware)


@app.middleware("http")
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
    # DNS rebinding: a web page that re-points its domain at 127.0.0.1 still sends its own Host header.
    if _host_name(host) not in _allowed_hosts() and not _bearer_ok(request):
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
    api_tok = config.env("MEWLITH_API_TOKEN")
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not api_tok or not hmac.compare_digest(bearer, api_tok):
        raise HTTPException(401, "remote access needs Authorization: Bearer <MEWLITH_API_TOKEN>")


class ChatIn(BaseModel):
    messages: list[dict[str, Any]] = Field(..., min_length=1, max_length=60)
    prefer: str | None = None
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


def _run_chat(messages, *, prefer, need_vision, keys, client, desktop: bool, meter: Any = None) -> dict[str, Any]:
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
        ans = ask(msgs, need_vision=need_vision, prefer=prefer, keys=keys,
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


@app.get("/", response_class=HTMLResponse)
def index(request: Request, launch: str | None = None, device_launch: str | None = None):
    base_headers = {"Content-Security-Policy": CSP, "Cache-Control": "no-store"}
    if tenancy.multiuser():
        if device_launch is not None:  # an app opening its window, signed in (accounts.device_launch_code)
            return hosted.open_device_window(request, device_launch, base_headers)
        got = hosted.current_user(request)
        if not got:
            html = (WEB_DIR / "login.html").read_text(encoding="utf-8").replace("__MEWLITH_VERSION__", __version__)
            return HTMLResponse(brand.fill(html), headers=base_headers)
        if got[0].must_change_password:
            return _auth_page("password.html", base_headers, csrf=got[1])
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        meta = (f'<meta name="mewlith-csrf" content="{got[1]}" />\n'
                '<meta name="mewlith-mode" content="multiuser" />\n')
        if _desktop_shell(request):
            meta += '<meta name="mewlith-shell" content="desktop" />\n'
        html = html.replace("__MEWLITH_VERSION__", __version__).replace("</title>", "</title>\n" + meta, 1)
        return HTMLResponse(brand.fill(html), headers=base_headers)
    if launch is not None:
        if not _is_loopback(request) or not _use_launch_token(launch):
            return HTMLResponse(LOCKED_PAGE, status_code=403, headers=base_headers)
        from fastapi.responses import RedirectResponse

        if request.headers.get("sec-fetch-site", "") in ("cross-site", "same-site") or request.query_params.get("app"):
            # opened by another site or the desktop app's own page: a redirect would carry that origin along
            # and the SameSite=Strict cookie would not be sent with it, so refresh from our own page instead
            resp: Any = HTMLResponse(hosted._OPENING, headers=base_headers)
        else:
            resp = RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
        if request.query_params.get("app") == "1":
            resp.set_cookie("mewlith_shell", "desktop", httponly=True, samesite="strict", path="/",
                            secure=request.url.scheme == "https")
        resp.set_cookie(COOKIE, SESSION_TOKEN, httponly=True, samesite="strict", path="/",
                        secure=request.url.scheme == "https")
        return resp
    cookie = request.cookies.get(COOKIE, "")
    if not (_is_loopback(request) and cookie and hmac.compare_digest(cookie, SESSION_TOKEN)):
        return HTMLResponse(LOCKED_PAGE, status_code=401, headers=base_headers)
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    if _desktop_shell(request):
        html = html.replace("</title>", '</title>\n<meta name="mewlith-shell" content="desktop" />', 1)
    html = html.replace("__MEWLITH_TOKEN__", "").replace("__MEWLITH_VERSION__", __version__)
    return HTMLResponse(brand.fill(html), headers=base_headers)


def _auth_page(name: str, headers: dict[str, str], *, csrf: str = "") -> HTMLResponse:
    import html as html_mod

    text = (WEB_DIR / name).read_text(encoding="utf-8").replace("__MEWLITH_VERSION__", __version__)
    text = text.replace("__CSRF__", html_mod.escape(csrf, quote=True))
    return HTMLResponse(brand.fill(text), headers=headers)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/", status_code=303)


@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    """First-admin page. The one-time code is in the server log, never on this page."""
    return _auth_page("setup.html", {"Content-Security-Policy": CSP, "Cache-Control": "no-store"})


@app.post("/api/session/launch")
def session_launch(request: Request) -> dict[str, Any]:
    """Mint a one-time browser launch URL (CLI ``mewlith open`` and the VS Code extension use it)."""
    _authorise(request, local_only=True)
    if not _is_loopback(request):
        raise HTTPException(403, "local only")
    # Built from the socket we listen on, not the Host header: the link carries a login token.
    port = (request.scope.get("server") or (None, None))[1] or request.url.port or 8765
    return {"url": f"http://127.0.0.1:{int(port)}/?launch={new_launch_token()}"}


app.mount("/static", VersionedStaticFiles(directory=WEB_DIR / "static", version=__version__), name="static")


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "app": brand.name(), "brand": brand.name(), "codename": CODENAME, "engine_name": brand.ENGINE_NAME, "version": __version__, "os": OS_LABEL}


@app.get("/api/status")
def get_status(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {**status(), "version": __version__, "os": OS_LABEL,
            "desktop": config.desktop_enabled() and _local(request),
            "tools": [] if tenancy.multiuser() else [{"name": t.name, "risk": t.risk, "args": list(t.args)}
                                                      for t in TOOLS.values()]}


@app.post("/api/status")
def post_status(body: RecommendIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {**status(None if tenancy.multiuser() else body.keys), "version": __version__}


@app.post("/api/doctor")
def doctor_run(body: RecommendIn, request: Request) -> dict[str, Any]:
    """Settings -> Test keys: a 1-token request to each configured model (local mode only)."""
    _authorise(request)
    if tenancy.multiuser():  # also blocked by the hosted allow-list; belt and braces
        raise HTTPException(404, "not available on a hosted Mewlith server")
    from mewlith import doctor

    return doctor.run(body.keys or None, only=(body.only or None))

class DoctorFixIn(BaseModel):
    fix_id: str | None = Field(None, max_length=80)
    issue_id: str | None = Field(None, max_length=80)
    fix_all: bool = False


class DoctorScanIn(BaseModel):
    quick: bool = True


@app.get("/api/doctor/scan")
def doctor_scan_get(request: Request, quick: bool = True) -> dict[str, Any]:
    """Full-system Mewlith Doctor health scan across engine, models, downloads, processes, settings, online AI, and disk."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    return offline_doctor.full_scan(quick=quick)


@app.post("/api/doctor/scan")
def doctor_scan_post(request: Request, body: DoctorScanIn | None = None) -> dict[str, Any]:
    """Full-system Mewlith Doctor health scan (POST variant)."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    return offline_doctor.full_scan(quick=True if body is None else body.quick)


@app.post("/api/doctor/fix")
def doctor_fix(body: DoctorFixIn, request: Request) -> dict[str, Any]:
    """Full-authority Mewlith Doctor 1-click auto-fix for a specific issue or all detected issues."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    fix_id = body.fix_id
    if not fix_id and body.issue_id:
        scan = offline_doctor.full_scan(quick=True)
        for iss in scan.get("issues", []):
            if iss.get("id") == body.issue_id or iss.get("code") == body.issue_id:
                fix_id = iss.get("fix_id")
                break
    return offline_doctor.apply_fix(fix_id=fix_id, fix_all=body.fix_all)



class AIModelsIn(BaseModel):
    provider: str = Field(..., min_length=1, max_length=40)
    keys: dict[str, str] | None = None  # tab-only BYOK keys, this request only


@app.post("/api/ai/catalog")
def ai_catalog(body: RecommendIn, request: Request) -> dict[str, Any]:
    """Settings > AI models: every provider, what it can do, whether it is ready, and the pick per job."""
    _authorise(request, local_only=True)
    from mewlith import ai_tasks

    return ai_tasks.catalog(body.keys or None)


class MediaIn(BaseModel):
    project: str | None = Field(None, max_length=1000)  # a Make a video project: show its overrides too


class FreeKeyIn(BaseModel):
    provider: str = Field(..., min_length=1, max_length=30)
    key: str = Field("", max_length=300)
    session_only: bool = False


class FreeSettingsIn(BaseModel):
    auto_failover: bool | None = None
    paid_allowed: list[str] | None = Field(None, max_length=30)


@app.post("/api/free/catalog")
def free_catalog(request: Request) -> dict[str, Any]:
    """Settings > AI providers > Free AI (Mewlith router): the verified catalogue, which keys you added (never the keys), usage and switches."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    v = free_router.view()
    v["auto_failover_asked"] = bool(settings_mod.get("auto_failover_asked"))
    return v


@app.post("/api/free/key")
def free_key(body: FreeKeyIn, request: Request) -> dict[str, Any]:
    """Save your own key for a free provider in the OS keychain. The key is never logged or returned."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    try:
        where = free_router.set_key(body.provider, body.key, session_only=body.session_only)
    except free_router.FreeError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"ok": True, "stored": where}


@app.post("/api/free/key/remove")
def free_key_remove(body: FreeKeyIn, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import free_router

    if free_router.entry(body.provider) is None:
        raise HTTPException(404, "unknown provider")
    free_router.remove_key(body.provider)
    return {"ok": True}


@app.post("/api/free/test")
def free_test(body: FreeKeyIn, request: Request) -> dict[str, Any]:
    """List the provider's models with your key (the pasted one, or the saved one). The key only goes to the provider's own address."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    try:
        return free_router.test(body.provider, body.key or None)
    except free_router.FreeError as exc:
        raise HTTPException(422, str(exc)) from None


@app.post("/api/free/settings")
def free_settings(body: FreeSettingsIn, request: Request) -> dict[str, Any]:
    """The once-asked consent ('Automatically switch to your next AI provider...?') and the paid allow-list."""
    _authorise(request, local_only=True)
    patch: dict[str, Any] = {}
    if body.auto_failover is not None:
        patch.update(auto_failover=body.auto_failover, auto_failover_asked=True)
    if body.paid_allowed is not None:
        patch["paid_allowed"] = body.paid_allowed
    try:
        settings_mod.update(patch)
    except settings_mod.SettingsError as exc:
        raise HTTPException(422, str(exc)) from None
    return {"ok": True, "auto_failover": settings_mod.get("auto_failover"), "paid_allowed": settings_mod.get("paid_allowed")}


@app.post("/api/free/token")
def free_token(request: Request) -> dict[str, Any]:
    """The token other apps on this computer use for the local OpenAI-compatible endpoint."""
    _authorise(request, local_only=True)
    from mewlith import free_router

    base = str(request.base_url).rstrip("/")
    return {"base_url": base + "/v1", "token": free_router.router_token(), "models": ["mewlith-free", "mewlith-free:code"]}


def _v1_auth(request: Request) -> None:
    from mewlith import free_router

    if tenancy.multiuser() or not _is_loopback(request):
        raise HTTPException(403, "the Mewlith free router only answers apps on this computer")
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    if not (free_router.check_token(bearer) or _session_ok(request)):
        raise HTTPException(401, "use Authorization: Bearer <token from Settings > AI providers > Free AI>")


class V1ChatIn(BaseModel):
    model: str = Field("mewlith-free", max_length=60)
    messages: list[dict[str, Any]] = Field(..., min_length=1, max_length=400)
    stream: bool = False
    temperature: float | None = Field(None, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=1, le=32768)


@app.get("/v1/models")
def v1_models(request: Request) -> dict[str, Any]:
    _v1_auth(request)
    from mewlith import ai_tasks

    ids = ["mewlith-free"] + [f"mewlith-free:{t}" for t in ai_tasks.TASKS]
    return {"object": "list", "data": [{"id": i, "object": "model", "owned_by": "mewlith"} for i in ids]}


@app.post("/v1/chat/completions")
def v1_chat(body: V1ChatIn, request: Request) -> Any:
    """OpenAI-compatible chat on 127.0.0.1: built-in offline AI, then your free providers, then your others, with failover."""
    _v1_auth(request)
    from mewlith import ai_tasks, router

    name, _, job = body.model.partition(":")
    if name != "mewlith-free" or (job and job not in ai_tasks.TASKS):
        raise HTTPException(404, "model must be mewlith-free or mewlith-free:<job> (see /v1/models)")
    msgs = [{"role": str(m.get("role", "user")), "content": m.get("content", "")} for m in body.messages
            if m.get("role") in ("system", "user", "assistant")]
    gen = {k: v for k, v in (("temperature", body.temperature), ("max_tokens", body.max_tokens)) if v is not None}
    try:
        ans = router.ask(msgs, ai_task=job or "chat", **gen)
    except router.FailoverPaused as exc:
        raise HTTPException(409, str(exc)) from None
    except NoProviderError as exc:
        raise HTTPException(503, str(exc)) from None
    except AllProvidersFailed as exc:
        raise HTTPException(502, "; ".join(exc.hints) or "all AI providers failed") from None
    cid, now = "chatcmpl-" + secrets.token_hex(8), int(time.time())
    meta = {"mewlith": {"provider": ans.provider, "switched": [t["switch"] for t in ans.tried if t.get("switch")]}}
    if body.stream:
        import json

        from fastapi.responses import StreamingResponse

        chunk = {"id": cid, "object": "chat.completion.chunk", "created": now, "model": ans.model,
                 "choices": [{"index": 0, "delta": {"role": "assistant", "content": ans.text}, "finish_reason": "stop"}], **meta}
        return StreamingResponse(iter([f"data: {json.dumps(chunk)}\n\n", "data: [DONE]\n\n"]), media_type="text/event-stream")
    return {"id": cid, "object": "chat.completion", "created": now, "model": ans.model, **meta,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": ans.text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}


class MediaTestIn(BaseModel):
    stage: str = Field(..., min_length=1, max_length=20)
    option: str = Field(..., min_length=1, max_length=60)
    keys: dict[str, str] | None = None  # tab-only BYOK keys (the plan stage), this request only


@app.post("/api/media/catalog")
def media_catalog(body: MediaIn, request: Request) -> dict[str, Any]:
    """Settings > AI providers > Video & media: every pipeline stage, its options (licence-gated) and what is running."""
    _authorise(request, local_only=True)
    from mewlith import director_storyboard as dsb, media_stages

    side = None
    if body.project:
        side = dsb._sidecar(dsb._project(body.project))["settings"]
    return media_stages.catalog(side)


@app.post("/api/media/test")
def media_test(body: MediaTestIn, request: Request) -> dict[str, Any]:
    """Read-only check that a choice can work on this computer. Never sends a key anywhere but the provider's own URL."""
    _authorise(request, local_only=True)
    from mewlith import ai_tasks, media_stages

    try:
        return media_stages.test(body.stage, body.option, body.keys or None)
    except (media_stages.MediaError, ai_tasks.TaskError) as exc:
        raise HTTPException(404, str(exc)) from None


@app.post("/api/ai/models")
def ai_models(body: AIModelsIn, request: Request) -> dict[str, Any]:
    """The models a provider says it serves (also a health check). The URL comes from the registry or a
    checked setting, never from this request, so it cannot be pointed somewhere else."""
    _authorise(request, local_only=True)
    from mewlith import ai_tasks

    try:
        return ai_tasks.live_models(body.provider, body.keys or None)
    except ai_tasks.TaskError as exc:
        raise HTTPException(404, str(exc)) from None


@app.post("/api/recommend")
def recommend(body: RecommendIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"task": classify_task(body.task, has_image=body.has_image),
            "provider": recommend_provider(body.task, has_image=body.has_image, keys=body.keys),
            "provider_any": recommend_provider(body.task, has_image=body.has_image, only_configured=False)}


@app.post("/api/chat")
def chat(body: ChatIn, request: Request):
    _authorise(request)
    if _count_images(body.messages) > MAX_IMAGES:
        raise HTTPException(413, f"max {MAX_IMAGES} images per request")
    meter = _hosted_gate(request)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    return _run_chat(body.messages, prefer=body.prefer, need_vision=body.need_vision,
                     keys=None if meter else body.keys, client=body.client, desktop=desktop, meter=meter)


# -- v5 agent --------------------------------------------------------------------
@app.post("/api/agent")
def agent_start(body: AgentIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    meter = _hosted_gate(request)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    coding_budget = None
    if body.coding is not None:
        from mewlith import developer_studio, developer_task_plan
        from mewlith.developer_coding_budget import CodingBudget

        if not _local(request) or body.client not in ("web", "desktop") or not body.workspace:
            raise HTTPException(403, "Bounded coding requires a local Developer Studio project.")
        root = developer_studio._project(body.workspace)
        if not developer_studio._trusted(root, developer_studio._load()):
            raise HTTPException(403, "Trust this exact project before starting a coding run.")
        if not isinstance(body.message, str) or not body.message.startswith(body.coding.request):
            raise HTTPException(422, "The coding task must match the reviewed plan request.")
        current = developer_task_plan.task_plan(
            request, developer_task_plan.PlanIn(
                project=str(root), request=body.coding.request,
            ),
        )
        if current["plan_id"] != body.coding.plan_id:
            raise HTTPException(409, "Plan or source files changed. Review a fresh plan.")
        coding_budget = CodingBudget(
            max_steps=body.coding.max_steps,
            max_operations=body.coding.max_operations,
            max_seconds=body.coding.max_seconds,
        )
    conv_id, on_done = None, None
    if body.conversation_id:
        convs = Conversations()
        if not convs.get(body.conversation_id, with_messages=False):
            raise HTTPException(404, "no such conversation")
        if body.message is None:
            raise HTTPException(422, "message is required with conversation_id")
        _check_message(body.message)
        convs.add_message(body.conversation_id, "user", body.message)
        msgs = convs.history(body.conversation_id)
        conv_id = body.conversation_id
        on_done = _saver(conv_id)
    else:
        if not body.messages:
            raise HTTPException(422, "messages or conversation_id is required")
        msgs = [m for m in body.messages if m.get("role") in ("user", "assistant")]
    if _count_images(msgs) > MAX_IMAGES:
        raise HTTPException(413, f"max {MAX_IMAGES} images per request")
    from mewlith import agents as agents_mod

    if body.agent and agents_mod.get(body.agent) is None:
        raise HTTPException(422, f"no agent '{body.agent[:40]}'")
    agent_id = agents_mod.get(body.agent).id if body.agent else None
    unknown = [a for a in (body.agents or []) if agents_mod.get(a) is None]
    if unknown:
        raise HTTPException(422, f"no agent '{str(unknown[0])[:40]}'")
    workspace = None
    if body.workspace:
        if not _local(request):
            raise HTTPException(403, "choosing a workspace folder is only allowed on this computer")
        try:
            workspace = str(sandbox.check_root(body.workspace))
        except sandbox.SandboxError as exc:
            raise HTTPException(400, str(exc)) from None
    from contextlib import nullcontext
    with _CODING_START_LOCK if coding_budget is not None else nullcontext():
        if coding_budget is not None and any(
            t.coding_budget is not None and
            t.status in ("queued", "running", "waiting_approval")
            for t in TASKS.tasks.values()
        ):
            raise HTTPException(409, "Another bounded coding task is still active.")
        task = TASKS.start(msgs, source="web" if meter else body.client, keys=None if meter else body.keys,
                           prefer=body.prefer, max_steps=coding_budget.max_steps if coding_budget else body.max_steps,
                           agent_kwargs={"desktop": desktop, "client": body.client, "workspace": workspace,
                                         "local_apps": _local_apps_ok(request, body.client), "meter": meter,
                                         "coding_budget": coding_budget, "agent_id": agent_id,
                                         "active_agents": (agents_mod.normalise(body.agents) if body.agents is not None
                                                           else agents_mod.selection(workspace)),
                                         "session": body.session or conv_id},
                           conversation_id=conv_id, on_done=on_done, owner=_owner(request),
                           coding_budget=coding_budget)
    return {"task_id": task.id, "status": task.status, "conversation_id": conv_id,
            "coding_budget": coding_budget.snapshot() if coding_budget else None}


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
                "events": list(task.events)}
        Conversations().add_message(conv_id, "assistant", res.get("text") or "(no answer)", meta)
    return save


@app.get("/api/tasks")
def tasks_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"tasks": TASKS.list(_owner(request))}


@app.get("/api/tasks/{task_id}")
def task_get(task_id: str, request: Request, since: int = 0) -> dict[str, Any]:
    _authorise(request)
    t = TASKS.get(task_id, _owner(request))
    if not t:
        raise HTTPException(404, "no such task")
    events = t.events[max(0, since):]
    return {**t.summary(), "events": events, "next": max(0, since) + len(events)}


@app.get("/api/tasks/{task_id}/stream")
def task_stream(task_id: str, request: Request, since: int = 0):
    """Real-time SSE stream of task events and status updates (zero polling delay)."""
    import json

    from fastapi.responses import StreamingResponse

    _authorise(request)
    t = TASKS.get(task_id, _owner(request))
    if not t:
        raise HTTPException(404, "no such task")

    def gen():
        idx = max(0, since)
        while True:
            with t._ev_cv:
                if idx >= len(t.events) and t.status in ("queued", "running", "waiting_approval"):
                    t._ev_cv.wait(timeout=15.0)
                batch = list(t.events[idx:])
                idx += len(batch)
                status = t.status
                summary = t.summary()
            if batch or status not in ("queued", "running", "waiting_approval"):
                payload = {**summary, "events": batch, "next": idx}
                yield "data: " + json.dumps(payload) + "\n\n"
            else:
                yield ": keepalive\n\n"
            if status not in ("queued", "running", "waiting_approval"):
                return

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/tasks/{task_id}/approve")
def task_approve(task_id: str, body: ApproveIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    if not TASKS.approve(task_id, body.call_id, body.approve, _owner(request)):
        raise HTTPException(409, "nothing waiting for that approval")
    return {"ok": True}


@app.get("/api/tasks/{task_id}/skill-draft")
def task_skill_draft(task_id: str, request: Request) -> dict[str, Any]:
    """A reviewable SKILL.md draft from a finished task. Nothing is saved until the person saves it."""
    _authorise(request, local_only=True)
    from mewlith import task_skills

    t = TASKS.get(task_id, _owner(request))
    if not t:
        raise HTTPException(404, "no such task")
    try:
        return task_skills.draft(t)
    except task_skills.DraftError as exc:
        raise HTTPException(409, str(exc)) from None


@app.post("/api/tasks/{task_id}/cancel")
def task_cancel(task_id: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    if not TASKS.cancel(task_id, _owner(request)):
        raise HTTPException(404, "no such task")
    return {"ok": True}


# -- conversations (GUI) --------------------------------------------------------------
@app.get("/api/conversations")
def conv_list(request: Request, q: str = "") -> dict[str, Any]:
    _authorise(request)
    return {"conversations": Conversations().list(q)}


@app.post("/api/conversations")
def conv_create(body: ConvIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return Conversations().create(body.title, body.mode)


@app.get("/api/conversations/{cid}")
def conv_get(cid: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    conv = Conversations().get(cid)
    if not conv:
        raise HTTPException(404, "no such conversation")
    return conv


@app.patch("/api/conversations/{cid}")
def conv_patch(cid: str, body: ConvPatch, request: Request) -> dict[str, Any]:
    _authorise(request)
    convs = Conversations()
    if not convs.get(cid, with_messages=False):
        raise HTTPException(404, "no such conversation")
    if body.title is not None and not convs.rename(cid, body.title):
        raise HTTPException(422, "title is empty")
    if body.mode is not None and not convs.set_mode(cid, body.mode):
        raise HTTPException(422, "mode must be agent or chat")
    return convs.get(cid, with_messages=False)  # type: ignore[return-value]


@app.delete("/api/conversations/{cid}")
def conv_delete(cid: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": Conversations().delete(cid)}


@app.post("/api/conversations/chat")
def conv_chat(body: ChatConvIn, request: Request):
    """Plain (no tools) chat turn inside a saved conversation."""
    _authorise(request)
    convs = Conversations()
    if not convs.get(body.conversation_id, with_messages=False):
        raise HTTPException(404, "no such conversation")
    _check_message(body.message)
    meter = _hosted_gate(request)
    convs.add_message(body.conversation_id, "user", body.message)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    msgs = convs.history(body.conversation_id)
    res = _run_chat(msgs, prefer=body.prefer, need_vision=False, keys=None if meter else body.keys,
                    client=body.client, desktop=desktop, meter=meter)
    if isinstance(res, JSONResponse):
        return res
    convs.add_message(body.conversation_id, "assistant", res["text"],
                      {"provider": res["provider"], "model": res["model"], "tried": res["tried"], "mode": "chat",
                       "actions": res.get("actions", [])})
    return res


@app.post("/api/conversations/chat/stream")
def conv_chat_stream(body: ChatConvIn, request: Request):
    """Chat tokens as they are produced. Used when Offline or the built-in engine is selected."""
    import json

    from fastapi.responses import StreamingResponse

    _authorise(request)
    convs = Conversations()
    if not convs.get(body.conversation_id, with_messages=False):
        raise HTTPException(404, "no such conversation")
    _check_message(body.message)
    meter = _hosted_gate(request)
    convs.add_message(body.conversation_id, "user", body.message)
    desktop = config.desktop_enabled() and _local(request) and body.client != "mobile"
    history = convs.history(body.conversation_id)

    def _text(content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
        return str(content or "")

    def gen():
        from mewlith import gguf_runtime, local_llm

        use_builtin = (local_llm.offline() or body.prefer in {"local", "gguf"}) and gguf_runtime.ready()
        if use_builtin:
            messages = [{"role": "system", "content":
                         "You are a helpful assistant running on this computer. Answer directly and briefly."}]
            for item in history:
                if item.get("role") in {"user", "assistant"}:
                    messages.append({"role": item["role"], "content": _text(item.get("content"))})
            parts: list[str] = []
            started = time.monotonic()
            count = 0
            try:
                for token in gguf_runtime.iter_chat(messages):
                    if gguf_runtime.generation_cancelled():
                        yield "data: " + json.dumps({"cancelled": True}) + "\n\n"
                        return
                    parts.append(token)
                    count += 1
                    elapsed = max(time.monotonic() - started, 0.001)
                    yield "data: " + json.dumps({"token": token, "tps": round(count / elapsed, 1)}) + "\n\n"
            except ValueError as exc:
                yield "data: " + json.dumps({"error": str(exc)[:300]}) + "\n\n"
                return
            if gguf_runtime.generation_cancelled():
                yield "data: " + json.dumps({"cancelled": True}) + "\n\n"
                return
            full = "".join(parts).strip()
            if not full:
                yield "data: " + json.dumps({"error": "The offline model returned no reply."}) + "\n\n"
                return
            elapsed = max(time.monotonic() - started, 0.001)
            # Split load from reply: a cold model can spend most of the wait
            # loading, which used to drag the reported tokens/second down and
            # read as "the model is slow" when it was only starting.
            load_seconds = float(gguf_runtime.load_state().get("load_seconds") or 0.0)
            reply_seconds = round(max(elapsed - load_seconds, 0.001), 1)
            tps = round(count / max(elapsed - load_seconds, 0.001), 1)
            model = gguf_runtime.active_filename() or "builtin"
            convs.add_message(body.conversation_id, "assistant", full,
                              {"provider": "local", "model": model, "mode": "chat", "tps": tps,
                               "load_seconds": load_seconds, "reply_seconds": reply_seconds})
            if meter:
                meter.add(elapsed, requests=1, tokens=max(count, 1), kind="chat", detail=f"local/{model}")
            yield "data: " + json.dumps({"done": True, "text": full, "tps": tps,
                                        "provider": "local", "model": model,
                                        "load_seconds": load_seconds, "reply_seconds": reply_seconds,
                                        "notice": gguf_runtime.load_state().get("note") or ""}) + "\n\n"
            return
        from mewlith import router as _router
        from mewlith.router import iter_ask

        msgs = [m for m in history if m.get("role") in ("user", "assistant")]
        if msgs and msgs[-1].get("role") == "user":
            from mewlith import automemory

            try:
                automemory.learn(Memory(), automemory.user_text(msgs[-1].get("content")), source="chat")
            except Exception:
                pass
        started = time.monotonic()
        ans = None
        try:
            if ask is not _router.ask:
                ans = ask(msgs, need_vision=False, prefer=body.prefer,
                          keys=None if meter else body.keys,
                          system=system_prompt(desktop=desktop, client=body.client))
                if ans.text:
                    yield "data: " + json.dumps({"token": ans.text, "provider": ans.provider,
                                                 "model": ans.model}) + "\n\n"
            else:
                for ev in iter_ask(msgs, need_vision=False, prefer=body.prefer,
                                   keys=None if meter else body.keys,
                                   system=system_prompt(desktop=desktop, client=body.client)):
                    if ev["type"] == "token":
                        yield "data: " + json.dumps({"token": ev["token"], "provider": ev["provider"],
                                                     "model": ev["model"]}) + "\n\n"
                    elif ev["type"] == "done":
                        ans = ev["answer"]
        except NoProviderError as exc:
            from mewlith import offline_doctor
            yield "data: " + json.dumps({"error": str(exc), "error_info": offline_doctor.structured_error("no_online_keys", detail=str(exc))}) + "\n\n"
            return
        except AllProvidersFailed as exc:
            if meter:
                meter.add(time.monotonic() - started, requests=1, kind="chat", detail="failed")
            yield "data: " + json.dumps({"error": str(exc), "tried": exc.tried, "error_info": exc.structured()}) + "\n\n"
            return
        if ans is None:
            from mewlith import offline_doctor
            yield "data: " + json.dumps({"error": "The model did not answer.", "error_info": offline_doctor.structured_error("empty_reply")}) + "\n\n"
            return
        if meter:
            chars = sum(len(m["content"]) if isinstance(m.get("content"), str) else 2000 for m in msgs) + len(ans.text)
            meter.add(time.monotonic() - started, requests=1, tokens=chars // 4, kind="chat",
                      detail=f"{ans.provider}/{ans.model}")
        text, actions = split_actions(ans.text) if desktop else (ans.text, [])
        convs.add_message(body.conversation_id, "assistant", text,
                          {"provider": ans.provider, "model": ans.model, "tried": ans.tried, "mode": "chat",
                           "actions": actions})
        yield "data: " + json.dumps({"done": True, "text": text, "provider": ans.provider,
                                    "model": ans.model, "tried": ans.tried, "tps": None, "actions": actions}) + "\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/api/studio-queue")
def studio_queue_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"jobs": _studio_queue.jobs()}


@app.post("/api/studio-queue")
def studio_queue_add(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        job = _studio_queue.enqueue(str(body.get("studio") or ""), str(body.get("title") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return job


@app.post("/api/studio-queue/cancel")
def studio_queue_cancel(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"jobs": _studio_queue.cancel(str(body.get("id") or ""))}


@app.post("/api/studio-queue/reorder")
def studio_queue_reorder(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        rows = _studio_queue.reorder(str(body.get("id") or ""), str(body.get("direction") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"jobs": rows}


@app.post("/api/studio-queue/progress")
def studio_queue_progress(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    job = _studio_queue.update(str(body.get("id") or ""), str(body.get("progress") or ""))
    if job is None:
        raise HTTPException(404, "That task is not running.")
    return job


@app.post("/api/studio-queue/finish")
def studio_queue_finish(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request)
    rows = _studio_queue.finish(str(body.get("id") or ""), ok=bool(body.get("ok", True)),
                                progress=str(body.get("progress") or ""))
    return {"jobs": rows}


# -- settings & skills (GUI) ----------------------------------------------------------
@app.get("/api/settings")
def settings_get(request: Request) -> dict[str, Any]:
    _authorise(request)
    if tenancy.multiuser():  # never the host's settings (allowed folders etc.)
        return {"theme": "midnight", "default_mode": "agent", "hosted": True, "effective_approval_mode": "ask"}
    return {**settings_mod.load(), "effective_approval_mode": policy.mode()}


@app.get("/api/disclaimer")
def disclaimer_get(request: Request) -> dict[str, Any]:
    """The first-launch disclaimer and whether this install agreed to the current version."""
    _authorise(request)
    from mewlith import disclaimer

    if tenancy.multiuser():
        return {**disclaimer.load(), "accepted": True, "hosted": True}
    return disclaimer.status(settings_mod.load(), __version__)


@app.post("/api/disclaimer/accept")
def disclaimer_accept(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import disclaimer

    if body.get("agree") is not True:
        raise HTTPException(400, "tick I agree first")
    try:
        rec = disclaimer.record(int(body.get("version") or -1), __version__)
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from None
    settings_mod.record_disclaimer(rec)
    return disclaimer.status(settings_mod.load(), __version__)


@app.put("/api/settings")
def settings_put(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    try:
        updated = settings_mod.update(body)
        if body.get("offline") is True or body.get("gguf_model"):
            from mewlith import gguf_runtime

            gguf_runtime.prewarm_background()
        return {**updated, "effective_approval_mode": policy.mode()}
    except settings_mod.SettingsError as exc:
        raise HTTPException(400, str(exc)) from None


# -- offline / local AI (Ollama, llama.cpp) ---------------------------------------------
@app.get("/api/local")
def local_ai_status(request: Request, fresh: int = 0) -> dict[str, Any]:
    """Offline AI panel: hardware, recommended models, Ollama status, downloads in progress.

    Hardware is cached after the first read. ``fresh=1`` (the Refresh button) reads the hardware again and
    probes Ollama again, so the recommendations follow a new graphics card or freed memory.
    """
    _authorise(request, local_only=True)
    from mewlith import local_llm

    if fresh:
        local_llm._HW.clear()
    return local_llm.status(fresh=bool(fresh))


@app.post("/api/local/gguf/cleanup-legacy")
def local_gguf_cleanup_legacy(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Delete AutoMoto-era duplicate model files, only after the user confirmed in the Offline AI panel."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.delete_legacy_duplicates(confirm=body.get("confirm") is True)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/local/pull")
def local_ai_pull(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Download a model with the local Ollama (one click in Settings)."""
    _authorise(request, local_only=True)
    from mewlith import local_llm

    try:
        return local_llm.pull(str(body.get("model") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/start")
def local_ai_start(request: Request) -> dict[str, Any]:
    """Start Ollama on this computer by an explicit user action."""
    _authorise(request, local_only=True)
    from mewlith import local_llm

    try:
        return local_llm.start_ollama()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/test")
def local_ai_test(request: Request, body: dict[str, Any]) -> dict[str, Any]:
    """Check that a downloaded local model can actually answer."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime, local_llm

    model = str(body.get("model") or "")
    try:
        if body.get("engine") == "gguf" or gguf_runtime.by_id(model) or model.startswith("custom-"):
            return gguf_runtime.test_model(model)
        return local_llm.test_ollama(model)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/doctor")
def local_ai_doctor(request: Request) -> dict[str, Any]:
    """Diagnose the selected built-in model without using cloud or downloading anything."""
    _authorise(request, local_only=True)
    from mewlith import offline_doctor

    if any(task.status in {"queued", "running", "waiting_approval"} for task in list(TASKS.tasks.values())):
        return offline_doctor._failure("busy")
    return offline_doctor.run()


@app.post("/api/local/gguf/pull")
def local_gguf_pull(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Download one curated GGUF model. The built-in engine is fetched on first use."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.pull(str(body.get("model") or body.get("id") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.get("/api/local/gguf/jobs")
def local_gguf_jobs(request: Request) -> dict[str, Any]:
    """Lightweight download & engine load progress (zero Ollama or hardware probes)."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    return {"jobs": gguf_runtime.jobs(), "load": gguf_runtime.load_state(),
            "installed": gguf_runtime.installed_ids(), "runtime": gguf_runtime.runtime_status()}


@app.post("/api/local/gguf/pull/cancel")
def local_gguf_pull_cancel(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Cancel an active or paused model download and remove its partial file."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    return gguf_runtime.cancel_download(str(body.get("model") or body.get("id") or ""))


@app.post("/api/local/gguf/pull/pause")
def local_gguf_pull_pause(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Pause an active model download while preserving its partial file for Range resume."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    return gguf_runtime.pause_download(str(body.get("model") or body.get("id") or ""))


@app.post("/api/local/gguf/pull/resume")
def local_gguf_pull_resume(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Resume a paused or interrupted model download from its partial file."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.resume_download(str(body.get("model") or body.get("id") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/gguf/runtime/ensure")
def local_gguf_runtime_ensure(request: Request) -> dict[str, Any]:
    """Download/verify the built-in llama.cpp runtime binary as its own visible setup step."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.ensure_runtime()
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/gguf/cancel")
def local_gguf_cancel(request: Request) -> dict[str, Any]:
    """Stop the current built-in generation. The loaded model stays in memory."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    gguf_runtime.cancel_generation()
    return {"ok": True, "cancelled": True}


@app.post("/api/local/gguf/use")
def local_gguf_use(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        res = gguf_runtime.use(str(body.get("model") or body.get("id") or ""))
        gguf_runtime.prewarm_background(res.get("id"))
        return res
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/gguf/delete")
def local_gguf_delete(body: dict[str, Any], request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.delete(str(body.get("model") or body.get("id") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/gguf/import")
def local_gguf_import(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Copy a GGUF file that is already on this computer into the model folder."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.import_file(Path(str(body.get("path") or "")))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/local/gguf/upload")
def local_gguf_upload(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    """Accept a GGUF upload from the browser. The bytes are written to the model folder."""
    _authorise(request, local_only=True)
    from mewlith import gguf_runtime

    try:
        return gguf_runtime.import_stream(file.file, file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@app.get("/api/help")
def help_guide(request: Request) -> dict[str, Any]:
    """Plain-language guide for settings, studios and tools. No secrets."""
    _authorise(request)
    from mewlith.help_guide import guide

    return guide()


class AgentSelectionIn(BaseModel):
    workspace: str | None = Field(None, max_length=1024)
    agents: list[str] = Field(default_factory=list, max_length=12)


class AgentSuggestionIn(BaseModel):
    agent: str = Field(..., max_length=40)
    topic: str = Field("", max_length=40)
    session: str | None = Field(None, max_length=120)
    action: Literal["add_once", "add_project", "dismiss", "never", "allow"]
    workspace: str | None = Field(None, max_length=1024)


@app.get("/api/agents")
def agents_list(request: Request, workspace: str | None = None) -> dict[str, Any]:
    """The agents users can pick (AutoMoto default and always on, plus specialists such as Mew) and the
    selection remembered for this project."""
    _authorise(request)
    from mewlith import agents as agents_mod

    return agents_mod.catalog((workspace or "")[:1024] or None)


class AgentSuggestIn(BaseModel):
    text: str = Field(..., max_length=4000)
    agents: list[str] | None = Field(None, max_length=12)
    session: str | None = Field(None, max_length=120)
    workspace: str | None = Field(None, max_length=1024)


@app.post("/api/agents/suggest")
def agents_suggest(body: AgentSuggestIn, request: Request) -> dict[str, Any]:
    """Would a specialist the user hasn't turned on fit this request? Returns the suggestion card or null.
    Counts as shown (once per topic per session); never turns anything on."""
    _authorise(request)
    from mewlith import agents as agents_mod, planner

    active = agents_mod.normalise(body.agents) if body.agents is not None else agents_mod.selection(body.workspace)
    r = agents_mod.route(planner.classify(body.text), active=active, text=body.text)
    card = None
    if r.suggest is not None and agents_mod.should_suggest(r.suggest, r.topic, body.session):
        card = agents_mod.suggestion(r.suggest, r.topic)
    return {"lead": r.lead.id, "team": r.team(), "suggestion": card}


@app.put("/api/agents/selection")
def agents_select(body: AgentSelectionIn, request: Request) -> dict[str, Any]:
    """Remember which agents are on for a project (AutoMoto always stays on)."""
    _authorise(request)
    from mewlith import agents as agents_mod

    bad = [a for a in body.agents if agents_mod.get(a) is None]
    if bad:
        raise HTTPException(422, f"no agent '{str(bad[0])[:40]}'")
    return {"active": agents_mod.save_selection(body.workspace, body.agents)}


@app.post("/api/agents/suggestion")
def agents_suggestion(body: AgentSuggestionIn, request: Request) -> dict[str, Any]:
    """The user's answer to "X specialises in this". Only an explicit add turns an agent on."""
    _authorise(request)
    from mewlith import agents as agents_mod

    spec = agents_mod.get(body.agent)
    if spec is None or spec.default:
        raise HTTPException(422, "no such specialist agent")
    active = agents_mod.selection(body.workspace)
    use = active
    if body.action in ("add_once", "dismiss"):
        agents_mod.dismiss(spec.id, body.topic, body.session)
        if body.action == "add_once":
            use = agents_mod.normalise([*active, spec.id])  # for this request only: nothing saved
    elif body.action == "add_project":
        agents_mod.dismiss(spec.id, body.topic, body.session)
        active = use = agents_mod.save_selection(body.workspace, [*active, spec.id])
    elif body.action == "never":
        agents_mod.dismiss(spec.id, body.topic, body.session)
        agents_mod.set_suggestions(spec.id, False)
    else:  # allow: turn suggestions for this agent back on
        agents_mod.set_suggestions(spec.id, True)
    return {"active": active, "use_agents": use, "suggestions_off": sorted(agents_mod.suggestions_off())}


@app.get("/api/skills")
def skills_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    names = set(hosted.hosted_tools() if tenancy.multiuser() else
                tools_mod.build(desktop=config.desktop_enabled(), extra=MCP_TOOLS))
    return {"skills": [{"name": s.name, "description": s.description, "bundled": s.bundled,
                        **s.requirements(names)} for s in skills_mod.discover().values()]}


@app.get("/api/skills/{name}")
def skills_get(name: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    s = skills_mod.discover().get(name)
    if not s:
        raise HTTPException(404, "no such skill")
    return {"name": s.name, "description": s.description, "bundled": s.bundled, "body": s.body(),
            "sections": s.sections(), **s.requirements()}


@app.put("/api/skills/{name}")
def skills_put(name: str, body: SkillIn, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    try:
        s = skills_mod.save(name, body.body, body.description)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"name": s.name, "description": s.description, "bundled": False, "body": s.body()}


@app.delete("/api/skills/{name}")
def skills_delete(name: str, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    return {"ok": skills_mod.delete(name)}


@app.get("/api/memory")
def memory_get(request: Request) -> dict[str, Any]:
    _authorise(request)
    m = Memory()
    return {"facts": m.facts(), "journal": m.journal(30)}


@app.post("/api/memory")
def memory_add(body: FactIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return Memory().remember(body.text, body.tags)


class FactEdit(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    tags: str | None = Field(None, max_length=200)


@app.put("/api/memory/{fact_id}")
def memory_edit(fact_id: int, body: FactEdit, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        ok = Memory().update(fact_id, body.text, body.tags)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not ok:
        raise HTTPException(404, "no such fact")
    return {"ok": True}


@app.delete("/api/memory/{fact_id}")
def memory_forget(fact_id: int, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": Memory().forget(fact_id)}


@app.get("/api/routines")
def routines_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"routines": [r.__dict__ for r in routines_mod.RoutineStore().load().values()],
            "scheduler": bool(SCHEDULER and SCHEDULER.thread and SCHEDULER.thread.is_alive())}


@app.post("/api/routines")
def routines_add(body: RoutineIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return routines_mod.RoutineStore().add(body.name, body.schedule, body.prompt).__dict__
    except routines_mod.ScheduleError as exc:
        raise HTTPException(400, str(exc)) from None


@app.patch("/api/routines/{name}")
def routines_patch(name: str, body: RoutinePatch, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return routines_mod.RoutineStore().update(name, schedule=body.schedule, prompt=body.prompt,
                                                  enabled=body.enabled).__dict__
    except KeyError:
        raise HTTPException(404, "no such routine") from None
    except routines_mod.ScheduleError as exc:
        raise HTTPException(400, str(exc)) from None


@app.delete("/api/routines/{name}")
def routines_remove(name: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": routines_mod.RoutineStore().remove(name)}


@app.post("/api/routines/{name}/run")
def routines_run(name: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    r = routines_mod.RoutineStore().load().get(name)
    if not r:
        raise HTTPException(404, "no such routine")
    started = time.time()

    def record(task) -> None:
        res = task.result or {}
        routines_mod.RoutineStore().record(name, task.status if task.status != "done" else (res.get("stopped") or "done"),
                                           res.get("text") or "", started)

    task = TASKS.start([{"role": "user", "content": r.prompt}], title=f"routine: {name}", source="routine",
                       auto_deny=True, agent_kwargs={"desktop": False, "client": "routine"}, on_done=record)
    return {"task_id": task.id}


@app.get("/api/agent/info")
def agent_info(request: Request) -> dict[str, Any]:
    _authorise(request)
    desktop = config.desktop_enabled() and _local(request)
    hosted_mode = tenancy.multiuser()
    tl = hosted.hosted_tools() if hosted_mode else tools_mod.build(desktop=desktop, extra=MCP_TOOLS,
                                                                  local_apps=_local(request))
    from mewlith import planner

    return {"tools": [{"name": t.name, "level": t.level, "group": t.group, "description": t.description,
                       "hidden": t.hidden} for t in tl.values()],
            "ideas": planner.default_ideas(),
            "skills": [{"name": s.name, "description": s.description, "bundled": s.bundled}
                       for s in skills_mod.discover().values()],
            "approval_mode": policy.mode(), "sandbox": "hosted (per-user)" if hosted_mode else sandbox.mode(),
            "workspace": "your private workspace" if hosted_mode else str(sandbox.root()),
            "mcp_errors": [] if hosted_mode else MCP_ERRORS,
            "extra_roots": [] if hosted_mode else [str(p) for p in sandbox.extra_roots()]}


@app.post("/api/ideas")
def ideas(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Friendly next-step chips for the chat: defaults, or ones that fit the files the user just attached."""
    _authorise(request)
    from mewlith import planner

    files = [str(f)[:300] for f in (body.get("files") or [])[:20] if isinstance(f, str)]
    return {"ideas": planner.ideas_for(files) if files else planner.default_ideas()}


# -- files (workspace only): upload Office files, preview, download ------------------------
MAX_UPLOAD = 50 * 1024 * 1024
# Largest request body the server will buffer: twice the largest legitimate upload
# (a 50 MB file is ~67 MB base64-encoded JSON). Anything bigger is refused with 413
# before it is read; see the Content-Length check in guard() and _BodyLimitMiddleware.
MAX_REQUEST_BODY = MAX_UPLOAD * 2
_TABLE_EXT = {".csv", ".tsv", ".tab", ".psv", ".jsonl", ".ndjson", ".parquet", ".pq"}
_DATA_EXT = {".json", ".geojson", ".yaml", ".yml", ".toml", ".xml", ".sqlite", ".sqlite3", ".db"}
_TEXT_EXT = {".log", ".txt", ".md", ".markdown", ".ini", ".cfg", ".conf", ".php", ".css", ".js", ".html"}
_PREVIEW_EXT = {".pdf", ".docx", ".doc", ".odt", ".rtf", ".xlsx", ".xls", ".ods", ".pptx", ".ppt", ".odp"}
_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
_FILES_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv"}


class UploadIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    data: str = Field(..., max_length=MAX_UPLOAD * 4 // 3 + 1024)  # base64
    dir: str = Field("uploads", max_length=200)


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


def _ws_path(path: str) -> Path:
    """A path inside the default workspace (never extra roots, never sensitive names)."""
    try:
        return sandbox.resolve(path or ".", base=sandbox.default_root(), allow_outside=False)
    except sandbox.SandboxError as exc:
        raise HTTPException(400, str(exc)) from None


def _safe_name(name: str) -> str:
    import re as _re

    base = Path(name.replace("\\", "/")).name
    if base.startswith("."):
        raise HTTPException(400, "hidden files (names starting with '.') can't be uploaded")
    base = _re.sub(r"[^\w.\- ()]+", "_", base).strip(" .")[:120]
    if not base or base.startswith("."):
        raise HTTPException(400, "bad file name")
    return base


def _view_kind(p: Path) -> str | None:
    from mewlith import archives

    n, ext = p.name.lower(), p.suffix.lower()
    if archives.is_archive_name(n) and ext not in (".docx", ".xlsx", ".pptx"):
        return "archive"
    if ext in _TABLE_EXT or ext in (".xlsx", ".xls", ".ods"):
        return "table"
    if ext in _DATA_EXT:
        return "data"
    if ext in _TEXT_EXT:
        return "text"
    return None


@app.get("/api/files")
def files_list(request: Request, dir: str = ".") -> dict[str, Any]:
    _authorise(request)
    root = sandbox.default_root()
    root.mkdir(parents=True, exist_ok=True)
    d = _ws_path(dir)
    if not d.is_dir():
        raise HTTPException(404, "no such folder")
    items = []
    for p in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:500]:
        if p.name in _FILES_SKIP or sandbox.sensitive(p):
            continue
        try:
            st = p.stat()
        except OSError:
            continue  # a dangling symlink (or unreadable entry) must not break the whole listing
        items.append({"name": p.name, "path": p.relative_to(root).as_posix(), "dir": p.is_dir(),
                      "size": st.st_size if p.is_file() else None, "mtime": int(st.st_mtime),
                      "preview": p.suffix.lower() in _PREVIEW_EXT or p.suffix.lower() in _IMAGE_MIME,
                      "view": _view_kind(p) if p.is_file() else None})
    rel_dir = d.relative_to(root.resolve()).as_posix() if d != root.resolve() else "."
    from mewlith import office

    return {"dir": rel_dir, "items": items, "libreoffice": office.lo_available()}


def _next_upload_path(dest: Path) -> Path | None:
    """First free numbered name for an upload (``name (2).ext`` ... ``name (999).ext``).

    Returns None when every numbered name is taken, so the upload is refused instead
    of silently overwriting the original file.
    """
    if not dest.exists():
        return dest
    stem, ext = dest.stem, dest.suffix
    for i in range(2, 1000):
        cand = dest.with_name(f"{stem} ({i}){ext}")
        if not cand.exists():
            return cand
    return None


@app.post("/api/files/upload")
def files_upload(request: Request, body: UploadIn) -> dict[str, Any]:
    _authorise(request)
    from mewlith import office

    try:
        raw = base64.b64decode(body.data.split(",", 1)[-1], validate=True)
    except ValueError:
        raise HTTPException(400, "data must be base64") from None
    cap = max_upload()
    if len(raw) > cap:
        raise HTTPException(413, f"file too large (max {cap // 1048576} MB)")
    if tenancy.multiuser():
        limit = float(accounts.get_setting("storage_mb")) * 1048576
        if _dir_size(sandbox.default_root()) + len(raw) > limit:
            raise HTTPException(413, f"your storage is full ({limit / 1048576:g} MB) - delete some files first")
    d = _ws_path(body.dir)
    d.mkdir(parents=True, exist_ok=True)
    name = _safe_name(body.name)
    dest = _next_upload_path(_ws_path((d / name).relative_to(sandbox.default_root().resolve()).as_posix()))
    if dest is None:
        raise HTTPException(409, "too many files with this name - rename or delete one first")
    # write under a hidden temporary name, check it, then publish it
    probe = dest.with_name(".upload-" + secrets.token_hex(6) + dest.suffix)
    probe.write_bytes(raw)
    try:
        info = office.inspect_file(probe)
    except office.OfficeError as exc:
        probe.unlink(missing_ok=True)
        raise HTTPException(400, f"refused: {exc}") from None
    arch = None
    from mewlith import archives

    if archives.is_archive_name(dest.name) and dest.suffix.lower() not in (".docx", ".xlsx", ".pptx"):
        try:
            arch = archives.inspect_path(probe)
        except (archives.ArchiveError, OSError) as exc:
            probe.unlink(missing_ok=True)
            raise HTTPException(400, f"refused: {exc}") from None
        if not arch["safe"]:
            probe.unlink(missing_ok=True)
            raise HTTPException(400, "refused: unsafe archive - " + "; ".join(arch["problems"]))
    probe.replace(dest)
    notes: list[str] = []
    if arch:
        notes.append(f"{arch['format']} archive, {arch['files']} file(s), {arch['unpacked_bytes']:,} bytes unpacked")
        notes += arch["warnings"][:3]
    if info and info.get("macros"):
        notes.append("contains macros - Mewlith never runs them")
    if info and info.get("external_links"):
        notes.append(f"{len(info['external_links'])} external link(s) - not followed")
    return {"path": dest.relative_to(sandbox.default_root().resolve()).as_posix(), "size": len(raw), "notes": notes}


@app.get("/api/files/download")
def files_download(request: Request, path: str):
    _authorise(request)
    from fastapi.responses import FileResponse

    p = _ws_path(path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    return FileResponse(p, media_type="application/octet-stream", filename=p.name,
                        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})


class FileActionIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=400)
    action: Literal["open", "reveal", "save"]


@app.get("/api/files/actions")
def files_actions(request: Request) -> dict[str, Any]:
    """Which file-card buttons work for this client: Open / Show in folder / Save as need this computer."""
    _authorise(request)
    from mewlith import file_actions as fa

    local = _local(request)
    can = fa.available() if local else {"open": False, "reveal": False, "save_dialog": False}
    return {"local": local, "desktop": _desktop_shell(request), "platform": fa.platform() if local else "",
            **can}


@app.post("/api/files/action")
def files_action(request: Request, body: FileActionIn) -> dict[str, Any]:
    """Open a workspace file in its default app, show it in the file manager, or save a copy (OS dialog).

    Security: session token (never a LAN/mobile bearer or a hosted account - this acts on this computer),
    loopback only, a real file inside the default workspace (symlinks resolved, traversal and sensitive
    names refused by _ws_path), and "open" never runs programs or scripts (file_actions.runnable)."""
    _authorise(request, local_only=True)
    if not _local(request) or not _session_ok(request):
        raise HTTPException(403, "files can only be opened on the computer running Mewlith")
    from mewlith import file_actions as fa

    p = _ws_path(body.path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    try:
        if body.action == "open":
            fa.open_file(p)
            return {"ok": True}
        if body.action == "reveal":
            fa.reveal(p)
            return {"ok": True}
        return fa.save_copy(p)
    except fa.ActionError as exc:
        raise HTTPException(409 if exc.blocked else 422, {"message": str(exc), "blocked": exc.blocked}) from None
    except OSError as exc:
        raise HTTPException(422, {"message": f"couldn't do that ({exc.__class__.__name__})", "blocked": False}) from None


class FileDeleteIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=400)


@app.post("/api/files/delete")
def files_delete(request: Request, body: FileDeleteIn) -> dict[str, Any]:
    """Delete a file or folder inside the workspace (never the workspace itself)."""
    _authorise(request)
    import shutil as _sh

    p = _ws_path(body.path)
    root = sandbox.default_root().resolve()
    if p == root or p == root / "scratch" or not p.exists():
        raise HTTPException(404, "no such file")
    if p.is_dir() and not p.is_symlink():
        _sh.rmtree(p)
    else:
        p.unlink()
    return {"ok": True}


@app.get("/api/files/preview")
def files_preview(request: Request, path: str, page: int = 1):
    _authorise(request)
    import hashlib
    import shutil as _sh
    import tempfile as _tf

    from fastapi.responses import FileResponse

    from mewlith import office

    p = _ws_path(path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    ext = p.suffix.lower()
    headers = {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'"}
    if ext in _IMAGE_MIME:  # never SVG/HTML inline
        return FileResponse(p, media_type=_IMAGE_MIME[ext], headers=headers)
    if ext not in _PREVIEW_EXT:
        raise HTTPException(415, "no preview for this file type")
    page = max(1, min(int(page), 200))
    st = p.stat()
    key = hashlib.sha256(f"{p}|{st.st_mtime_ns}|{st.st_size}|{page}".encode()).hexdigest()[:24]
    from mewlith import home as _home

    cache = _home.home() / "cache" / "previews"
    cache.mkdir(parents=True, exist_ok=True)
    png = cache / f"{key}.png"
    if not png.exists():
        if not _sh.which("pdftoppm"):
            raise HTTPException(501, "previews need pdftoppm (poppler-utils)")
        try:
            with _tf.TemporaryDirectory(prefix="mewlith-prev-") as tmp:
                pdf = p if ext == ".pdf" else office.lo_convert(p, "pdf", Path(tmp), timeout=120)
                import subprocess as _sp

                _sp.run(["pdftoppm", "-png", "-r", "60", "-f", str(page), "-l", str(page), "-singlefile", str(pdf),
                         str(Path(tmp) / "pv")], capture_output=True, timeout=120, check=False)
                out = Path(tmp) / "pv.png"
                if not out.exists():
                    raise HTTPException(404, "no such page")
                _sh.move(str(out), png)
        except office.OfficeError as exc:
            raise HTTPException(422, str(exc)) from None
    return FileResponse(png, media_type="image/png", headers=headers)


@app.get("/api/files/inspect")
def files_inspect(request: Request, path: str, rows: int = 50) -> dict[str, Any]:
    """Archive tree, table preview, structured outline or the tail of a text file (all read-only)."""
    _authorise(request)
    from mewlith import archives
    from mewlith import datafiles as dfm

    p = _ws_path(path)
    if not p.is_file():
        raise HTTPException(404, "no such file")
    kind = _view_kind(p)
    rows = max(1, min(int(rows), 200))
    try:
        if kind == "archive":
            rep = archives.inspect_path(p)
            _, ms, _ = archives.members_path(p)
            entries = [m.as_dict() for m in sorted(ms, key=lambda m: m.name)[:3000]]
            return {"kind": "archive", "report": rep, "entries": entries, "truncated": len(ms) > 3000}
        if kind == "table":
            df, info = dfm.load_table(p, nrows=max(rows, 1000))
            head = df.head(rows)
            cells = [[None if v is None or (isinstance(v, float) and v != v) else str(v)[:200] for v in r]
                     for r in head.itertuples(index=False)]
            lines = len(df)
            if info["kind"] == "csv" and info.get("truncated_at_rows"):
                n, _ = dfm.count_lines(p, 5_000_000)  # big file: estimate from line count
                lines = max(len(df), n - (1 if info.get("header") else 0))
            return {"kind": "table", "columns": [str(c) for c in df.columns], "rows": cells, "total_rows": lines,
                    "estimated": bool(info.get("truncated_at_rows")),
                    "info": {k: v for k, v in info.items() if k in ("encoding", "delimiter", "header", "sheet", "kind")}}
        if kind == "data":
            if dfm.kind_of(p) == "sqlite":
                return {"kind": "data", "outline": [f"{t['type']} {t['name']} ({t['rows']} rows): {', '.join(t['columns'][:20])}"
                                                    for t in dfm.sqlite_schema(p)]}
            return {"kind": "data", "outline": dfm.outline(dfm.load_structured(p), max_depth=4)[:400]}
        if kind == "text":
            return {"kind": "text", "text": dfm.tail(p, 200)}
    except (archives.ArchiveError, dfm.DataError) as exc:
        raise HTTPException(422, str(exc)) from None
    raise HTTPException(415, "no inspector for this file type")


class ArchiveActionIn(BaseModel):
    action: str = Field(..., pattern="^(extract|pack|repack)$")
    path: str = Field(..., min_length=1, max_length=400)


@app.post("/api/files/archive")
def files_archive(request: Request, body: ArchiveActionIn) -> dict[str, Any]:
    """Extract an archive to a new sibling folder, zip a folder, or clean-repack an archive (workspace only)."""
    _authorise(request)
    from mewlith import archives

    p = _ws_path(body.path)
    root = sandbox.default_root().resolve()

    def unique(cand: Path) -> Path:
        if not cand.exists():
            return cand
        for i in range(2, 1000):
            c = cand.with_name(f"{cand.stem} ({i}){cand.suffix}" if cand.suffix else f"{cand.name} ({i})")
            if not c.exists():
                return c
        raise HTTPException(409, "too many copies")
    try:
        if body.action == "extract":
            if not p.is_file():
                raise HTTPException(404, "no such file")
            stem = p.name
            for ext in sorted(archives.ARCHIVE_EXTS, key=len, reverse=True):
                if stem.lower().endswith(ext):
                    stem = stem[: -len(ext)]
                    break
            dest = unique(p.with_name(stem or "extracted"))
            r = archives._extract(p, dest)
            return {"path": dest.relative_to(root).as_posix(), "files": r["files"]}
        if body.action == "pack":
            if not p.is_dir() or p == root:
                raise HTTPException(400, "choose a folder inside the workspace")
            out = unique(p.with_name(p.name + ".zip"))
            r = archives._create([p], out)
        else:
            if not p.is_file():
                raise HTTPException(404, "no such file")
            out = unique(p.with_name(p.name.rsplit(".", 1)[0].removesuffix(".tar") + "-repacked.zip"))
            r = archives.repack(p, out)
        return {"path": out.relative_to(root).as_posix(), "files": r["files"], "bytes": r["bytes_out"],
                "sha256": r["sha256"], "skipped": r["skipped_count"]}
    except archives.ArchiveError as exc:
        raise HTTPException(422, str(exc)) from None


# -- local apps, services, connectors ----------------------------------------------
@app.get("/api/apps")
def apps_list(request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import apps as apps_mod

    return {"apps": apps_mod.listing()}


@app.get("/api/services")
def services_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    from mewlith import services as services_mod

    return {"services": services_mod.status_list()}  # token presence only, never values


@app.get("/api/connectors")
def connectors_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    from mewlith import mcp_catalog

    return {"connectors": mcp_catalog.listing(), "connected_tools": len(MCP_TOOLS), "errors": MCP_ERRORS}


@app.post("/api/connectors/{cid}/{action}")
def connectors_toggle(cid: str, action: str, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import mcp_catalog

    if action == "enable":
        try:
            mcp_catalog.enable(cid)
        except KeyError:
            raise HTTPException(404, "no such connector") from None
    elif action == "disable":
        mcp_catalog.disable(cid)
    else:
        raise HTTPException(404, "unknown action")
    return {"ok": True, "connectors": mcp_catalog.listing(), "note": "reload connectors or restart to apply"}


@app.post("/api/connectors-reload")
def connectors_reload(request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    mcp_mod.close_all()
    tools, errors = mcp_mod.connect_all()
    MCP_TOOLS[:] = tools
    MCP_ERRORS[:] = errors
    return {"connected_tools": len(tools), "errors": errors}


@app.post("/api/actions/execute")
def actions_execute(body: ExecuteIn, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    return execute(body.action, confirmed=body.confirmed)


@app.post("/api/screen/explain")
def screen_explain(body: ScreenIn, request: Request):
    _authorise(request, local_only=True)
    if not body.confirmed:
        raise HTTPException(400, "screen capture needs confirmed: true")
    res = execute({"tool": "screenshot", "args": {"path": "mewlith-screen.png"}}, confirmed=True)
    if not res.get("ok"):
        raise HTTPException(500, res.get("error", "screenshot failed"))
    data = base64.b64encode(Path(res["result"]).read_bytes()).decode()
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": body.question},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
    ]}]
    return _run_chat(msgs, prefer=body.prefer, need_vision=True, keys=body.keys, client="desktop", desktop=True)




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


def run(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    import threading
    import webbrowser

    import uvicorn

    if tenancy.multiuser():
        check_port(host, port)
        return run_hosted(host, port)
    if host not in ("127.0.0.1", "localhost", "::1") and not config.env("MEWLITH_API_TOKEN"):
        raise SystemExit("Refusing to listen on a network interface without MEWLITH_API_TOKEN set.")
    check_port(host, port)
    global SCHEDULER
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"  # nosec B104 - display URL only
    launch = f"{url}?launch={new_launch_token(ttl=3600)}"
    write_session_file(url, port)
    print(f"{brand.name()} {__version__} is ready: {url}", flush=True)
    print(f"Open (one-time link): {launch}", flush=True)
    tools, errors = mcp_mod.connect_all()
    MCP_TOOLS[:] = tools
    MCP_ERRORS[:] = errors
    if tools:
        print(f"MCP: {len(tools)} tool(s) connected")
    for e in errors:
        print(f"MCP error: {e}")
    SCHEDULER = routines_mod.Scheduler(routine_runner)
    SCHEDULER.start()
    print(f"Workspace: {sandbox.root()}  ·  sandbox: {sandbox.mode()}  ·  approvals: {policy.mode()}  ·  routines: on", flush=True)
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(launch)).start()
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning", server_header=False)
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
