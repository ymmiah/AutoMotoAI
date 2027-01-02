"""MEW-02: typed settings, GET /api/state, Doctor settings repairs and the route split.

The route snapshot below is the pre-split internal route table (102 routes
that used to be defined in mewlith/server.py); the split into
mewlith.routes must reproduce it exactly, plus the new /api/state.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from mewlith import __version__, hosted, offline_doctor, server, settings
from mewlith.routes import _common

H = {"X-Mewlith-Token": server.SESSION_TOKEN}

EXPECTED_INTERNAL = {
(('DELETE',), '/api/conversations/{cid}', 'conv_delete'),
(('DELETE',), '/api/memory/{fact_id}', 'memory_forget'),
(('DELETE',), '/api/routines/{name}', 'routines_remove'),
(('DELETE',), '/api/skills/{name}', 'skills_delete'),
(('GET',), '/', 'index'),
(('GET',), '/api/agent/info', 'agent_info'),
(('GET',), '/api/agents', 'agents_list'),
(('GET',), '/api/apps', 'apps_list'),
(('GET',), '/api/connectors', 'connectors_list'),
(('GET',), '/api/conversations', 'conv_list'),
(('GET',), '/api/conversations/{cid}', 'conv_get'),
(('GET',), '/api/disclaimer', 'disclaimer_get'),
(('GET',), '/api/doctor/scan', 'doctor_scan_get'),
(('GET',), '/api/files', 'files_list'),
(('GET',), '/api/files/actions', 'files_actions'),
(('GET',), '/api/files/download', 'files_download'),
(('GET',), '/api/files/inspect', 'files_inspect'),
(('GET',), '/api/files/preview', 'files_preview'),
(('GET',), '/api/health', 'health'),
(('GET',), '/api/help', 'help_guide'),
(('GET',), '/api/local', 'local_ai_status'),
(('GET',), '/api/local/gguf/jobs', 'local_gguf_jobs'),
(('GET',), '/api/memory', 'memory_get'),
(('GET',), '/api/routines', 'routines_list'),
(('GET',), '/api/services', 'services_list'),
(('GET',), '/api/freellmapi', 'freellmapi_get'),
(('GET',), '/api/settings', 'settings_get'),
(('GET',), '/api/skills', 'skills_list'),
(('GET',), '/api/skills/{name}', 'skills_get'),
(('GET',), '/api/status', 'get_status'),
(('GET',), '/api/studio-queue', 'studio_queue_list'),
(('GET',), '/api/tasks', 'tasks_list'),
(('GET',), '/api/tasks/{task_id}', 'task_get'),
(('GET',), '/api/tasks/{task_id}/skill-draft', 'task_skill_draft'),
(('GET',), '/api/tasks/{task_id}/stream', 'task_stream'),
(('GET',), '/login', 'login_page'),
(('GET',), '/setup', 'setup_page'),
(('GET',), '/v1/models', 'v1_models'),
(('PATCH',), '/api/conversations/{cid}', 'conv_patch'),
(('PATCH',), '/api/routines/{name}', 'routines_patch'),
(('POST',), '/api/actions/execute', 'actions_execute'),
(('POST',), '/api/agent', 'agent_start'),
(('POST',), '/api/agents/suggest', 'agents_suggest'),
(('POST',), '/api/agents/suggestion', 'agents_suggestion'),
(('POST',), '/api/ai/catalog', 'ai_catalog'),
(('POST',), '/api/ai/models', 'ai_models'),
(('POST',), '/api/chat', 'chat'),
(('POST',), '/api/connectors-reload', 'connectors_reload'),
(('POST',), '/api/connectors/{cid}/{action}', 'connectors_toggle'),
(('POST',), '/api/conversations', 'conv_create'),
(('POST',), '/api/conversations/chat', 'conv_chat'),
(('POST',), '/api/conversations/chat/stream', 'conv_chat_stream'),
(('POST',), '/api/disclaimer/accept', 'disclaimer_accept'),
(('POST',), '/api/doctor', 'doctor_run'),
(('POST',), '/api/doctor/fix', 'doctor_fix'),
(('POST',), '/api/doctor/scan', 'doctor_scan_post'),
(('POST',), '/api/files/action', 'files_action'),
(('POST',), '/api/files/archive', 'files_archive'),
(('POST',), '/api/files/delete', 'files_delete'),
(('POST',), '/api/files/upload', 'files_upload'),
(('POST',), '/api/free/catalog', 'free_catalog'),
(('POST',), '/api/free/key', 'free_key'),
(('POST',), '/api/free/key/remove', 'free_key_remove'),
(('POST',), '/api/free/settings', 'free_settings'),
(('POST',), '/api/free/test', 'free_test'),
(('POST',), '/api/free/token', 'free_token'),
(('POST',), '/api/freellmapi/models', 'freellmapi_models'),
(('POST',), '/api/freellmapi/remove', 'freellmapi_remove'),
(('POST',), '/api/freellmapi/test', 'freellmapi_test'),
(('POST',), '/api/ideas', 'ideas'),
(('POST',), '/api/local/doctor', 'local_ai_doctor'),
(('POST',), '/api/local/gguf/cancel', 'local_gguf_cancel'),
(('POST',), '/api/local/gguf/cleanup-legacy', 'local_gguf_cleanup_legacy'),
(('POST',), '/api/local/gguf/delete', 'local_gguf_delete'),
(('POST',), '/api/local/gguf/import', 'local_gguf_import'),
(('POST',), '/api/local/gguf/pull', 'local_gguf_pull'),
(('POST',), '/api/local/gguf/pull/cancel', 'local_gguf_pull_cancel'),
(('POST',), '/api/local/gguf/pull/pause', 'local_gguf_pull_pause'),
(('POST',), '/api/local/gguf/pull/resume', 'local_gguf_pull_resume'),
(('POST',), '/api/local/gguf/runtime/ensure', 'local_gguf_runtime_ensure'),
(('POST',), '/api/local/gguf/upload', 'local_gguf_upload'),
(('POST',), '/api/local/gguf/use', 'local_gguf_use'),
(('POST',), '/api/local/pull', 'local_ai_pull'),
(('POST',), '/api/local/start', 'local_ai_start'),
(('POST',), '/api/local/test', 'local_ai_test'),
(('POST',), '/api/media/catalog', 'media_catalog'),
(('POST',), '/api/media/test', 'media_test'),
(('POST',), '/api/memory', 'memory_add'),
(('POST',), '/api/recommend', 'recommend'),
(('POST',), '/api/routines', 'routines_add'),
(('POST',), '/api/routines/{name}/run', 'routines_run'),
(('POST',), '/api/screen/explain', 'screen_explain'),
(('POST',), '/api/session/launch', 'session_launch'),
(('POST',), '/api/status', 'post_status'),
(('POST',), '/api/studio-queue', 'studio_queue_add'),
(('POST',), '/api/studio-queue/cancel', 'studio_queue_cancel'),
(('POST',), '/api/studio-queue/finish', 'studio_queue_finish'),
(('POST',), '/api/studio-queue/progress', 'studio_queue_progress'),
(('POST',), '/api/studio-queue/reorder', 'studio_queue_reorder'),
(('POST',), '/api/tasks/{task_id}/approve', 'task_approve'),
(('POST',), '/api/tasks/{task_id}/cancel', 'task_cancel'),
(('POST',), '/v1/chat/completions', 'v1_chat'),
(('PUT',), '/api/agents/selection', 'agents_select'),
(('PUT',), '/api/memory/{fact_id}', 'memory_edit'),
(('PUT',), '/api/freellmapi', 'freellmapi_put'),
(('PUT',), '/api/settings', 'settings_put'),
(('PUT',), '/api/skills/{name}', 'skills_put'),
}

EXPECTED_EXTERNAL = [
('/api/auth/info', 'auth_info', 29),
('/api/visual/studio/presets', 'presets', 14),
('/api/developer/studio/roots', 'roots', 5),
('/api/developer/studio/file', 'open_file', 2),
('/api/developer/studio/snapshot', 'snapshot', 8),
('/api/developer/studio/search', 'search', 2),
('/api/developer/studio/language/registry', 'registry', 2),
('/api/developer/studio/lsp/servers', 'servers', 6),
('/api/developer/studio/index/refresh', 'refresh', 4),
('/api/developer/studio/grounding', 'grounding', 1),
('/api/developer/studio/task-plan', 'task_plan', 1),
('/api/developer/studio/patch/preview', 'preview', 3),
('/api/developer/studio/create/preview', 'preview', 3),
('/api/developer/studio/adapters/catalog', 'catalog', 6),
('/api/developer/studio/latex/analyse', 'analyse', 4),
('/api/developer/studio/bibliography/preflight', 'preflight', 5),
('/api/developer/studio/texbuild/engines', 'engines', 5),
('/api/developer/studio/manuscripts/scan', 'scan', 3),
('/api/developer/studio/research-transfer/handoffs', 'handoffs', 3),
('/api/developer/studio/javascript/inspect', 'inspect', 2),
('/api/developer/studio/frontend/inspect', 'inspect', 3),
('/api/developer/studio/sql/inspect', 'inspect', 3),
('/api/developer/studio/data/inspect', 'inspect', 2),
('/api/agent/studios/catalog', 'catalog', 2),
('/api/developer/studio/php/inspect', 'inspect', 3),
('/api/developer/studio/python/inspect', 'inspect', 3),
('/api/developer/studio/go/inspect', 'inspect', 2),
('/api/developer/studio/rust/inspect', 'inspect', 2),
('/api/developer/studio/native/inspect', 'inspect', 2),
('/api/developer/studio/jvm/inspect', 'inspect', 2),
('/api/developer/studio/dotnet/inspect', 'inspect', 2),
('/api/developer/studio/android/inspect', 'inspect', 2),
('/api/developer/studio/swift/inspect', 'inspect', 2),
('/api/developer/studio/mobile/inspect', 'inspect', 2),
('/api/developer/studio/shell/inspect', 'inspect', 2),
('/api/developer/studio/run/detect', 'detect', 4),
('/api/developer/studio/git/status', 'status', 10),
('/api/developer/studio/account/status', 'api_status', 10),
('/api/developer/studio/remote/status', 'api_status', 8),
('/api/developer/studio/remote/review/status', 'api_status', 6),
('/api/developer/studio/mewreview/review', 'mewreview_review', 4),
('/api/developer/studio/polyglot/map', 'api_map', 7),
('/api/developer/studio/scripting/inspect', 'inspect', 2),
('/api/developer/studio/science/inspect', 'inspect', 2),
('/api/developer/studio/functional/inspect', 'inspect', 2),
('/api/developer/studio/beam/inspect', 'inspect', 2),
('/api/developer/studio/logic/inspect', 'inspect', 2),
('/api/developer/studio/emerging/inspect', 'inspect', 2),
('/api/developer/studio/infra/inspect', 'inspect', 2),
('/api/developer/studio/ios/wizard', 'wizard', 12),
('/api/developer/studio/phone/status', 'status_route', 11),
('/api/developer/studio/legacy/inspect', 'inspect', 2),
('/api/developer/studio/wasm/inspect', 'inspect', 1),
('/api/developer/studio/review/start', 'start', 5),
('/api/developer/studio/debug/detect', 'detect', 10),
('/api/developer/studio/devices/diagnose', 'diagnose', 3),
('/api/visual/studio/document/validate', 'validate_document', 3),
('/api/visual/studio/brand-kits/validate', 'validate_kit', 5),
('/api/documents/list', 'list_documents', 8),
('/api/documents/write/ai', 'write_document', 2),
('/api/documents/edit/formats', 'list_formats', 4),
('/api/documents/ai/review', 'review_document', 1),
('/api/documents/docx/structure', 'docx_structure', 2),
('/api/documents/research/source-info', 'source_info', 5),
('/api/research/studio/sources', 'sources', 8),
('/api/research/studio/plan/list', 'list_plans', 6),
('/api/research/studio/board/list', 'list_boards', 3),
('/api/research/studio/discovery/search', 'search', 7),
('/api/research/studio/compare/prepare', 'prepare', 6),
('/api/research/studio/publish/prepare', 'prepare', 5),
('/api/research/studio/ai/prepare', 'prepare', 5),
('/api/research/studio/handoff/sources', 'sources', 5),
('/api/research/studio/acceptance/audit', 'audit', 5),
('/api/research/studio/portable/create', 'create', 5),
('/api/documents/recovery/save', 'save_checkpoint', 4),
('/api/documents/quality/audit', 'quality_audit', 1),
('/api/spreadsheets/list', 'list_spreadsheets', 10),
('/api/spreadsheets/ai/audit', 'audit', 3),
('/api/spreadsheets/commercial/list', 'list_records', 7),
('/api/spreadsheets/finance/list', 'list_snapshots', 5),
('/api/spreadsheets/workflows/sources', 'sources', 6),
('/api/invoices/extract', 'extract', 6),
('/api/spreadsheets/release/readiness', 'readiness', 5),
('/api/director/storyboard/status', 'status', 30),
]

def _flatten(routes):
    out = []
    for route in routes:
        if type(route).__name__ == "_IncludedRouter":
            out += _flatten(route.original_router.routes)
        else:
            out.append(route)
    return out


def test_route_table_snapshot_equivalence():
    # 9 lazy external studio family groups first, then twelve internal routers
    # (including LAN and MewLoop), then static. Keep the exact route contract below.
    from mewlith.routes import studios
    kinds = [type(r).__name__ for r in server.app.routes]
    n_groups = len(studios.STUDIO_FAMILIES)
    assert kinds[:n_groups] == ["LazyStudioGroup"] * n_groups
    assert kinds[n_groups:n_groups + 12] == ["_IncludedRouter"] * 12
    assert kinds[n_groups + 12] == "Mount" and server.app.routes[n_groups + 12].name == "static"
    assert len(kinds) == n_groups + 13
    # Every external router loads cleanly on demand and preserves its exact routes.
    external = []
    for group in studios.load_all_external(server.app):
        for _, mod_router in group._loaded_modules:
            flat = _flatten(mod_router.routes)
            external.append((flat[0].path, flat[0].name, len(flat)))
    assert set(external) == set(EXPECTED_EXTERNAL)
    assert len(external) == len(EXPECTED_EXTERNAL)
    visual_group = next(g for g in server.app.routes[:n_groups] if g.family == "visual")
    visual = _flatten(visual_group.ensure_loaded().routes)
    assert [(tuple(sorted(r.methods)), r.name) for r in visual
            if r.path == "/api/visual/studio/generate"] == [(("POST",), "generate")]
    # Internal routes are exactly the pre-split table plus approved additions.
    internal = {(tuple(sorted(r.methods or [])), r.path, r.name)
                for r in _flatten(server.app.routes)
                if getattr(getattr(r, "endpoint", None), "__module__", "").startswith("mewlith.routes.")}
    enterprise = {
        (("GET",), "/api/enterprise/status", "enterprise_status"),
        (("GET",), "/api/enterprise/machine-id", "enterprise_machine_id"),
        (("POST",), "/api/enterprise/activate", "enterprise_activate"),
        (("POST",), "/api/enterprise/deactivate", "enterprise_deactivate"),
    }
    forge = {(("GET",), "/api/forge/status", "forge_status"), (("POST",), "/api/forge/inspect", "forge_inspect"),
             (("POST",), "/api/forge/generate", "forge_generate")}
    lan = {
        (("GET",), "/pair", "pair_page"),
        (("POST",), "/api/lan/pair", "pair"),
        (("GET",), "/api/lan/status", "status"),
        (("POST",), "/api/lan/enable", "enable"),
        (("POST",), "/api/lan/pairing", "pairing"),
        (("POST",), "/api/lan/revoke/{device_id}", "revoke"),
    }
    hindsight = {
        (("GET",), "/api/hindsight/health", "health"),
        (("GET",), "/api/hindsight/map", "map_data"),
        (("GET",), "/api/hindsight/aggregate", "aggregate"),
        (("GET",), "/api/hindsight/timeline", "timeline"),
        (("GET",), "/api/hindsight/search", "search"),
        (("GET",), "/api/hindsight/explain", "explain"),
        (("GET",), "/api/hindsight/practice", "practice"),
        (("GET",), "/api/hindsight/contradictions", "contradictions"),
        (("GET",), "/api/hindsight/eval", "eval_gates"),
        (("GET",), "/api/hindsight/audit", "audit"),
        (("POST",), "/api/hindsight/add", "add"),
        (("POST",), "/api/hindsight/review", "review"),
        (("POST",), "/api/hindsight/approve", "approve"),
        (("POST",), "/api/hindsight/practice/grade", "practice_grade"),
        (("POST",), "/api/hindsight/what-if", "what_if"),
        (("POST",), "/api/hindsight/import-memory", "import_memory"),
        (("GET",), "/api/hindsight/learn/status", "learn_status"),
        (("GET",), "/api/hindsight/learn/simulate", "learn_simulate"),
        (("POST",), "/api/hindsight/learn/mode", "learn_mode"),
        (("POST",), "/api/hindsight/learn/privacy", "learn_privacy"),
        (("POST",), "/api/hindsight/learn/consent", "learn_consent"),
        (("POST",), "/api/hindsight/learn/event", "learn_event"),
        (("POST",), "/api/hindsight/learn/batch", "learn_batch"),
        (("POST",), "/api/hindsight/learn/expire-low-value", "learn_expire"),
        (("POST",), "/api/hindsight/learn/feedback", "learn_feedback"),
        (("GET",), "/mewloop", "mewloop_page"),
    }
    map_routes = _flatten(server.app.routes[n_groups + 8].original_router.routes)
    assert {(tuple(sorted(r.methods or [])), r.path, r.name)
            for r in map_routes} == hindsight
    # Explicit additive, local-authenticated experimental artifact/viewer
    # routes; keep the exact old snapshot and reject any unexpected route.
    mewpilot_artifacts = {
        (("GET",), "/api/conversations/{cid}/artifacts", "artifact_list"),
        (("GET",), "/api/conversations/{cid}/artifacts/events", "artifact_events"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/content", "artifact_content"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/revisions", "artifact_revisions"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/external-copy", "artifact_external_copy"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/external-copy-info", "artifact_external_copy_info"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/playback", "artifact_playback"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/preview", "artifact_preview"),
        (("GET",), "/api/conversations/{cid}/artifacts/{artifact_id}/raster", "artifact_raster"),
        (("POST",), "/api/conversations/{cid}/artifacts/{artifact_id}/studio", "artifact_studio_copy"),
        (("GET",), "/api/files/preview-info", "files_preview_info"),
        (("GET",), "/api/files/view-raster", "files_view_raster"),
        (("GET",), "/api/files/studio-capabilities", "files_studio_capabilities"),
        (("POST",), "/api/files/studio-copy", "files_studio_copy"),
        (("GET",), "/api/files/managed-retention", "files_managed_retention"),
        (("POST",), "/api/files/managed-retention/review", "files_managed_retention_review"),
        (("POST",), "/api/files/managed-retention/remove", "files_managed_retention_remove"),
        (("GET",), "/api/local/mewpet-preview", "mewpet_preview_capability"),
    }
    assert len(mewpilot_artifacts) == 18
    assert internal == (EXPECTED_INTERNAL | {(("GET",), "/api/state", "state_get")}
                        | enterprise | forge | lan | hindsight | mewpilot_artifacts)
    assert len(internal) == 165


def test_server_delegates_mutable_state_to_common(monkeypatch):
    assert server.TASKS is _common.TASKS
    assert server.ask is _common.ask
    assert server.SCHEDULER is _common.SCHEDULER
    assert server.MAX_REQUEST_BODY == _common.MAX_REQUEST_BODY
    sentinel = object()
    monkeypatch.setattr(_common, "TASKS", sentinel)
    assert server.TASKS is sentinel  # rebinding _common is seen through server


# -- settings schema ----------------------------------------------------------

def test_settings_model_is_the_single_source_of_truth():
    assert settings.DEFAULTS == settings.Settings().model_dump()
    assert set(settings.DEFAULTS) == set(settings.Settings.model_fields)
    assert settings.DEFAULTS["mode"] is None
    assert settings.DEFAULTS["preferred_provider"] is None
    assert settings.DEFAULTS["theme"] == "midnight"
    assert settings.DEFAULTS["accent"] == "#7C3AED"


def test_validate_strips_unknown_and_disclaimer_but_refuses_secrets():
    assert settings.validate({"surprise": 1, "theme": "cloud"}) == {"theme": "cloud"}
    assert settings.validate({"disclaimer_accepted": {"version": 99}}) == {}
    for bad in ({"api_key": "x"}, {"nim_token": "x"}, {"client_secret": "x"}, {"password": "x"}):
        with pytest.raises(settings.SettingsError):
            settings.validate(bad)


def test_validate_mode_and_preferred_provider():
    assert settings.validate({"mode": "chat"}) == {"mode": "chat"}
    assert settings.validate({"mode": None}) == {"mode": None}
    assert settings.validate({"preferred_provider": "auto"}) == {"preferred_provider": "auto"}
    assert settings.validate({"preferred_provider": "groq"}) == {"preferred_provider": "groq"}
    assert settings.validate({"preferred_provider": None}) == {"preferred_provider": None}
    for bad in ({"mode": "yolo"}, {"preferred_provider": "nope"}, {"preferred_provider": 3}):
        with pytest.raises(settings.SettingsError):
            settings.validate(bad)


def test_validate_explicit_null_only_for_nullable_fields():
    for ok in ("mode", "preferred_provider", "approval_mode", "local_model", "gguf_model",
               "intro_seen_version", "ai_tasks", "custom_llm", "freellmapi", "preferred_model",
               "ollama_url", "local_llm_url",
               "media_engines", "media_langs"):
        assert settings.validate({ok: None}) == {ok: None}
    for bad in ("theme", "layout", "accent", "default_mode", "provider_order", "allowed_roots",
                "offline", "auto_memory", "media_label", "paid_allowed", "offline_processor",
                "offline_backend"):
        with pytest.raises(settings.SettingsError):
            settings.validate({bad: None})