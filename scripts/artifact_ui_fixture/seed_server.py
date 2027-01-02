"""Start the actual source engine on synthetic data only."""
import io
import json
import os
import socket
import subprocess
import shutil
import zipfile
import hashlib
assert socket.socket.connect.__module__ == 'sitecustomize', 'No-egress guard required'
from pathlib import Path
from docx import Document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from reportlab.pdfgen import canvas
from mewlith import __version__, disclaimer, settings, server
from mewlith.artifact_catalog import ArtifactCatalog
from mewlith.conversations import Conversations
from mewlith.routes._common import new_launch_token
import uvicorn

assert os.environ["MEWLITH_OFFLINE"]=="1"
assert os.environ["MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL"]=="1"
assert os.environ["MEWLITH_DATA_DIR"].endswith("/data")
# This is a disposable synthetic fixture; no real user's agreement is recorded.
settings.update({"offline":True,"free_public_ai":False,"intro_seen_version":__version__,"intro_on_updates":False})
settings.record_disclaimer(disclaimer.record(disclaimer.load()["version"],__version__))
conv=Conversations();cid=conv.create("File viewer synthetic acceptance")["id"]
conv.add_message(cid,"user","Test files for the local viewer.")
conv.add_message(cid,"assistant","Synthetic fixture files, not customer data.")
catalog=ArtifactCatalog()
def add(name, raw, key=None):
    aid=catalog.begin(cid,key or name,"fixture",name)["artifact_id"]
    catalog.publish(cid,aid,io.BytesIO(raw))
    return aid
b=io.BytesIO();c=canvas.Canvas(b)
for i in range(1,5):
    c.setFont("Helvetica-Bold",20);c.drawString(70,720,"Synthetic report — page "+str(i));c.showPage()
c.save();add("Four-page-report.pdf",b.getvalue())
b=io.BytesIO();d=Document()
for i in range(1,71):d.add_paragraph("Document fixture paragraph "+str(i))
d.save(b);add("Report.docx",b.getvalue())
b=io.BytesIO();w=Workbook();w.active.title="January";w.active.append(["Expense","Amount"]);w.active.append(["Materials",42]);w.create_sheet("February").append(["Second worksheet",17]);w.save(b);add("Expenses.xlsx",b.getvalue())
b=io.BytesIO();p=Presentation()
for title in ["First slide","Second slide"]:
    sl=p.slides.add_slide(p.slide_layouts[0]);sl.shapes.title.text=title
p.save(b);add("Slides.pptx",b.getvalue())
b=io.BytesIO();Image.new("RGB",(640,480),"#5078cc").save(b,"PNG");add("Cover.png",b.getvalue())
add("Unknown.custom",b"unknown")
add("source.html",b"<script>alert('must not execute')</script>")
aid=add("Versioned.txt",b"First revision")
catalog.publish(cid,aid,io.BytesIO(b"Second revision"),expected_revision=1)
if os.environ.get("FIXTURE_EXTRA_STUDIO")=="1":
    from mewlith import studio_exports, sandbox
    project=sandbox.default_root()/"silent-fixture"
    (project/"exports").mkdir(parents=True)
    video=project/"exports"/"silent-fixture_Storyboard_Final.mp4"
    ff=shutil.which("ffmpeg")
    assert ff, "FFmpeg required for actual silent video fixture"
    subprocess.run([ff,"-nostdin","-v","error","-f","lavfi","-i","color=c=blue:s=320x180:r=10",
                    "-t","1","-an","-c:v","libx264","-pix_fmt","yuv420p",str(video)],check=True,timeout=20)
    assert studio_exports.attach_director(cid,project,video)["chat_artifact"]
    packed=io.BytesIO()
    with zipfile.ZipFile(packed,"w") as archive:
        archive.writestr("manifest.review.json","{}")
        archive.writestr("manuscript.typ","= Synthetic manuscript")
    raw=packed.getvalue()
    assert studio_exports.attach_developer_zip(cid,{"filename":"mewlith-research-typst-review.zip",
        "zip_sha256":hashlib.sha256(raw).hexdigest()},raw)["chat_artifact"]
launch={"cid":cid,"token":new_launch_token(ttl=3600)}
if os.environ.get("FIXTURE_RETENTION")=="1":
    from mewlith import sandbox
    assert os.environ.get("MEWLITH_MANAGED_RETENTION_EXPERIMENTAL")=="1"
    orphan=conv.create("Synthetic deleted chat")["id"]
    unique=b"Synthetic retained managed copy"
    shared=b"Synthetic shared revision"
    a=catalog.begin(orphan,"unique","fixture","Old-report.txt")["artifact_id"]
    catalog.publish(orphan,a,io.BytesIO(unique))
    a=catalog.begin(orphan,"shared","fixture","Shared-notes.txt")["artifact_id"]
    catalog.publish(orphan,a,io.BytesIO(shared))
    add("Active-shared.txt",shared)
    root=sandbox.default_root();root.mkdir(parents=True,exist_ok=True)
    (root/"Original-report.txt").write_bytes(unique)
    assert conv.delete(orphan)
    launch.update({"retention_scope":orphan,"unique_sha":hashlib.sha256(unique).hexdigest(),"shared_sha":hashlib.sha256(shared).hexdigest()})
Path(os.environ["FIXTURE_LAUNCH"]).write_text(json.dumps(launch))
uvicorn.run(server.app,host="127.0.0.1",port=int(os.environ["FIXTURE_PORT"]),proxy_headers=False,log_level="warning")
