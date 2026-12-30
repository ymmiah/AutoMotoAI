"""Pages and session launch routes."""

from __future__ import annotations

import hmac
from typing import Any
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from mewlith import __version__, brand, hosted, tenancy
from mewlith.routes._common import CODENAME, COOKIE, CSP, LOCKED_PAGE, OS_LABEL, SESSION_TOKEN, WEB_DIR, _authorise, _desktop_shell, _is_loopback, _lan_ok, _use_launch_token, new_launch_token

router = APIRouter()


@router.get("/", response_class=HTMLResponse)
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
    if not ((_is_loopback(request) and cookie and hmac.compare_digest(cookie, SESSION_TOKEN)) or _lan_ok(request)):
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


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/", status_code=303)


@router.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request):
    """First-admin page. The one-time code is in the server log, never on this page."""
    return _auth_page("setup.html", {"Content-Security-Policy": CSP, "Cache-Control": "no-store"})


@router.post("/api/session/launch")
def session_launch(request: Request) -> dict[str, Any]:
    """Mint a one-time browser launch URL (CLI ``mewlith open`` and the VS Code extension use it)."""
    _authorise(request, local_only=True)
    if not _is_loopback(request):
        raise HTTPException(403, "local only")
    # Built from the socket we listen on, not the Host header: the link carries a login token.
    port = (request.scope.get("server") or (None, None))[1] or request.url.port or 8765
    return {"url": f"http://127.0.0.1:{int(port)}/?launch={new_launch_token()}"}


@router.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "app": brand.name(), "brand": brand.name(), "codename": CODENAME, "engine_name": brand.ENGINE_NAME, "version": __version__, "os": OS_LABEL}
