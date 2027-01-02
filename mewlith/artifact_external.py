"""User-requested copy policy for exact managed artifact revisions.

This classifies a filename for conservative handoff, not the file's safety.
All output remains attachment-only. No OS application is selected or launched.
"""
from __future__ import annotations

import re
import unicodedata

# Familiar passive/document/media formats keep their recognizable suffix.
# They can contain unsafe content; no auto-opening or safe-file claim.
_RETAIN = frozenset({
    "txt","md","markdown","csv","tsv","json","xml","yaml","yml",
    "pdf","docx","xlsx","pptx","odt","ods","odp","rtf",
    "png","jpg","jpeg","gif","webp","bmp","tif","tiff",
    "mp3","wav","ogg","mp4","mov","webm","mkv"
})
# XML can be active in external applications; neutralize by default.
_RETAIN = _RETAIN - {"xml","yaml","yml","rtf"}


def external_copy_info(name: str, revision: dict) -> dict:
    """Create a cross-platform, revision-aware attachment name.

    Unsupported/active formats receive a final .download suffix; the original
    bytes remain unchanged. No path, real application association or content
    trust is inferred from the display name.
    """
    number=revision["number"]
    digest=revision["sha256"]
    size=revision["byte_size"]
    raw=unicodedata.normalize("NFKC",name)
    stem,dot,suffix=raw.rpartition(".")
    if not dot or not stem:
        stem=raw
        suffix=""
    ext=suffix.lower() if re.fullmatch(r"[a-zA-Z0-9]{1,12}",suffix) else ""
    # Remove control, bidi, path, reserved punctuation and stray dots.
    clean="".join(c if c.isalnum() or c in " _-" else "_" for c in stem)
    clean=re.sub(r"[ _-]{2,}"," ",clean).strip(" _-")[:72].rstrip(" _-")
    if not clean:
        clean="Artifact"
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])",clean):
        clean="Artifact "+clean
    base=f"{clean}-r{number}-{digest[:12]}"
    neutral=ext not in _RETAIN
    filename=base+("."+ext if ext else "")+(".download" if neutral else "")
    return {"original_name":name,"filename":filename,"revision":number,
            "sha256":digest,"byte_size":size,"neutral_suffix":neutral,
            "native_chooser_available":False,
            "message":("This format is not approved for direct external handoff. Save a neutral .download copy; "
                       "only rename it yourself if you recognise and trust the original type."
                       if neutral else
                       "Save the verified revision as a separate copy. Open it yourself in a trusted application."),
            "opens_application":False}
