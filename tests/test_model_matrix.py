"""Model matrix (scripts/model_matrix.py): catalogue integrity, truthful free claims
(especially Z.ai), and live-check behaviour with fakes - no network, no downloads."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from mewlith import gguf_runtime, local_llm
from mewlith import providers as prov

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("model_matrix", ROOT / "scripts" / "model_matrix.py")
assert spec and spec.loader
matrix = importlib.util.module_from_spec(spec)
sys.modules["model_matrix"] = matrix
spec.loader.exec_module(matrix)


@pytest.fixture(scope="module")
def rows():
    return matrix.collect()


def _find(rows, kind, provider, model):
    return next(r for r in rows if (r["kind"], r["provider"], r["model"]) == (kind, provider, model))


def test_matrix_covers_every_advertised_catalogue(rows):
    counts = matrix.summarise(rows)
    assert counts["by_kind"]["gguf"]["advertised"] == len(gguf_runtime.CATALOG)
    assert counts["by_kind"]["ollama"]["advertised"] == len(local_llm.CATALOG)
    cloud_providers = {r["provider"] for r in rows if r["kind"] == "cloud"}
    assert cloud_providers == {p.id for p in prov.REGISTRY.values() if not p.local and p.id not in ("custom", "freellmapi")}
    assert {r["provider"] for r in rows if r["kind"] == "mode"} == {"custom", "freellmapi", "ollama", "local"}
    # Default run verifies nothing and says why for every row.
    assert counts["verified"] == 0 and counts["failed"] == 0
    assert all(r["reason"] for r in rows)


def test_catalogues_have_no_integrity_errors(rows):
    errors = [(r["kind"], r["provider"], r["model"], e) for r in rows for e in r["errors"]]
    assert errors == []


def test_known_catalogue_gaps_stay_visible_as_warnings(rows):
    warned = {(r["kind"], r["provider"], r["model"]) for r in rows if r["warnings"]}
    # Licence field that names no licence, trial labelled free-tier:
    # reported, not silently dropped. Z.ai joined the free-router catalogue
    # in PR #204, so it must no longer warn as missing.
    assert ("gguf", "local", "kimi-k2-distill-32b") in warned
    assert ("cloud", "cerebras", "gpt-oss-120b") in warned
    assert ("free-catalog", "zai", "") not in warned


def test_gguf_rows_carry_url_size_ram_and_licence(rows):
    for row in (r for r in rows if r["kind"] == "gguf"):
        assert row["url"].startswith("https://huggingface.co/")
        assert row["download_gb"] > 0
        assert 0 < row["min_ram_gb"] <= row["comfort_ram_gb"]
        assert row["license"]
    kimi = _find(rows, "gguf", "local", "kimi-k2")
    assert kimi["downloadable"] is False  # listed for size honesty, never offered


def test_zai_defaults_are_the_free_flash_models_only():
    zai = prov.REGISTRY["zai"]
    assert zai.base_url == "https://api.z.ai/api/paas/v4"
    assert zai.signup_url == "https://z.ai/manage-apikey/apikey-list"
    assert zai.free_tier is True
    assert zai.text_model == "glm-4.7-flash"
    assert zai.vision_model == "glm-4.6v-flash" and zai.supports_vision is True
    advertised = {zai.text_model, zai.vision_model, zai.strong_model, zai.agent_model,
                  *(m for models in zai.fallbacks.values() for m in models)}
    advertised.discard(None)
    # glm-4.6 is token-metered ($0.60/$2.20 per 1M on Z.ai's pricing page,
    # checked 2026-12-15): it must never be a default or a fallback.
    assert advertised <= matrix.ZAI_FREE_MODELS
    assert "glm-4.6" not in advertised
    assert "paid" in zai.notes and "ZAI_STRONG_MODEL" in zai.notes


def test_zai_strong_steps_stay_free_without_an_env_opt_in(monkeypatch):
    monkeypatch.delenv("ZAI_STRONG_MODEL", raising=False)
    monkeypatch.delenv("ZAI_MODEL", raising=False)
    zai = prov.REGISTRY["zai"]
    assert set(zai.all_models("strong")) <= matrix.ZAI_FREE_MODELS
    assert set(zai.all_models("agent")) <= matrix.ZAI_FREE_MODELS
    assert set(zai.all_models("vision")) <= matrix.ZAI_FREE_MODELS


def test_free_tier_claims_are_consistent(rows):
    for row in (r for r in rows if r["kind"] == "cloud" and r["free_tier"]):
        assert row["signup_url"].startswith("https://")
        if row["provider"] == "openrouter":
            assert row["model"] == "openrouter/free" or row["model"].endswith(":free")
        if row["provider"] == "zai":
            assert row["model"] in matrix.ZAI_FREE_MODELS


def test_live_check_stops_a_provider_after_429():
    rows = matrix.collect()
    calls = []

    def complete(spec_, ping, model, key, **kw):
        calls.append((spec_.id, model))
        if spec_.id == "zai":
            raise prov.ProviderError("zai", "rate limited", status=429)
        return "ok"

    matrix.live_check(rows, complete_fn=complete,
                      key_fn=lambda s: "test-key" if s.id in ("zai", "groq") else None)
    zai_rows = [r for r in rows if r["provider"] == "zai" and r["kind"] == "cloud"]
    assert [c for c in calls if c[0] == "zai"] == [("zai", "glm-4.7-flash")]  # one call, then stop
    assert all(r["status"] == "unverified" for r in zai_rows)  # 429 is not a verification
    groq_rows = [r for r in rows if r["provider"] == "groq" and r["kind"] == "cloud"]
    assert all(r["status"] == "verified" for r in groq_rows)
    # Paid providers are never called without --live-paid, key or not.
    assert not [c for c in calls if c[0] in ("openai", "claude", "kimi", "mistral")]


def test_live_check_without_a_key_says_unverified_not_failed():
    rows = matrix.collect()
    matrix.live_check(rows, complete_fn=lambda *a, **kw: pytest.fail("must not be called"),
                      key_fn=lambda s: None)
    zai = _find(rows, "cloud", "zai", "glm-4.7-flash")
    assert zai["status"] == "unverified" and "ZAI_API_KEY" in zai["reason"]


def test_live_check_survives_a_broken_key_lookup():
    rows = matrix.collect()

    def broken_key(spec_):
        raise RuntimeError("no keychain")

    matrix.live_check(rows, complete_fn=lambda *a, **kw: pytest.fail("must not be called"),
                      key_fn=broken_key)
    assert all(r["status"] == "unverified" for r in rows if r["kind"] == "cloud")


def test_live_check_only_loads_small_already_downloaded_gguf():
    rows = matrix.collect(installed_gguf={"qwen2.5-0.5b", "qwen3-8b"})
    tested = []

    def gguf_test(model_id):
        tested.append(model_id)
        return {"ok": True}

    matrix.live_check(rows, complete_fn=lambda *a, **kw: "ok", key_fn=lambda s: None,
                      gguf_test_fn=gguf_test, installed_gguf={"qwen2.5-0.5b", "qwen3-8b"},
                      ollama_installed=[])
    assert tested == ["qwen2.5-0.5b"]  # 5 GB row is above the 3 GB cap; the rest are not downloaded
    assert _find(rows, "gguf", "local", "qwen2.5-0.5b")["status"] == "verified"
    big = _find(rows, "gguf", "local", "qwen3-8b")
    assert big["status"] == "unverified" and "max-local-gb" in big["reason"]


def test_main_default_run_is_offline_and_exits_zero(capsys):
    assert matrix.main([]) == 0
    out = capsys.readouterr().out
    assert "Advertised" in out and "verified 0" in out
