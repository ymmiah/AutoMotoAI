"""Reproducible guarded browser acceptance. Creates only a new fixture directory."""
import argparse,hashlib,json,os,pathlib,socket,subprocess,sys,time,urllib.request
from playwright.sync_api import sync_playwright
p=argparse.ArgumentParser();p.add_argument("--output",required=True,type=pathlib.Path);p.add_argument("--chromium",required=True,type=pathlib.Path);p.add_argument("--extra-studio",action="store_true");a=p.parse_args()
out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
src=pathlib.Path(__file__).resolve().parents[2];fixtures=pathlib.Path(__file__).resolve().parent
(out/"home").mkdir();(out/"data").mkdir();(out/"workspace").mkdir()
# Exact loopback only. Strip inherited auth/config/provider variables.
env={k:v for k,v in os.environ.items() if k in ("PATH","LANG","LC_ALL","SYSTEMROOT","WINDIR","TEMP","TMP","LD_LIBRARY_PATH")}
with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
launch=out/"launch.json";log=out/"blocked-network.log"
env.update({"HOME":str(out/"home"),"USERPROFILE":str(out/"home"),"MEWLITH_DATA_DIR":str(out/"data"),
"MEWLITH_WORKSPACE":str(out/"workspace"),"MEWLITH_OFFLINE":"1","MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL":"1",
"MEWLITH_SANDBOX":"local","MEWLITH_RATE_LIMIT":"0","FIXTURE_PORT":str(port),"FIXTURE_LAUNCH":str(launch),
"FIXTURE_NETWORK_LOG":str(log),"PYTHONPATH":str(fixtures/"guard")+os.pathsep+str(src)})
if a.extra_studio:env["FIXTURE_EXTRA_STUDIO"]="1"
initial=10 if a.extra_studio else 8
base=f"http://127.0.0.1:{port}";results={"checks":{},"runtime":"actual Chromium source app; synthetic data"}
with (out/"server.log").open("w") as sf:
 server=subprocess.Popen([sys.executable,str(fixtures/"seed_server.py")],cwd=src,env=env,stdout=sf,stderr=subprocess.STDOUT)
 try:
    for _ in range(120):
        if server.poll() is not None:raise RuntimeError("Fixture server exited")
        if launch.exists():
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(base+"/api/health",timeout=1):break
            except OSError:pass
        time.sleep(.25)
    else:raise RuntimeError("Fixture server did not become ready")
    data=json.loads(launch.read_text());launch.unlink();cid=data["cid"]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=str(a.chromium.resolve()),headless=True,args=["--no-sandbox","--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"])
        context=browser.new_context(viewport={"width":1440,"height":900},color_scheme="dark",service_workers="block")
        blocked=[];errors=[];dialogs=[]
        def route(r):
            if r.request.url.startswith(base+"/"):r.continue_()
            else:blocked.append("nonfixture");r.abort()
        context.route("**/*",route)
        page=context.new_page();page.on("pageerror",lambda e:errors.append(str(e)));page.on("dialog",lambda d:(dialogs.append(d.message),d.dismiss()))
        def card(name):return page.locator("[data-managed-artifact]").filter(has_text=name).locator(".out-open")
        def chat(expected=initial):
            page.evaluate("(id)=>location.hash='#/c/'+id",cid)
            page.locator("[data-managed-artifact]").first.wait_for(timeout=20000)
            assert page.locator("[data-managed-artifact]").count()==expected
        try:
            page.goto(base+"/?launch="+data["token"],wait_until="domcontentloaded")
            page.locator(".hero").wait_for(timeout=20000);chat()
            results["checks"]["restored_cards"]=initial;page.screenshot(path=str(out/"01-chat.png"))
            if a.extra_studio:
                card("silent-fixture_Storyboard_Final.mp4").click()
                page.wait_for_function("()=>document.querySelector('#pvBody video')?.readyState>=1 && document.querySelector('#pvBody video')?.duration>0")
                results["checks"]["actual_silent_mp4_metadata"]=True
                page.locator("#pvBody video").evaluate("v=>{v.muted=true;return v.play()}")
                page.wait_for_function("()=>document.querySelector('#pvBody video')?.currentTime>0.25")
                page.locator("#pvBody video").evaluate("v=>v.pause()")
                results["checks"]["actual_silent_mp4_playback"]=True
                page.screenshot(path=str(out/"11-video-in-chat.png"))
                card("mewlith-research-typst-review.zip").click()
                page.get_by_text("Archive listing only",exact=False).wait_for()
                assert "manifest.review.json" in page.locator("#pvBody pre").inner_text()
                results["checks"]["zip_listing_no_extraction"]=True
                page.screenshot(path=str(out/"12-zip-in-chat.png"))
            card("Four-page-report.pdf").click();page.wait_for_function("()=>document.querySelector('#pvBody img')?.naturalWidth>0")
            page.locator("#pvBody [data-page]").fill("4");page.locator("[data-go]").click()
            page.wait_for_function("()=>document.querySelector('#pvBody img')?.naturalWidth>0 && document.querySelector('#pvBody [data-page]')?.value==='4'")
            results["checks"]["pdf_page4"]=True;page.screenshot(path=str(out/"02-pdf.png"))
            card("Expenses.xlsx").click();page.locator("[data-sheet]").select_option("1");page.get_by_text("Second worksheet",exact=True).wait_for()
            results["checks"]["worksheet2"]=True;page.screenshot(path=str(out/"03-sheet.png"))
            card("Report.docx").click();page.locator("[data-next]").click();page.get_by_text("Document fixture paragraph 55",exact=False).wait_for()
            results["checks"]["docx_group2"]=True
            card("Slides.pptx").click();page.locator("[data-next]").click();page.get_by_text("Second slide",exact=False).wait_for()
            results["checks"]["pptx_slide2"]=True
            card("Unknown.custom").click();page.get_by_text("Internal preview unavailable",exact=True).wait_for();results["checks"]["unknown"]=True
            card("source.html").click();page.locator("#pvBody pre").wait_for();assert "must not execute" in page.locator("#pvBody pre").inner_text() and not dialogs;results["checks"]["html_inert"]=True
            v=page.locator("[data-managed-artifact]").filter(has_text="Versioned.txt");v.get_by_role("button",name="Versions",exact=True).click();v.get_by_role("combobox").select_option("1");v.get_by_role("button",name="Open revision").click();page.get_by_text("First revision",exact=True).wait_for();results["checks"]["revision1"]=True
            # User-selected historical revision: actual browser download, not an API mock.
            page.locator("#pvOpenWith").click()
            page.get_by_text("Native chooser unavailable. No application opens automatically.",exact=False).wait_for()
            page.screenshot(path=str(out/"10-external-copy-review.png"))
            with page.expect_download(timeout=20000) as old_download:
                page.get_by_role("menuitem",name="Save verified copy",exact=True).click()
            old=old_download.value
            raw=pathlib.Path(old.path()).read_bytes()
            assert raw==b"First revision" and old.suggested_filename=="Versioned-r1-"+hashlib.sha256(raw).hexdigest()[:12]+".txt"
            results["checks"]["historical_verified_download"]=True
            with page.expect_download(timeout=20000) as card_old_download:
                v.get_by_role("link",name="Save r1",exact=True).click()
            assert pathlib.Path(card_old_download.value.path()).read_bytes()==b"First revision"
            results["checks"]["card_selected_revision_download"]=True
            v.get_by_role("combobox").select_option("2")
            with page.expect_download(timeout=20000) as latest_download:
                v.get_by_role("link",name="Save r2",exact=True).click()
            latest=latest_download.value
            raw=pathlib.Path(latest.path()).read_bytes()
            assert raw==b"Second revision" and latest.suggested_filename=="Versioned-r2-"+hashlib.sha256(raw).hexdigest()[:12]+".txt"
            results["checks"]["latest_verified_download"]=True
            unknown=page.locator("[data-managed-artifact]").filter(has_text="Unknown.custom")
            unknown.locator(".out-open").click()
            page.get_by_text("Internal preview unavailable",exact=True).wait_for()
            with page.expect_download(timeout=20000) as neutral_download:
                page.get_by_role("link",name="Save verified copy",exact=True).click()
            neutral=neutral_download.value
            assert pathlib.Path(neutral.path()).read_bytes()==b"unknown" and neutral.suggested_filename.endswith(".custom.download")
            results["checks"]["unknown_neutral_download"]=True
            page.reload();page.locator("[data-managed-artifact]").first.wait_for();assert page.locator("[data-managed-artifact]").count()==initial;results["checks"]["reload_no_duplicates"]=True
            def handoff(name,label):
                card(name).click();page.locator("#pvOpenWith").click();page.get_by_role("menuitem",name=label,exact=True).click()
            handoff("Report.docx","Open in Document Assistant (copy)");page.wait_for_function("()=>document.querySelector('#daExtracted')?.textContent.includes('Document fixture paragraph 55')")
            results["checks"]["document_studio"]=True;page.locator("#toggleInfo").click();page.locator("#daExtracted").scroll_into_view_if_needed();page.screenshot(path=str(out/"04-document-studio.png"))
            page.locator("#daNew").click()
            page.locator("#daName").fill("Studio report")
            page.locator("#daSource").fill("# Studio export\n\nSynthetic report content.")
            page.locator("#daExportWord").click()
            page.get_by_text("Export saved to chat",exact=True).wait_for(timeout=30000)
            page.get_by_role("link",name="Open output chat",exact=True).click()
            page.wait_for_function("n=>document.querySelectorAll('[data-managed-artifact]').length===n",arg=initial+1)
            results["checks"]["actual_document_export_returns_to_chat"]=True
            handoff("Expenses.xlsx","Open in Spreadsheet Studio (copy)");page.wait_for_function("()=>[...document.querySelectorAll('#ssGrid input.ss-cell')].some(e=>e.value==='Materials')")
            results["checks"]["spreadsheet_studio"]=True;page.locator("#toggleInfo").click();page.locator("#ssGrid").scroll_into_view_if_needed();page.screenshot(path=str(out/"05-spreadsheet-studio.png"))
            page.locator("#ssExport").click();page.get_by_text("Export saved to chat",exact=True).wait_for(timeout=30000)
            page.locator("#studio-export-card").screenshot(path=str(out/"06-studio-export-card.png"))
            page.get_by_role("link",name="Open output chat",exact=True).click()
            page.wait_for_function("n=>document.querySelectorAll('[data-managed-artifact]').length===n",arg=initial+2)
            results["checks"]["actual_spreadsheet_export_returns_to_chat"]=True
            page.screenshot(path=str(out/"07-exported-chat.png"))
            handoff("Cover.png","Open in Visual Studio (copy)");page.wait_for_function("()=>document.querySelector('#vsName')?.value.toLowerCase().includes('cover')")
            results["checks"]["visual_studio"]=True;page.locator("#toggleInfo").click();page.screenshot(path=str(out/"08-visual-studio.png"))
            page.locator("#vsAdvExport summary").click()
            page.locator("#vsFormat").select_option("png")
            with page.expect_response(lambda r:"/api/visual/studio/export?" in r.url and r.request.method=="POST") as completed:
                page.locator("#vsExport").click()
            generated=completed.value.json()["chat_artifact"]
            page.get_by_text("Export saved to chat",exact=True).wait_for(timeout=30000)
            page.get_by_role("link",name="Open output chat",exact=True).click()
            page.wait_for_function("n=>document.querySelectorAll('[data-managed-artifact]').length===n",arg=initial+3)
            results["checks"]["actual_visual_export_returns_to_chat"]=True
            page.locator('[data-managed-artifact="'+generated["artifact_id"]+'"] .out-open').click()
            page.wait_for_function("()=>document.querySelector('#pvBody img')?.naturalWidth>0")
            page.screenshot(path=str(out/"09-final-visual-export-chat.png"))
        except Exception as e:
            results["error"]=repr(e);page.screenshot(path=str(out/"failure.png"))
        finally:
            results["blocked_browser_requests"]=len(blocked);results["page_errors"]=errors;browser.close()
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
