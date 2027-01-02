import os

import pytest


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch):
    """Host Git config (signing, identity, default branch) must not change tests."""
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    monkeypatch.delenv("GIT_CONFIG_PARAMETERS", raising=False)
    for key in [k for k in os.environ
                if k.startswith("GIT_CONFIG_KEY_") or k.startswith("GIT_CONFIG_VALUE_")]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "T")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "T")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@example.com")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch, tmp_path_factory):
    """Every test gets its own ~/.mewlith so nothing touches the real one."""
    home = tmp_path_factory.mktemp("mewlith_home")
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(home))
    # D3: a fresh install (no settings file) starts offline, but the suite was written for an
    # existing install with Offline off. Give every test that baseline; a test that needs a
    # fresh install removes the file first (see tests/test_offline_first_run.py).
    (home / "settings.json").write_text('{"offline": false}', encoding="utf-8")
    for k in ("AI_PROVIDER", "AI_TIMEOUT", "MEWLITH_WORKSPACE", "MEWLITH_MEMORY_DB", "MEWLITH_APPROVAL", "MEWLITH_AUTO_APPROVE",
              "MEWLITH_BLOCK_TOOLS", "MEWLITH_TOOL_MODE", "MEWLITH_ENABLE_DESKTOP", "MEWLITH_ALLOW_SHELL", "MEWLITH_ARTIFACT_CATALOG_EXPERIMENTAL", "MEWLITH_MANAGED_RETENTION_EXPERIMENTAL", "MEWLITH_MEWPET_EXPERIMENTAL", "MEWLITH_MAX_STEPS", "MEWLITH_NET_ALLOW_CIDRS", "MEWLITH_MCP_CONFIG",
              "MEWLITH_MODE", "MEWLITH_SIGNUP", "MEWLITH_OFFLINE", "MEWLITH_OLLAMA", "OLLAMA_MODEL", "OLLAMA_HOST", "LOCAL_AI_CONTEXT", "LOCAL_AI_THINK", "LOCAL_LLM_URL", "LOCAL_LLM_MODEL", "MEWLITH_DEFAULT_QUOTA_MINUTES", "MEWLITH_ADMIN_USER", "MEWLITH_ADMIN_PASSWORD", "MEWLITH_SETUP_CODE", "MEWLITH_ADMIN_RESET",
              "MEWLITH_ENGINE_REGISTRY", "MEWLITH_COOKIE_SECURE", "MEWLITH_ALLOW_HTTP_DEVICES", "MEWLITH_APP_ORIGINS", "MEWLITH_DEVICE_DAYS", "RENDER_EXTERNAL_HOSTNAME", "KOYEB_PUBLIC_DOMAIN", "SPACE_HOST"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MEWLITH_SANDBOX", "local")
    monkeypatch.setenv("MEWLITH_ALLOWED_HOSTS", "testserver")  # FastAPI TestClient's Host header
    monkeypatch.setenv("MEWLITH_RATE_LIMIT", "0")
    for k in ("MEWLITH_ALLOWED_ROOTS", "MEWLITH_ALLOWED_ORIGINS", "MEWLITH_LAUNCH_TOKEN", "MEWLITH_API_TOKEN",
              "GITHUB_TOKEN", "GH_TOKEN", "GITLAB_TOKEN", "GITLAB_URL", "VERCEL_TOKEN", "FIGMA_TOKEN", "NOTION_TOKEN",
              "ZOTERO_API_KEY", "ZOTERO_USER_ID", "GOOGLE_ACCESS_TOKEN", "MS_GRAPH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    return home


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    """No real backoff sleeps, and a fresh "model unavailable" cache, in every test."""
    from mewlith import providers, router

    sleeps: list[float] = []
    monkeypatch.setattr(router, "_sleep", sleeps.append)
    from mewlith import local_llm

    providers.clear_unavailable()
    local_llm.forget_installed()
    from mewlith import keyless

    # Keyless cooldowns and discovered model lists are process-wide: a timeout in one test
    # must not hide the keyless providers from the next. Tests never contact the live
    # keyless /models endpoints in the background (discovery tests call discover() mocked).
    keyless.clear_cooldowns()
    monkeypatch.setattr(keyless, "_refresh_async", lambda provider_id: None)
    monkeypatch.delenv("MEWLITH_RETRIES", raising=False)
    monkeypatch.delenv("MEWLITH_RETRY_BUDGET_S", raising=False)
    yield sleeps
    providers.clear_unavailable()
    keyless.clear_cooldowns()


@pytest.fixture(autouse=True)
def no_real_ai_keychain(monkeypatch):
    """Free AI keys: never read the real OS keychain from tests (a test can install a fake one)."""
    from mewlith import free_router

    monkeypatch.setattr(free_router, "_backend", lambda: None)
    monkeypatch.setattr(free_router, "_session_keys", {})
    monkeypatch.setattr(free_router, "_cache", {})
    monkeypatch.setattr(free_router, "_minute", {})
    free_router._EVENTS.clear()
