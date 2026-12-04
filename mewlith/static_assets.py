"""Static web files for the UI, with versioned module imports.

Why this exists: ``index.html`` loads ``app.js?v=<version>``, but the browser module graph under it
(``import ... from "./icons.js"``) used plain URLs. A browser or the desktop app's WebView2 that had cached
``/static/icons.js`` from an older release (no ``Cache-Control`` header, so it was kept on a heuristic) kept
serving that old file after an upgrade. The new UI then asked it for icons it did not have yet, and every
missing icon drew as the "info" circle. Rewriting each relative module specifier to ``?v=<version>`` when the file
is served gives every release its own URL for every module, so a stale copy can never be reused.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

# from "./x.js"  |  import "./x.js"  |  import("./x.js")  -- only plain relative .js specifiers with no query yet.
_SPECIFIER = re.compile(
    r"""(?P<head>\bfrom\s*|\bimport\s*\(\s*|\bimport\s*)(?P<q>["'])(?P<spec>\./[A-Za-z0-9_\-./]+\.js)(?P=q)"""
)


def version_imports(source: str, version: str) -> str:
    """Add ``?v=<version>`` to every relative ``.js`` import in ``source`` that has no query already."""
    def add(m: re.Match[str]) -> str:
        return f"{m.group('head')}{m.group('q')}{m.group('spec')}?v={version}{m.group('q')}"
    return _SPECIFIER.sub(add, source)


_REVALIDATE = (".css", ".svg", ".png", ".webp", ".ico", ".json", ".woff2")


class VersionedStaticFiles(StaticFiles):
    """``StaticFiles`` that versions the module imports of our own ``.js`` files (not ``vendor/``)."""

    def __init__(self, *, version: str, **kwargs):
        super().__init__(**kwargs)
        self._version = version
        self._cache: dict[tuple[str, int, int], tuple[bytes, str]] = {}

    async def get_response(self, path: str, scope: Scope) -> Response:
        if not path.endswith(".js") or path.startswith("vendor/") or scope["method"] not in ("GET", "HEAD"):
            response = await super().get_response(path, scope)
            if path.endswith(_REVALIDATE) and not path.startswith("vendor/"):
                # CSS, icons and images: always ask the server (a cheap 304 when unchanged), so a WebView2 cache
                # from an older release can never keep showing the old look (5.6.2-beta.1 kept old CSS/SVGs).
                response.headers["Cache-Control"] = "no-cache"
            return response
        full_path, stat = self.lookup_path(path)
        if stat is None or not Path(full_path).is_file():
            return await super().get_response(path, scope)
        key = (full_path, stat.st_mtime_ns, stat.st_size)
        hit = self._cache.get(key)
        if hit is None:
            text = Path(full_path).read_text(encoding="utf-8")
            body = version_imports(text, self._version).encode("utf-8")
            etag = '"' + hashlib.sha256(body + self._version.encode()).hexdigest() + '"'
            self._cache = {k: v for k, v in self._cache.items() if k[0] != full_path}
            hit = self._cache[key] = (body, etag)
        body, etag = hit
        headers = {"ETag": etag, "Cache-Control": "no-cache"}
        sent = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        if etag in [t.strip() for t in sent.get("if-none-match", "").split(",")]:
            return Response(status_code=304, headers=headers)
        return Response(body, media_type="text/javascript", headers=headers)
