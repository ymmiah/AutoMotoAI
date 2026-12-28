#!/usr/bin/env python3
"""Model matrix: every model/mode Mewlith advertises, and what is actually verified.

Default run is offline-safe and fast: it reads the catalogues in code
(``mewlith.providers.REGISTRY``, ``mewlith.gguf_runtime.CATALOG``,
``mewlith.local_llm.CATALOG`` and ``mewlith/data/free_providers.json``), checks
their integrity (URLs, sizes, RAM, licence fields, free-claim consistency) and
labels every row ``unverified`` with the reason no real reply was checked. It
makes no network calls and downloads nothing.

``--live`` additionally asks for one short real reply from each row that can be
checked without spending money or downloading anything:

* cloud providers that already have a key configured and are marked free-tier
  (paid providers only with ``--live-paid``, which may bill that key);
* built-in GGUF models already downloaded, up to ``--max-local-gb``;
* Ollama catalogue models already installed on a running Ollama server.

Live checks run one at a time. A 429 (or a rejected key) stops further calls to
that provider: the remaining rows stay ``unverified``, never ``verified``.
A text ping to a vision model verifies the model answers, not that it sees.

Exit status: 0 when there are no integrity errors and no live failures,
1 otherwise. Warnings (stale checks, vague licence text, catalogue gaps) are
reported but do not fail the run, so they stay visible instead of blocking.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mewlith import gguf_runtime, local_llm, providers as prov  # noqa: E402

# Models Z.ai lists as Free on https://docs.z.ai/guides/overview/pricing
# (checked 2026-12-15). Anything else on Z.ai is token-metered, so a free-tier
# claim for this provider is only truthful while every advertised model is here.
ZAI_FREE_MODELS = frozenset({"glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"})

_ROLES = ("text", "strong", "vision", "review", "agent")
_LICENCE_WORDS = ("apache", "mit", "license", "licence", "terms", "gpl", "bsd", "cc-")
_REPO = re.compile(r"^[\w.-]+/[\w.-]+$")


def _row(kind: str, provider: str, model: str, **extra: Any) -> dict[str, Any]:
    row = {"kind": kind, "provider": provider, "model": model, "roles": [],
           "status": "unverified", "reason": "", "errors": [], "warnings": []}
    row.update(extra)
    return row


def _https(row: dict[str, Any], field: str, url: str, *, required: bool = True) -> None:
    if not url:
        if required:
            row["errors"].append(f"{field} is empty")
        return
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        row["errors"].append(f"{field} is not an https URL: {url}")


def _declared_models(spec: prov.ProviderSpec) -> dict[str, list[str]]:
    """Advertised models from the spec itself (env overrides and local state excluded)."""
    declared = {"text": spec.text_model, "strong": spec.strong_model, "vision": spec.vision_model,
                "review": spec.review_model, "agent": spec.agent_model}
    models: dict[str, list[str]] = {}
    for role in _ROLES:
        names = [declared[role], *spec.fallbacks.get(role, ())]
        for name in names:
            if name and role not in models.setdefault(name, []):
                models[name].append(role)
    return models


def _cloud_rows() -> list[dict[str, Any]]:
    rows = []
    for spec in prov.REGISTRY.values():
        if spec.local or spec.id in ("custom", "freellmapi"):
            continue
        for model, roles in _declared_models(spec).items():
            row = _row("cloud", spec.id, model, roles=roles, free_tier=spec.free_tier,
                       base_url=spec.base_url or "", signup_url=spec.signup_url,
                       reason="no live reply checked (default run is offline; use --live with a key configured)")
            _https(row, "signup_url", spec.signup_url)
            # OpenAI/Anthropic use their SDK's default endpoint, so base_url may be None there.
            _https(row, "base_url", spec.base_url or "", required=spec.kind == "openai_compat"
                   and spec.id not in ("openai",))
            if spec.free_tier and spec.id == "openrouter" and not (
                    model == "openrouter/free" or model.endswith(":free")):
                row["errors"].append("free-tier provider advertises a model that is not a :free model")
            if spec.free_tier and spec.id == "zai" and model not in ZAI_FREE_MODELS:
                row["errors"].append("free-tier provider advertises a token-metered Z.ai model; "
                                     "only the Flash models are listed Free by Z.ai")
            if spec.id == "cerebras" and spec.free_tier:
                row["warnings"].append("labelled free-tier in the UI, but it is a time-limited trial "
                                       "(see provider notes), not a permanent free tier")
            rows.append(row)
    return rows


def _mode_rows() -> list[dict[str, Any]]:
    """Providers where the user picks the model: advertised as a mode, not a model."""
    rows = []
    for pid, reason in (
        ("custom", "user-chosen endpoint and model; nothing fixed to verify"),
        ("freellmapi", "user-run FreeLLMApi gateway; address and model are settings, default http://localhost:3001/v1"),
        ("ollama", "model is whichever Ollama catalogue row is installed (see ollama rows)"),
        ("local", "model is whichever built-in GGUF row is downloaded (see gguf rows)"),
    ):
        spec = prov.REGISTRY[pid]
        row = _row("mode", pid, spec.text_model, roles=["text"], free_tier=spec.free_tier,
                   signup_url=spec.signup_url, reason=reason)
        _https(row, "signup_url", spec.signup_url, required=pid != "freellmapi")
        rows.append(row)
    return rows


def _gguf_rows(installed: set[str] | None) -> list[dict[str, Any]]:
    rows = []
    seen: set[str] = set()
    for m in gguf_runtime.CATALOG:
        row = _row("gguf", "local", m.id, roles=["text"], label=m.label, downloadable=m.downloadable,
                   download_gb=m.download_gb, min_ram_gb=m.min_ram_gb, comfort_ram_gb=m.comfort_ram_gb,
                   license=m.license, checked=m.checked,
                   url=f"https://huggingface.co/{m.repo}" if m.repo else "",
                   reason=("listed for size honesty only; not downloadable" if not m.downloadable else
                           "already downloaded; no live reply checked (use --live)" if installed and m.id in installed
                           else "not downloaded on this computer; downloads are never started by this script"))
        if m.id in seen:
            row["errors"].append("duplicate catalogue id")
        seen.add(m.id)
        if not _REPO.match(m.repo or ""):
            row["errors"].append(f"repo is not owner/name: {m.repo!r}")
        _https(row, "url", row["url"])
        if m.downloadable and not m.filename.endswith(".gguf"):
            row["errors"].append(f"downloadable model has no .gguf filename: {m.filename!r}")
        if not (m.download_gb > 0 and 0 < m.min_ram_gb <= m.comfort_ram_gb):
            row["errors"].append("download/RAM figures are not positive and ordered "
                                 f"({m.download_gb} GB, {m.min_ram_gb}-{m.comfort_ram_gb} GB RAM)")
        if m.downloadable and m.min_ram_gb < m.download_gb:
            row["warnings"].append("minimum RAM is below the download size; the file alone may not fit in memory")
        if not any(word in m.license.lower() for word in _LICENCE_WORDS):
            row["warnings"].append(f"licence field does not name a licence: {m.license!r}")
        if m.draft and gguf_runtime.by_id(m.draft) is None:
            row["errors"].append(f"draft model {m.draft!r} is not in the catalogue")
        if not m.checked:
            row["warnings"].append("size/licence not dated as checked against the source repo")
        rows.append(row)
    return rows


def _ollama_rows() -> list[dict[str, Any]]:
    rows = []
    seen: set[str] = set()
    for m in local_llm.CATALOG:
        row = _row("ollama", "ollama", m.name, roles=["text"], label=m.label,
                   download_gb=m.download_gb, min_ram_gb=m.min_ram_gb, tools=m.tools,
                   url=f"https://ollama.com/library/{m.name.split(':')[0]}",
                   reason="not checked against a running Ollama server (use --live; nothing is downloaded)")
        if m.name in seen:
            row["errors"].append("duplicate catalogue name")
        seen.add(m.name)
        if not (m.download_gb > 0 and m.min_ram_gb > 0):
            row["errors"].append("download/RAM figures are not positive")
        if m.min_ram_gb < m.download_gb:
            row["warnings"].append("minimum RAM is below the download size; the file alone may not fit in memory")
        rows.append(row)
    if rows:
        rows[0]["warnings"].append("the Ollama catalogue has no licence field at all; licences are not "
                                   "shown for these rows (the GGUF catalogue does carry them)")
    return rows


def _free_catalog_rows(cloud: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cross-check mewlith/data/free_providers.json against the provider registry."""
    from mewlith import free_router

    rows = []
    catalog = free_router.catalog()
    entries = {p["id"]: p for p in catalog.get("providers", [])}
    for pid, entry in entries.items():
        if entry.get("wired", True):
            if pid not in prov.REGISTRY:
                row = _row("free-catalog", pid, "", reason="listed as wired but absent from the provider registry")
                row["errors"].append("free catalogue says wired, registry has no such provider")
                rows.append(row)
            continue
        row = _row("free-catalog", pid, "", tier=entry.get("tier", ""),
                   reason=entry.get("wired_note") or "in the free catalogue but not wired into the router")
        rows.append(row)
    for spec in prov.REGISTRY.values():
        if spec.free_tier and not spec.local and spec.id not in ("custom", "freellmapi") and spec.id not in entries:
            row = _row("free-catalog", spec.id, "",
                       reason="free-tier provider missing from mewlith/data/free_providers.json, so it "
                              "cannot be added under Free AI (keychain) and its limits are not catalogued")
            row["warnings"].append(row["reason"])
            rows.append(row)
    return rows


