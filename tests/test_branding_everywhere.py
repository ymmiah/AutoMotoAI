"""The product is Mewlith everywhere a user sees its name. "AutoMoto" is only the AI agent inside it.

Why this exists: after the rename, a Windows PC that still had an engine from before it (installed, or still
running from the old log-on task) opened the old "AutoMoto AI" window with the old letter-A logo. The launcher now
refuses to open such an engine silently (apps/desktop/src-tauri/src/engine_guard.rs), and these tests make sure
no current page, script, manifest or doc brings the old product name back.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from mewlith import __version__, brand, server

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "mewlith" / "web"

# The old product name. "AutoMoto" alone (the agent) and "AutoMoto, the AI agent by Mewlith" are fine.
OLD_NAME = re.compile(r"AutoMoto(?:\s|&nbsp;)+(?:<b>)?AI\b(?!\s*agent by)", re.I)
# A line may mention the old name when it is explaining the rename or the migration from it.
ALLOWED_CONTEXT = re.compile(
    r"formerly|used to be|before the rename|pre-rename|before AutoMoto AI|AutoMoto AI became|from AutoMoto AI|old name|"
    r"old \**AutoMoto AI|AutoMoto AI engine|AutoMoto AI look|AutoMoto AI\W*\s(?:window|engine|look)|AutoMoto-era|AutoMoto AI \(Beta\)|"
    r"AutoMoto AI Git|LEGACY|legacy|Upgrading from|log-on task|AutoMoto-AI|on port 8765|AutoMoto AI \$|\"AutoMoto AI\"",
    re.I,
)


def _user_facing_files() -> list[Path]:
    files: list[Path] = []
    for sub in ("index.html", "login.html", "setup.html", "password.html"):
        files.append(WEB / sub)
    files += [p for p in (WEB / "static").iterdir() if p.is_file() and p.suffix in {".js", ".css", ".json", ".svg", ".html"}]
    files += [p for p in (WEB / "static" / "brand").iterdir() if p.is_file()]
    files += list((ROOT / "apps" / "desktop" / "dist").glob("*"))
    files += [ROOT / "apps" / "desktop" / "src-tauri" / "tauri.conf.json"]
    files += list((ROOT / "apps" / "desktop" / "src-tauri" / "src").glob("*.rs"))
    files += [ROOT / "apps" / "vscode" / "package.json", ROOT / "apps" / "vscode" / "README.md"]
    files += list((ROOT / "apps" / "vscode" / "src").glob("*.ts")) + list((ROOT / "apps" / "vscode" / "media").glob("*.js"))
    files += list((ROOT / "apps" / "mobile" / "lib").rglob("*.dart"))
    files += [ROOT / "pyproject.toml", ROOT / "mkdocs.yml", ROOT / "Dockerfile", ROOT / "compose.yaml", ROOT / "README.md"]
    files += [ROOT / "docs" / n for n in ("index.md", "START.md", "GUI-GUIDE.md", "INSTALL.md")]
    files += list((ROOT / "docs" / "assets" / "brand").glob("*.svg"))
    return [p for p in files if p.is_file()]


def test_the_old_product_name_is_not_in_any_user_facing_file():
    bad = []
    for p in _user_facing_files():
        for n, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if OLD_NAME.search(line) and not ALLOWED_CONTEXT.search(line):
                bad.append(f"{p.relative_to(ROOT)}:{n}: {line.strip()[:120]}")
    assert not bad, "AutoMoto AI used as the product name (it is Mewlith; AutoMoto is the agent):\n" + "\n".join(bad)


def test_the_guard_notices_the_old_name_and_lets_the_agent_name_through():
    assert OLD_NAME.search('<span>AutoMoto <b>AI</b></span>')
    assert OLD_NAME.search("Welcome to AutoMoto AI")
    assert OLD_NAME.search("AutoMoto&nbsp;AI")
    assert not OLD_NAME.search("AutoMoto, the AI agent by Mewlith")
    assert not OLD_NAME.search("Tell AutoMoto what to finish")
    assert not OLD_NAME.search("<title>AutoMoto AI agent by Mewlith</title>")


def test_served_pages_say_mewlith(monkeypatch):
    monkeypatch.delenv("MEWLITH_BRAND_NAME", raising=False)
    monkeypatch.delenv("MEWLITH_BRAND_SHORT", raising=False)
    for name in ("index.html", "login.html", "setup.html", "password.html"):
        html = brand.fill((WEB / name).read_text(encoding="utf-8").replace("__MEWLITH_VERSION__", __version__))
        title = re.search(r"<title>([^<]*)</title>", html).group(1)
        assert "Mewlith" in title, name
        assert not OLD_NAME.search(html), name
        assert "__BRAND" not in html, name
    page = brand.fill((WEB / "index.html").read_text(encoding="utf-8"))
    assert '<meta name="mewlith-brand" content="Mewlith"' in page
    assert '<meta name="mewlith-brand-short" content="AutoMoto"' in page  # the agent keeps its name
    assert '<span class="brand-name">Mewlith</span>' in page  # sidebar header
    assert 'class="logo"' in page and "<svg" in page.split('class="logo"', 1)[1][:200]  # the cat mark, not a letter A
    assert 'alt="AutoMoto AI' not in page and "aria-label=\"AutoMoto AI" not in page


def test_health_reports_the_product_name_and_version():
    c = TestClient(server.app)
    j = c.get("/api/health").json()
    assert j["brand"] == "Mewlith" and j["app"] == "Mewlith" and j["version"] == __version__


def test_static_files_are_revalidated_so_an_upgrade_never_shows_an_old_copy():
    c = TestClient(server.app)
    r = c.get("/static/app.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert c.get("/api/health").headers["cache-control"] == "no-store"


def test_launcher_screen_and_window_say_mewlith():
    dist = ROOT / "apps" / "desktop" / "dist" / "index.html"
    html = dist.read_text(encoding="utf-8")
    assert "<h1>Mewlith" in html and not OLD_NAME.search(html)
    conf = json.loads((ROOT / "apps" / "desktop" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert conf["productName"] == "Mewlith" and conf["mainBinaryName"] == "Mewlith"
    assert "mewlith" in conf["identifier"]
    main_rs = (ROOT / "apps" / "desktop" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
    assert 'const TITLE: &str = "Mewlith";' in main_rs


def test_the_app_refuses_to_open_an_engine_from_before_the_rename_without_saying_so():
    main_rs = (ROOT / "apps" / "desktop" / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
    assert "probe_running" in main_rs and "running_is_legacy" in main_rs and "OLD_ENGINE_RUNNING" in main_rs
    assert "installed_is_legacy" in main_rs and "OLD_ENGINE_INSTALLED" in main_rs
    js = (ROOT / "apps" / "desktop" / "dist" / "app.js").read_text(encoding="utf-8")
    assert "replaceBtn" in js and "OLD_ENGINE_RUNNING|" in js and "OLD_ENGINE_INSTALLED|" in js
    ps1 = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
    assert "Stop-ScheduledTask -TaskName \"AutoMoto AI\"" in ps1  # unregistering alone leaves the old engine running


def test_there_is_no_service_worker_or_web_manifest_that_could_hold_an_old_name():
    # The web UI registers no service worker and ships no PWA manifest, so nothing can cache an old shell.
    for p in (WEB / "static").glob("*.js"):
        text = p.read_text(encoding="utf-8")
        assert "serviceWorker.register" not in text, p.name
    assert not list(WEB.rglob("manifest.webmanifest")) and not list(WEB.rglob("sw.js"))
