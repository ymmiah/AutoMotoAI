"""Experimental user-requested, non-destructive Studio import bridge."""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
from pathlib import Path
from typing import BinaryIO

from fastapi import HTTPException, Request

STUDIO_EXTENSIONS = {
    "documents": frozenset({".docx", ".pdf", ".pptx", ".md", ".txt", ".doc", ".odt", ".rtf", ".ppt", ".odp"}),
    "spreadsheets": frozenset({".xlsx", ".csv"}),
    "visual": frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}),
}
STUDIO_LIMITS = {"documents": 20 * 1024 * 1024, "spreadsheets": 10 * 1024 * 1024, "visual": 24 * 1024 * 1024}


def copy_into_studio(request: Request, *, stream: BinaryIO, name: str, studio: str,
                     expected_sha256: str | None = None) -> dict:
    from mewlith.routes.files import UploadIn, _safe_name, files_upload
    from mewlith.routes._common import max_upload

    name = _safe_name(name)
    suffix = Path(name).suffix.lower()
    if studio not in STUDIO_EXTENSIONS or suffix not in STUDIO_EXTENSIONS[studio]:
        raise HTTPException(415, "This Studio does not support importing that file format.")
    limit = min(STUDIO_LIMITS[studio], max_upload())
    before = os.fstat(stream.fileno())
    if before.st_size > limit:
        raise HTTPException(413, "File exceeds this Studio's import size limit.")
    data = stream.read(limit + 1)
    after = os.fstat(stream.fileno())
    if len(data) > limit:
        raise HTTPException(413, "File exceeds this Studio's import size limit.")
    if not data:
        raise HTTPException(422, "An empty file cannot be imported.")
    if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns) or len(data) != before.st_size:
        raise HTTPException(409, "File changed during import. Try again.")
    if expected_sha256 is not None and hashlib.sha256(data).hexdigest() != expected_sha256:
        raise HTTPException(409, "Verified artifact bytes changed. Import refused.")
    copy_name = Path(name).stem[:70] + "-" + secrets.token_hex(12) + suffix
    result = files_upload(request, UploadIn(
        name=copy_name, data=base64.b64encode(data).decode("ascii"), dir="uploads",
    ))
    return {**result, "studio": studio, "copy": True, "original_unchanged": True}
