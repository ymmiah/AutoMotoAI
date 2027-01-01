"""Regression tests for lazy studio router mounting and cold-start performance (F-02)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from mewlith import server, studio_queue
from mewlith.routes import studios

SNAPSHOT_PATH = Path(__file__).parent / "external_routes_snapshot.json"


def _flatten(routes):
    out = []
    for route in routes:
        if type(route).__name__ == "_IncludedRouter":
            out.extend(_flatten(route.original_router.routes))
        else:
            out.append(route)
    return out


def test_every_snapshot_external_route_still_exists():
    """Every external route from the eager-mount snapshot must exist under its lazy group."""
    expected = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    app = server.create_app()
    actual = []
    for group in studios.load_all_external(app):
        for route in _flatten(group.ensure_loaded().routes):
            actual.append({
                "methods": sorted(route.methods or []),
                "path": route.path,
                "name": route.name,
            })
    expected_set = {(tuple(r["methods"]), r["path"], r["name"]) for r in expected}
    actual_set = {(tuple(r["methods"]), r["path"], r["name"]) for r in actual}
    assert actual_set == expected_set, (
        f"Missing: {expected_set - actual_set}; Extra: {actual_set - expected_set}"
    )
    assert len(actual) == len(expected) == 411


def test_studio_families_have_disjoint_prefixes():
    """Every lazy studio family prefix must be disjoint so routing order cannot drift."""
    seen: dict[str, str] = {}
    for family, prefixes, _ in studios.STUDIO_FAMILIES:
        for prefix in prefixes:
            assert prefix not in seen, f"Duplicate prefix {prefix} in {family} and {seen[prefix]}"
            for other_prefix, other_family in seen.items():
                assert not prefix.startswith(other_prefix + "/"), (
                    f"{family} prefix {prefix} overlaps {other_family} prefix {other_prefix}"
                )
                assert not other_prefix.startswith(prefix + "/"), (
                    f"{other_family} prefix {other_prefix} overlaps {family} prefix {prefix}"
                )
            seen[prefix] = family


def test_studio_queue_not_in_external_and_initialised_by_lifespan(monkeypatch):
    """studio_queue must not rely on import side effects; lifespan calls studio_queue.init()."""
    assert "studio_queue" not in studios._EXTERNAL
    called = []
    orig_init = studio_queue.init

    def _spy():
        called.append(True)
        orig_init()

    monkeypatch.setattr(studio_queue, "init", _spy)
    app = server.create_app()
    assert not called
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert called == [True]
        r = client.get("/api/health")
        assert r.status_code == 200


def test_cold_start_does_not_import_heavy_studios_and_meets_budget():
    """Fresh process boot + /api/health must not import studio modules and must stay fast."""
    code = (
        "import json, sys, time; "
        "t0 = time.perf_counter(); "
        "import mewlith.server as s; "
        "t1 = time.perf_counter(); "
        "from fastapi.testclient import TestClient; "
        "c = TestClient(s.app, base_url='http://127.0.0.1'); "
        "r = c.get('/api/health'); "
        "t2 = time.perf_counter(); "
        "unloaded_check = ["
        "  m for m in ("
        "    'mewlith.spreadsheet_workspace', 'mewlith.director_storyboard',"
        "    'mewlith.developer_studio', 'mewlith.visual_studio',"
        "    'mewlith.document_rich', 'mewlith.research_studio',"
        "    'mewlith.invoice_processing', 'mewlith.studio_agent_bridge',"
        "  ) if m in sys.modules"
        "]; "
        "# Now hit one visual endpoint and confirm ONLY visual loads, not developer/spreadsheets\n"
        "rv = c.get('/api/visual/studio/presets', headers={'X-Mewlith-Token': s.SESSION_TOKEN}); "
        "after_visual = {"
        "  'visual_loaded': 'mewlith.visual_studio' in sys.modules,"
        "  'developer_loaded': 'mewlith.developer_studio' in sys.modules,"
        "  'spreadsheet_loaded': 'mewlith.spreadsheet_workspace' in sys.modules,"
        "  'visual_status': rv.status_code,"
        "}; "
        "print(json.dumps({"
        "  'import_ms': round((t1 - t0) * 1000, 1),"
        "  'total_ms': round((t2 - t0) * 1000, 1),"
        "  'health_status': r.status_code,"
        "  'unexpectedly_loaded': unloaded_check,"
        "  'after_visual': after_visual,"
        "}))"
    )
    out = subprocess.check_output([sys.executable, "-c", code], text=True).strip()
    data = json.loads(out)
    assert data["health_status"] == 200
    assert data["unexpectedly_loaded"] == [], f"Eagerly imported: {data['unexpectedly_loaded']}"
    assert data["after_visual"]["visual_status"] == 200
    assert data["after_visual"]["visual_loaded"] is True
    assert data["after_visual"]["developer_loaded"] is False
    assert data["after_visual"]["spreadsheet_loaded"] is False
    # Generous CI-safe cold-start budget (covers slow shared Windows/macOS runners);
    # on Linux box this runs in ~500-600ms (down from ~1250ms eager).
    assert data["total_ms"] < 6000, f"Cold start exceeded budget: {data['total_ms']}ms"


def test_lazy_route_method_not_allowed_and_404():
    """Lazy studio groups must preserve 405 Method Not Allowed and 404 Not Found semantics."""
    app = server.create_app()
    client = TestClient(app, base_url="http://127.0.0.1")
    headers = {"X-Mewlith-Token": server.SESSION_TOKEN}
    # GET on POST-only route -> 405
    r405 = client.get("/api/visual/studio/generate", headers=headers)
    assert r405.status_code == 405
    # Non-existent path under a studio prefix -> 404
    r404 = client.get("/api/visual/does-not-exist-xyz", headers=headers)
    assert r404.status_code == 404
