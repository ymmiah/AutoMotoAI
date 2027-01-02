"""Actual local browser retention review and removal against synthetic data."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
from playwright.sync_api import sync_playwright

p=argparse.ArgumentParser()
p.add_argument("--output",type=Path,required=True)
p.add_argument("--chromium",type=Path,required=True)
a=p.parse_args()
out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
fixture=Path(__file__).resolve().parent;source=fixture.parents[1]
for d in ("home","data","workspace"):(out/d).mkdir()
env={k:v for k,v in os.environ.items() if k in ("PATH","LANG","LC_ALL","SYSTEMROOT","WINDIR","TEMP","TMP","LD_LIBRARY_PATH")}
with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
launch=out/"launch.json";log=out/"blocked-network.log"
env.update({"HOME":str(out/"home"),"USERPROFILE":str(out/"home"),"MEWLITH_DATA_DIR":str(out/"data"),
    "MEWLITH_WORKSPACE":str(out/"workspace"),"MEWLITH_OFFLINE":"1","MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL":"1",
    "MEWLITH_MANAGED_RETENTION_EXPERIMENTAL":"1","FIXTURE_RETENTION":"1","MEWLITH_SANDBOX":"local","MEWLITH_RATE_LIMIT":"0",
    "FIXTURE_PORT":str(port),"FIXTURE_LAUNCH":str(launch),"FIXTURE_NETWORK_LOG":str(log),
    "PYTHONPATH":str(fixture/"guard")+os.pathsep+str(source)})
base=f"http://127.0.0.1:{port}"
results={"runtime":"actual Chromium, synthetic managed copies only","checks":{}}
with (out/"server.log").open("w") as sf:
 server=subprocess.Popen([sys.executable,str(fixture/"seed_server.py")],cwd=source,env=env,stdout=sf,stderr=subprocess.STDOUT)
 try:
    for _ in range(120):
        if server.poll() is not None:raise RuntimeError("Fixture server exited")
        if launch.exists():
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(base+"/api/health",timeout=1):break
            except OSError:pass
        time.sleep(.25)
    else:raise RuntimeError("Fixture server not ready")
    data=json.loads(launch.read_text());launch.unlink()
    blobroot=out/"data"/"artifact-catalog"/"blobs"
    unique=blobroot/data["unique_sha"];shared=blobroot/data["shared_sha"]
    original=out/"workspace"/"Original-report.txt"
    assert unique.is_file() and shared.is_file() and original.is_file()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,args=["--no-sandbox","--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
        ctx=browser.new_context(viewport={"width":1440,"height":900},color_scheme="dark",service_workers="block")
        denied=[];errors=[]
        def route(r):
            if r.request.url.startswith(base+"/"):r.continue_()
            else:denied.append("nonfixture");r.abort()
        ctx.route("**/*",route)
        page=ctx.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
        try:
            page.goto(base+"/?launch="+data["token"],wait_until="domcontentloaded")
            page.locator(".hero").wait_for(timeout=20000)
            page.evaluate("()=>location.hash='#/files'")
            page.get_by_text("Managed chat copies",exact=True).wait_for()
            results["checks"]["inventory_visible"]=True
            page.screenshot(path=str(out/"01-retained-inventory.png"))
            review=page.get_by_role("button",name="Review "+data["retention_scope"])
            review.click()
            page.get_by_text("Old-report.txt (ready)",exact=True).wait_for()
            page.get_by_text("Shared-notes.txt (ready)",exact=True).wait_for()
            assert unique.exists() and shared.exists()
            results["checks"]["exact_review_genuine_no_delete"]=True
            page.screenshot(path=str(out/"02-retention-review.png"))
            page.get_by_role("button",name="Cancel",exact=True).click()
            assert unique.exists() and shared.exists() and original.exists()
            results["checks"]["cancel_preserved_bytes"]=True
            review.click()
            remove=page.get_by_role("button",name="Permanently remove managed copies",exact=True)
            remove.wait_for()
            with page.expect_response(lambda r:r.url==base+"/api/files/managed-retention/remove") as response:
                remove.click()
            outcome=response.value.json()
            assert response.value.status==200 and outcome["records_removed"]==2 and outcome["blobs_removed"]==1 and outcome["shared_preserved"]==1
            page.get_by_text("No retained copies from deleted chats.",exact=True).wait_for()
            assert not unique.exists() and shared.is_file() and original.read_bytes()==b"Synthetic retained managed copy"
            results["checks"]["explicit_remove_exclusive_only"]=True
            results["checks"]["shared_and_original_bytes_preserved"]=True
            page.screenshot(path=str(out/"03-retention-verified.png"))
        except Exception as e:
            results["error"]=repr(e);page.screenshot(path=str(out/"failure.png"))
        finally:
            results["blocked_browser_requests"]=len(denied);results["page_errors"]=errors;browser.close()
 finally:
    server.terminate()
    try:server.wait(timeout=15)
    except subprocess.TimeoutExpired:server.kill();server.wait()
    launch.unlink(missing_ok=True)
    lines=log.read_text().splitlines() if log.exists() else []
    results["blocked_external_python_attempts"]=sum(x.startswith("external") for x in lines)
    results["blocked_local_python_attempts"]=sum(x.startswith("local") for x in lines)
    (out/"results.json").write_text(json.dumps(results,indent=2))
    print(json.dumps(results,indent=2))
if "error" in results:raise SystemExit(1)