def collect(*, installed_gguf: set[str] | None = None) -> list[dict[str, Any]]:
    """Every advertised row. ``installed_gguf=None`` skips touching the data folder."""
    cloud = _cloud_rows()
    return cloud + _mode_rows() + _gguf_rows(installed_gguf) + _ollama_rows() + _free_catalog_rows(cloud)


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, Any] = {"advertised": len(rows), "verified": 0, "failed": 0, "unverified": 0,
                              "errors": 0, "warnings": 0, "by_kind": {}}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
        counts["errors"] += len(row["errors"])
        counts["warnings"] += len(row["warnings"])
        kind = counts["by_kind"].setdefault(row["kind"], {"advertised": 0, "verified": 0,
                                                          "failed": 0, "unverified": 0})
        kind["advertised"] += 1
        kind[row["status"]] += 1
    return counts


# ---------------------------------------------------------------------------
# Live checks (opt-in; small/cached only; never downloads, never hammers)
# ---------------------------------------------------------------------------
def live_check(rows: list[dict[str, Any]], *, include_paid: bool = False, max_local_gb: float = 3.0,
               complete_fn: Callable[..., str] | None = None,
               gguf_test_fn: Callable[[str], dict[str, Any]] | None = None,
               key_fn: Callable[[prov.ProviderSpec], str | None] | None = None,
               installed_gguf: set[str] | None = None,
               ollama_installed: list[str] | None = None) -> list[dict[str, Any]]:
    complete_fn = complete_fn or prov.complete
    key_fn = key_fn or (lambda spec: spec.key())
    ping = [{"role": "user", "content": "Reply with: ok"}]
    stopped: set[str] = set()  # providers that said 429 / rejected the key: do not call again

    for row in rows:
        if row["kind"] == "cloud":
            spec = prov.REGISTRY[row["provider"]]
            if row["provider"] in stopped:
                row["reason"] = "not called: this provider already returned 429 or rejected the key in this run"
                continue
            if not spec.free_tier and not include_paid:
                row["reason"] = "paid provider; not called without --live-paid (a live check may bill the key)"
                continue
            try:
                key = key_fn(spec)
            except Exception as exc:  # noqa: BLE001 - a broken keychain/deps must not abort the matrix
                row["reason"] = f"key lookup failed ({exc.__class__.__name__}); live reply unverified"
                stopped.add(row["provider"])
                continue
            if not key:
                row["reason"] = f"no key configured ({' or '.join(spec.env_keys)}); live reply unverified"
                continue
            try:
                text = complete_fn(spec, ping, row["model"], key, temperature=0, max_tokens=64, timeout=60)
            except prov.ProviderError as exc:
                if exc.status == 429:
                    stopped.add(row["provider"])
                    row["reason"] = "rate-limited (HTTP 429); stopped calling this provider, reply unverified"
                elif exc.status in (401, 403):
                    stopped.add(row["provider"])
                    row["status"], row["reason"] = "failed", f"key rejected (HTTP {exc.status})"
                else:
                    row["status"], row["reason"] = "failed", str(exc)[:200]
            except Exception as exc:  # noqa: BLE001 - one bad row must not abort the matrix
                row["status"], row["reason"] = "failed", f"{exc.__class__.__name__}: {exc}"[:200]
            else:
                if text and text.strip():
                    row["status"], row["reason"] = "verified", "real reply to a text ping in this run"
                else:
                    row["status"], row["reason"] = "failed", "empty reply"
        elif row["kind"] == "gguf" and row.get("downloadable"):
            if not installed_gguf or row["model"] not in installed_gguf:
                continue  # reason already says not downloaded; never download here
            if row["download_gb"] > max_local_gb:
                row["reason"] = (f"downloaded but {row['download_gb']:g} GB is above --max-local-gb "
                                 f"{max_local_gb:g}; not loaded by this script")
                continue
            test = gguf_test_fn or (lambda mid: gguf_runtime.test_model(mid, diagnostic=True))
            try:
                result = test(row["model"])
            except Exception as exc:  # noqa: BLE001 - engine missing etc. is a finding, not a crash
                row["status"], row["reason"] = "failed", f"{exc.__class__.__name__}: {exc}"[:200]
            else:
                if result.get("ok"):
                    row["status"], row["reason"] = "verified", "real local reply via the built-in engine (Doctor path)"
                else:
                    row["status"], row["reason"] = "failed", "engine loaded the model but returned no reply"
        elif row["kind"] == "ollama":
            names = ollama_installed or []
            if row["model"] not in names and f"{row['model']}:latest" not in names:
                row["reason"] = "not installed on a running Ollama server; nothing was downloaded"
                continue
            if row["download_gb"] > max_local_gb:
                row["reason"] = (f"installed but {row['download_gb']:g} GB is above --max-local-gb "
                                 f"{max_local_gb:g}; not loaded by this script")
                continue
            spec = prov.REGISTRY["ollama"]
            try:
                text = complete_fn(spec, ping, row["model"], "local", temperature=0, max_tokens=64, timeout=180)
            except Exception as exc:  # noqa: BLE001
                row["status"], row["reason"] = "failed", f"{exc.__class__.__name__}: {exc}"[:200]
            else:
                row["status"] = "verified" if text and text.strip() else "failed"
                row["reason"] = "real reply via the running Ollama server" if row["status"] == "verified" \
                    else "empty reply"
    return rows


