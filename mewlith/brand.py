"""Product display name in ONE place (Mewlith; the agent is AutoMoto).

Change the defaults here, or set ``MEWLITH_BRAND_NAME`` / ``MEWLITH_BRAND_SHORT`` in the environment
or .env, and every new UI string, page title, prompt and doc snippet follows (the old ``AUTOMOTO_BRAND_*``
names still work, see mewlith/legacy.py). The Python package, the ``mewlith`` command, env-var prefixes,
installers and bundle IDs are deliberately NOT renamed by this.

``PIPELINE_AGENT_NAME`` ("Mew") names the Developer Studio pipeline persona; ``AGENT_NAME`` stays the main agent.

``AGENT_NAME`` is the AI agent's display name - a one-line switch (the web UI reads it through the
``mewlith-brand-short`` meta tag; the VS Code extension has the same constant in apps/vscode/src/brand.ts).
"""

from __future__ import annotations

import html
import os

from mewlith import legacy

# The old AUTOMOTO_BRAND_* names work for direct brand consumers too, not only when
# mewlith.config was imported first (config.py does the same call at its import).
legacy.alias_env()

DEFAULT_NAME = "Mewlith"
AGENT_NAME = "AutoMoto"  # the AI agent (user decision: the agent keeps the AutoMoto name)
DEFAULT_SHORT = AGENT_NAME
# Developer Studio's pipeline persona (user decision: "call this agent Mew"). It is AutoMoto following the
# bundled ``mew-pipeline`` skill - CI, red checks, security, claims, releases and deploys on any project.
PIPELINE_AGENT_NAME = "Mew"
# The built-in offline AI engine's display name, in ONE place (placeholder until the owner picks one of the
# candidates in the PR: Mewforge, Purrlith, Mewspark, Pawlith, Felith). Status lines, Settings and the desktop
# update window read it from here (the web UI through /api/local and /api/health).
ENGINE_NAME = "Mewforge"
PIPELINE_SKILL = "mew-pipeline"

# Installer / Windows app branding (packaging/branding/generate.py reads these; re-run it after a change)
PUBLISHER = "Yasin Mohammed Miah"
CREDIT = "Yasin Mohammed Miah, Student of BCU, BSc Computing Top-Up (Hons)"
TAGLINE = "Build. Automate. Evolve."
HOMEPAGE = "https://mewlith.com"
REPO_URL = "https://github.com/ymmiah/AutoMotoAI"
STORE_ID = "9N9J7FLSSFG8"
STORE_URL = "https://apps.microsoft.com/detail/9N9J7FLSSFG8"
SUPPORT_URL = REPO_URL + "/issues"
LICENSE_ID = "AGPL-3.0-only"
COPYRIGHT = "Copyright (C) 2025-2026 Yasin Mohammed Miah"
COMMERCIAL_URL = REPO_URL + "/blob/main/COMMERCIAL-LICENSE.md"
COLORS = {"bg": "#0D1117", "bg2": "#0e1219", "panel": "#131922", "line": "#222c39", "text": "#F3F4F6",
          "dim": "#93a0ae", "accent": "#8B5CF6", "accent2": "#A78BFA", "on_accent": "#FFFFFF"}


def name() -> str:
    """Full display name, e.g. 'Mewlith'."""
    return (os.getenv("MEWLITH_BRAND_NAME") or "").strip()[:60] or DEFAULT_NAME


def short() -> str:
    """The agent's name, used in sentences, e.g. 'AutoMoto can make mistakes'."""
    v = (os.getenv("MEWLITH_BRAND_SHORT") or "").strip()[:40]
    if v:
        return v
    n = name()
    return DEFAULT_SHORT if n == DEFAULT_NAME else n


def source_url() -> str:
    """Where users of this server can get its source code (AGPL-3.0 section 13).

    A server running a MODIFIED copy must point users at that modified source: set ``MEWLITH_SOURCE_URL``.
    """
    v = (os.getenv("MEWLITH_SOURCE_URL") or "").strip()[:300]
    return v if v.startswith(("https://", "http://")) else REPO_URL


def fill(text: str, *, escape: bool = True) -> str:
    """Replace ``__BRAND__`` / ``__BRAND_SHORT__`` / ``__SOURCE_URL__`` placeholders (HTML-escaped by default)."""
    f = html.escape if escape else (lambda s: s)
    return (text.replace("__BRAND_SHORT__", f(short())).replace("__BRAND__", f(name()))
            .replace("__SOURCE_URL__", f(source_url())))


def agent() -> str:
    """The AI agent's display name (``AGENT_NAME`` unless MEWLITH_BRAND_SHORT overrides it)."""
    return short()
