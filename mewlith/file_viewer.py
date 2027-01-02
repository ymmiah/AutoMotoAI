"""Bounded offline preview of authorised snapshots. No active HTML or macros."""
from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import zipfile
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore

from fastapi import HTTPException

MAX_VIEW_BYTES = 60 * 1024 * 1024
MAX_PAGES = 10_000
CHUNK = 1024 * 1024
VIEW_SLOTS = BoundedSemaphore(2)
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
TEXT = {".txt", ".md", ".log", ".json", ".html", ".htm", ".xml", ".csv", ".tsv", ".py", ".js", ".css", ".yaml", ".yml"}


@contextmanager
def materialise(stream, name: str, expected_sha256: str | None = None):
    """Copy the authorised descriptor before parsing; never consume a path from the UI."""
    if not VIEW_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "Preview workers are busy. Try again.")
    try:
        suffix = Path(name).suffix.lower()
        with tempfile.TemporaryDirectory(prefix="mewlith-view-") as tmp:
            path = Path(tmp) / ("input" + suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix) else "input")
            before = os.fstat(stream.fileno())
            if before.st_size > MAX_VIEW_BYTES:
                raise HTTPException(413, "File exceeds the internal preview limit.")
            h, size = hashlib.sha256(), 0
            with path.open("wb") as dest:
                while block := stream.read(CHUNK):
                    size += len(block)
                    if size > MAX_VIEW_BYTES:
                        raise HTTPException(413, "File exceeds the internal preview limit.")
                    h.update(block)
                    dest.write(block)
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or size != before.st_size:
                raise HTTPException(409, "File changed during preview.")
            if expected_sha256 and h.hexdigest() != expected_sha256:
                raise HTTPException(409, "Artifact integrity verification failed.")
            yield path
    finally:
        VIEW_SLOTS.release()


def _page(page: int, count: int):
    if count < 1 or count > MAX_PAGES or not 1 <= page <= count:
        raise HTTPException(404, "Page outside supported range.")


def _pdf_count(path: Path) -> int:
    if not shutil.which("pdfinfo"):
        raise HTTPException(501, "PDF preview requires the optional local Poppler tools.")
    try:
        proc = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=30, check=True)
        count = int(re.search(r"(?m)^Pages:\s+(\d+)", proc.stdout).group(1))
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        raise HTTPException(422, "PDF page count unavailable.") from None
    _page(1,count)
    return count


def _package(path: Path):
    from mewlith import office
    try:
        office.inspect_file(path)
        with zipfile.ZipFile(path) as z:
            entries=z.infolist()
            if sum(e.file_size for e in entries)>64*1024*1024 or any(e.file_size>8*1024*1024 for e in entries):
                raise HTTPException(413,"Office package exceeds the safe internal preview limit.")
            for e in entries:
                if e.filename.lower().endswith((".xml",".rels")):
                    raw=z.read(e)
                    if b"\x00" in raw or re.search(rb"<!\s*(DOCTYPE|ENTITY)",raw,re.I):
                        raise HTTPException(422,"Unsupported or unsafe Office XML.")
    except (office.OfficeError, zipfile.BadZipFile, OSError):
        raise HTTPException(422,"Office package could not be safely inspected.") from None


