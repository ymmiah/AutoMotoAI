"""Phone-on-your-Wi-Fi access: pairing page and loopback-only controls."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from mewlith import brand, lan_access, tenancy
from mewlith.routes._common import CSP, _authorise, _is_loopback

router = APIRouter()

PAIR_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>__BRAND__ on your phone</title><style>
body{font-family:system-ui,sans-serif;background:#0d1117;color:#f3f4f6;margin:0;padding:24px}
main{max-width:420px;margin:8vh auto}h1{font-size:28px}p{font-size:17px;line-height:1.5;color:#c9d1d9}
input{width:100%;box-sizing:border-box;font-size:28px;letter-spacing:6px;text-align:center;padding:14px;
border-radius:12px;border:1px solid #444;background:#161b22;color:#fff}
button{width:100%;min-height:56px;margin-top:14px;font-size:18px;border:0;border-radius:12px;
background:#8b5cf6;color:#fff}.err{color:#fda4af;min-height:24px}</style></head><body><main>
<h1>__BRAND__ on your phone</h1>
<p>Type the 6-digit code shown on your computer. This works only on your own Wi-Fi,
and you can remove this phone at any time in Settings.</p>
<form id="f"><input id="code" inputmode="numeric" autocomplete="one-time-code"
placeholder="000000" aria-label="Pairing code"><p class="err" id="err"></p>
<button type="submit">Connect this phone</button></form></main><script>
const t=new URLSearchParams(location.search).get("t");
async function pair(secret){const r=await fetch("/api/lan/pair",{method:"POST",
headers:{"Content-Type":"application/json"},body:JSON.stringify({secret})});
if(r.ok){location.href="/";}else{document.getElementById("err").textContent=
"That code did not work. Check the code on your computer and try again.";}}
if(t){pair(t);}
document.getElementById("f").addEventListener("submit",e=>{e.preventDefault();
pair(document.getElementById("code").value);});
</script></body></html>"""


class PairIn(BaseModel):
    secret: str = Field(..., max_length=200)


class EnableIn(BaseModel):
    enabled: bool


def _port(request: Request) -> int:
    return int((request.scope.get("server") or (None, None))[1] or request.url.port or 8765)


def _loopback_only(request: Request) -> None:
    if tenancy.multiuser():
        raise HTTPException(403, "not available on a hosted server")
    _authorise(request, local_only=True)
    if not _is_loopback(request):
        raise HTTPException(403, "phone access is managed on this computer only")


@router.get("/pair", response_class=HTMLResponse)
def pair_page(request: Request):
    client = request.client.host if request.client else ""
    if not lan_access.is_private_client(client):
        return HTMLResponse("Not available.", status_code=403)
    return HTMLResponse(brand.fill(PAIR_PAGE), headers={
        "Content-Security-Policy": CSP, "Cache-Control": "no-store"})


@router.post("/api/lan/pair")
def pair(request: Request, body: PairIn):
    client = request.client.host if request.client else ""
    if tenancy.multiuser() or not lan_access.is_private_client(client):
        raise HTTPException(403, "pairing is only for your own network")
    ua = request.headers.get("user-agent", "")
    name = "Phone"
    for label in ("iPhone", "iPad", "Android"):
        if label in ua:
            name = label
            break
    token = lan_access.pair(body.secret, name)
    if not token:
        raise HTTPException(401, "that code did not work")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(lan_access.COOKIE, token, httponly=True, samesite="strict",
                    path="/", max_age=30 * 24 * 3600)
    return resp


@router.get("/api/lan/status")
def status(request: Request) -> dict[str, Any]:
    _loopback_only(request)
    return lan_access.status(_port(request))


@router.post("/api/lan/enable")
def enable(request: Request, body: EnableIn) -> dict[str, Any]:
    _loopback_only(request)
    lan_access.set_enabled(body.enabled)
    return lan_access.status(_port(request))


@router.post("/api/lan/pairing")
def pairing(request: Request) -> dict[str, Any]:
    _loopback_only(request)
    return lan_access.new_pairing(_port(request))


@router.post("/api/lan/revoke/{device_id}")
def revoke(request: Request, device_id: str) -> dict[str, Any]:
    _loopback_only(request)
    if not lan_access.revoke(device_id):
        raise HTTPException(404, "phone not found")
    return lan_access.status(_port(request))
