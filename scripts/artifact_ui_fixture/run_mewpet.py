"""Record the actual guarded browser MewPet preview; not a real desktop capture."""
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
frames=out/"frames";frames.mkdir()
fixture=Path(__file__).resolve().parent;source=fixture.parents[1]
for d in ("home","data","workspace"):(out/d).mkdir()
env={k:v for k,v in os.environ.items() if k in ("PATH","LANG","LC_ALL","SYSTEMROOT","WINDIR","TEMP","TMP","LD_LIBRARY_PATH")}
with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
launch=out/"launch.json";log=out/"blocked-network.log"
env.update({"HOME":str(out/"home"),"USERPROFILE":str(out/"home"),"MEWLITH_DATA_DIR":str(out/"data"),
    "MEWLITH_WORKSPACE":str(out/"workspace"),"MEWLITH_OFFLINE":"1","MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL":"1",
    "MEWLITH_MEWPET_EXPERIMENTAL":"1","MEWLITH_SANDBOX":"local","MEWLITH_RATE_LIMIT":"0",
    "FIXTURE_PORT":str(port),"FIXTURE_LAUNCH":str(launch),"FIXTURE_NETWORK_LOG":str(log),
    "PYTHONPATH":str(fixture/"guard")+os.pathsep+str(source)})
base=f"http://127.0.0.1:{port}"
results={"runtime":"actual Chromium Mewlith source preview; simulated desktop only","checks":{}}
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
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,args=["--no-sandbox","--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
        context=browser.new_context(viewport={"width":1440,"height":900},color_scheme="dark",service_workers="block")
        denied=[];errors=[]
        def route(r):
            if r.request.url.startswith(base+"/"):r.continue_()
            else:denied.append("nonfixture");r.abort()
        context.route("**/*",route)
        page=context.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
        frame_no=0
        def record(n):
            # Sequential screenshots of rendered live state, at a fixed
            # sample cadence. Nothing is drawn or composited after capture.
            global frame_no
            for _ in range(n):
                page.screenshot(path=str(frames/f"frame-{frame_no:04d}.png"))
                frame_no+=1
                page.wait_for_timeout(70)
        def still(name):
            page.screenshot(path=str(out/name))
        try:
            page.goto(base+"/?launch="+data["token"],wait_until="domcontentloaded")
            page.locator(".hero").wait_for(timeout=20000)
            page.evaluate("()=>location.hash='#/mewpet'")
            page.get_by_text("Make MewPet yours",exact=True).wait_for()
            pet=page.locator(".mp-pet")
            slider=page.get_by_role("slider",name="Pet size")
            assert pet.is_visible() and pet.get_attribute("data-walking")=="false"
            slider.fill("64")
            assert abs(pet.bounding_box()["width"]-64)<1
            results["checks"]["small_size"]=True;still("01-mewpet-small-windows.png");record(12)
            x=pet.bounding_box()["x"]
            page.get_by_role("button",name="Start walking").click()
            record(24)
            assert abs(pet.bounding_box()["x"]-x)>20
            results["checks"]["actual_walking"]=True
            slider.fill("160")
            assert abs(pet.bounding_box()["width"]-160)<1
            still("02-mewpet-large-windows.png");record(15)
            page.get_by_role("button",name="Pause walking").click()
            x=pet.bounding_box()["x"];record(9)
            assert abs(pet.bounding_box()["x"]-x)<1
            results["checks"]["pause_and_large"]=True
            bb=pet.bounding_box()
            stage=page.locator(".mp-stage").bounding_box()
            start_x=bb["x"]+bb["width"]/2;start_y=bb["y"]+bb["height"]/2
            target_x=stage["x"]+stage["width"]*.35;target_y=stage["y"]+35+bb["height"]/2
            page.mouse.move(start_x,start_y);page.mouse.down();page.mouse.move(target_x,target_y,steps=12);page.mouse.up()
            moved=pet.bounding_box()
            assert abs(moved["x"]-bb["x"])+abs(moved["y"]-bb["y"])>40
            results["checks"]["drag"]=True;record(8)
            pet.click();page.get_by_text("Hello! I’m MewPet.",exact=True).wait_for()
            assert page.get_by_role("link",name="Open Mewlith chat").get_attribute("href")=="#/new"
            mb=page.locator(".mp-menu").bounding_box();pb=pet.bounding_box()
            assert mb["x"]+mb["width"]<=pb["x"]+1 or mb["x"]>=pb["x"]+pb["width"]-1 or mb["y"]+mb["height"]<=pb["y"]+1 or mb["y"]>=pb["y"]+pb["height"]-1
            results["checks"]["menu_does_not_cover_pet"]=True
            results["checks"]["chat_menu_no_authority"]=True;still("03-mewpet-menu.png");record(12)
            page.get_by_role("button",name="Close",exact=True).click()
            page.get_by_role("button",name="macOS",exact=True).click()
            assert page.locator(".mp-stage").get_attribute("data-platform")=="macos"
            still("04-mewpet-macos-concept.png");record(10)
            page.get_by_role("button",name="Linux",exact=True).click()
            assert page.locator(".mp-stage").get_attribute("data-platform")=="linux"
            still("05-mewpet-linux-concept.png");record(10)
            page.get_by_role("button",name="Hide pet").click();assert not pet.is_visible();record(6)
            page.get_by_role("button",name="Show pet").click();assert pet.is_visible()
            results["checks"]["platforms_and_hide_show"]=True
            page.emulate_media(reduced_motion="reduce")
            page.get_by_text("Reduced motion · walking disabled",exact=True).wait_for()
            assert page.get_by_role("button",name="Start walking").is_disabled()
            results["checks"]["reduced_motion"]=True;record(7)
            page.emulate_media(reduced_motion="no-preference")
            page.get_by_role("button",name="Start walking").wait_for()
            page.set_viewport_size({"width":390,"height":844})
            page.wait_for_timeout(250)
            box=pet.bounding_box();stage=page.locator(".mp-stage").bounding_box()
            assert box["x"]>=stage["x"]-1 and box["x"]+box["width"]<=stage["x"]+stage["width"]+1
            results["checks"]["responsive_bounds"]=True
            still("06-mewpet-mobile-viewport.png")
            results["frames"]=frame_no
        except Exception as e:
            results["error"]=repr(e);still("failure.png")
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
# Silent video from actual sampled browser frames, no music/audio track.
subprocess.run(["ffmpeg","-nostdin","-v","error","-framerate","10","-i",str(frames/"frame-%04d.png"),
                "-vf","scale=1280:-2","-c:v","libx264","-pix_fmt","yuv420p","-crf","22","-movflags","+faststart","-an",
                str(out/"MewPet-live-preview.mp4")],check=True,timeout=90)