def _print(rows: list[dict[str, Any]], counts: dict[str, Any]) -> None:
    for row in rows:
        mark = {"verified": "OK  ", "failed": "FAIL", "unverified": "----"}[row["status"]]
        print(f"{mark} {row['kind']:<12} {row['provider']:<12} {row['model'] or '-':<46} {row['reason']}")
        for problem in row["errors"]:
            print(f"     ERROR: {problem}")
        for warning in row["warnings"]:
            print(f"     warn:  {warning}")
    print(f"\nAdvertised {counts['advertised']}  verified {counts['verified']}  "
          f"failed {counts['failed']}  unverified {counts['unverified']}  "
          f"(integrity errors {counts['errors']}, warnings {counts['warnings']})")
    for kind, sub in counts["by_kind"].items():
        print(f"  {kind:<12} advertised {sub['advertised']}  verified {sub['verified']}  "
              f"failed {sub['failed']}  unverified {sub['unverified']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true",
                        help="ask for one real reply where that needs no download and no payment")
    parser.add_argument("--live-paid", action="store_true",
                        help="with --live, also call paid providers that have a key (may bill that key)")
    parser.add_argument("--max-local-gb", type=float, default=3.0,
                        help="largest already-downloaded local model --live may load (default 3 GB)")
    parser.add_argument("--json", action="store_true", help="print the matrix as JSON")
    args = parser.parse_args(argv)

    installed = set(gguf_runtime.installed_ids()) if args.live else None
    rows = collect(installed_gguf=installed)
    if args.live:
        rows = live_check(rows, include_paid=args.live_paid, max_local_gb=args.max_local_gb,
                          installed_gguf=installed, ollama_installed=local_llm.installed_models())
    counts = summarise(rows)
    if args.json:
        print(json.dumps({"counts": counts, "rows": rows}, indent=2))
    else:
        _print(rows, counts)
    return 1 if counts["errors"] or counts["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