def preview_info(path: Path, *, page: int = 1, sheet: int = 0, offset: int = 0) -> dict:
    ext=path.suffix.lower()
    if ext==".pdf":
        count=_pdf_count(path)
        _page(page,count)
        return {"mode":"raster","page":page,"pages":count,"label":"Page"}
    if ext in IMAGES:
        raster(path,page=1)
        return {"mode":"raster","page":1,"pages":1,"label":"Image"}
    try:
        if ext==".zip":
            # List metadata only; never extract, follow paths or decompress members.
            with zipfile.ZipFile(path) as z:
                entries=z.infolist()
                if len(entries)>2000:
                    raise HTTPException(413,"Archive has too many entries for internal preview.")
                rows=[]
                for entry in entries[:200]:
                    name="".join(c if unicodedata.category(c) not in {"Cc","Cf"} else "_" for c in entry.filename)[:240]
                    rows.append(f"{name}  ({entry.file_size} bytes)")
                return {"mode":"text","text":"\n".join(rows),"truncated":len(entries)>200,
                        "message":"Archive listing only. No files extracted, opened or executed."}
        if ext==".mp4":
            with path.open("rb") as stream:
                header=stream.read(12)
            if len(header)!=12 or header[4:8]!=b"ftyp":
                raise HTTPException(422,"MP4 container header not recognised.")
            return {"mode":"video","mime":"video/mp4","bytes":path.stat().st_size,
                    "message":"Local playback, if supported by the browser codec. No autoplay."}
        if ext in {".docx",".pptx",".xlsx"}:
            _package(path)
        if ext==".docx":
            from docx import Document
            paragraphs=Document(path).paragraphs
            count=max(1,(len(paragraphs)+39)//40)
            _page(page,count)
            return {"mode":"text_groups","page":page,"pages":count,"label":"Text group",
                    "text":"\n".join(p.text[:4000] for p in paragraphs[(page-1)*40:page*40])[:100000],
                    "message":"Read-only structural extraction; no print layout."}
        if ext==".pptx":
            from pptx import Presentation
            slides=Presentation(path).slides
            count=len(slides)
            _page(page,count)
            return {"mode":"text_groups","page":page,"pages":count,"label":"Slide",
                    "text":"\n".join(s.text[:4000] for s in slides[page-1].shapes if s.has_text_frame)[:100000],
                    "message":"Read-only slide text; no print layout."}
        if ext==".xlsx":
            from openpyxl import load_workbook
            wb=load_workbook(path,read_only=True,data_only=False,keep_links=False)
            try:
                if not 0<=sheet<len(wb.sheetnames) or not 0<=offset<100000:
                    raise HTTPException(404,"Worksheet or row outside supported range.")
                ws=wb.worksheets[sheet]
                cells=[[None if v is None else str(v)[:1000] for v in row] for row in
                       ws.iter_rows(min_row=offset+1,max_row=offset+50,min_col=1,max_col=min(ws.max_column or 1,30),values_only=True)]
                return {"mode":"sheet","sheets":wb.sheetnames,"sheet":sheet,"offset":offset,
                        "rows":cells,"total_rows":ws.max_row or 0,"message":"Read-only cells; formulas shown as text, never executed."}
            finally:
                wb.close()
        if ext in TEXT:
            with path.open("rb") as f:
                text=f.read(100001)
            return {"mode":"text","text":text[:100000].decode("utf-8","replace"),"truncated":len(text)>100000}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422,"File structure could not be safely read.") from None
    return {"mode":"unsupported","message":"No internal preview for this format. Download the original or use a compatible application."}


def raster(path: Path, *, page: int) -> bytes:
    ext=path.suffix.lower()
    if ext==".pdf":
        count=_pdf_count(path)
        _page(page,count)
        if not shutil.which("pdftoppm"):
            raise HTTPException(501,"PDF preview requires the optional local Poppler tools.")
        output=path.parent/"page"
        try:
            subprocess.run(["pdftoppm","-png","-scale-to","1600","-f",str(page),"-l",str(page),"-singlefile",str(path),str(output)],capture_output=True,timeout=60,check=True)
            image=output.with_suffix(".png")
            if not image.is_file() or image.stat().st_size>12*1024*1024:
                raise HTTPException(422,"PDF raster unavailable.")
            return image.read_bytes()
        except (OSError,subprocess.SubprocessError):
            raise HTTPException(422,"PDF raster unavailable.") from None
    if ext not in IMAGES:
        raise HTTPException(415,"No raster preview for this format.")
    if page!=1:
        raise HTTPException(404,"Image has one preview page.")
    from PIL import Image
    try:
        with Image.open(path) as im:
            if im.width*im.height>25_000_000 or im.format not in {"PNG","JPEG","GIF","WEBP","BMP"}:
                raise HTTPException(422,"Image exceeds safe preview limits or is unsupported.")
            im.thumbnail((1600,1600))
            out=io.BytesIO()
            im.convert("RGBA").save(out,format="PNG")
            return out.getvalue()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422,"Image could not be safely decoded.") from None
