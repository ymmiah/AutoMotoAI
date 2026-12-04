"""Module imports under /static are versioned, so an old cached module can't be reused after an upgrade."""
from __future__ import annotations

from fastapi.testclient import TestClient

from mewlith import __version__
from mewlith.static_assets import version_imports


def test_version_imports_rewrites_plain_relative_js_specifiers_only():
    src = (
        'import { icon } from "./icons.js";\n'
        "import x from './copy.js';\n"
        'import "./side-effect.js";\n'
        'const m = await import("./lazy.js");\n'
        'import("./kept.js?v=1");\n'
        'import("/static/vendor/monaco/monaco.js");\n'
        'import { a } from "https://example.com/x.js";\n'
        'const s = "icons.js";\n'
    )
    out = version_imports(src, "9.9")
    assert 'from "./icons.js?v=9.9"' in out and "from './copy.js?v=9.9'" in out
    assert 'import "./side-effect.js?v=9.9"' in out and 'import("./lazy.js?v=9.9")' in out
    assert 'import("./kept.js?v=1")' in out                      # already has a query
    assert 'import("/static/vendor/monaco/monaco.js")' in out    # absolute, left alone
    assert '"https://example.com/x.js"' in out and 'const s = "icons.js";' in out


def test_server_serves_versioned_imports_with_revalidation():
    from mewlith.server import app

    c = TestClient(app)
    r = c.get("/static/app.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")
    assert f'from "./icons.js?v={__version__}"' in r.text
    assert "no-cache" in r.headers["cache-control"]
    etag = r.headers["etag"]
    assert c.get("/static/app.js", headers={"If-None-Match": etag}).status_code == 304
    assert c.get("/static/icons.js").status_code == 200
    assert c.get("/static/nope.js").status_code == 404


def test_no_static_module_import_is_left_unversioned():
    from mewlith.server import WEB_DIR

    import re
    left = []
    for f in (WEB_DIR / "static").glob("*.js"):
        out = version_imports(f.read_text(encoding="utf-8"), "x")
        for m in re.finditer(r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["'](\./[^"']+)["']""", out):
            if "?v=" not in m.group(1):
                left.append((f.name, m.group(1)))
    assert not left, left


def test_css_and_icon_assets_revalidate_and_the_page_versions_every_stylesheet():
    """5.6.2-beta.1 WebView2 kept old CSS/SVGs: every stylesheet link is versioned and they all revalidate."""
    import re

    from mewlith.server import app

    c = TestClient(app)
    for path in ("/static/app.css", "/static/refresh.css", "/static/brand/mewlith-favicon.svg"):
        r = c.get(path)
        assert r.status_code == 200, path
        assert "no-cache" in r.headers.get("cache-control", ""), path
    from pathlib import Path

    import mewlith

    page = (Path(mewlith.__file__).parent / "web" / "index.html").read_text(encoding="utf-8")
    links = re.findall(r'<link rel="stylesheet"[^>]*href="(/static/[^"]+)"', page)
    own = [h for h in links if "/vendor/" not in h]
    assert own[-1].startswith("/static/refresh.css"), "refresh.css must load after our other sheets so it restyles them"
    assert own and all("?v=__MEWLITH_VERSION__" in h for h in own), own
