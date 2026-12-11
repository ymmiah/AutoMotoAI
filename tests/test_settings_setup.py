"""Settings > AI providers and Offline AI: easy setup and testing."""

from __future__ import annotations

import pytest

from mewlith import gguf_runtime, legacy


def test_tokens_per_second_from_llama_cpp_timings():
    assert gguf_runtime.tokens_per_second({"timings": {"predicted_per_second": 23.456}}) == 23.5
    assert gguf_runtime.tokens_per_second({"timings": {"predicted_n": 40, "predicted_ms": 2000}}) == 20.0
    assert gguf_runtime.tokens_per_second({"choices": []}) is None  # never made up


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    old_root, new = tmp_path / "automoto", tmp_path / "mewlith" / "gguf"
    old = old_root / "models" / "gguf"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    monkeypatch.setattr(legacy, "old_data_dir", lambda: old_root)
    monkeypatch.setattr(gguf_runtime, "models_dir", lambda: new)
    return old, new


def test_cleanup_deletes_only_true_duplicates_by_hash(dirs):
    old, new = dirs
    (old / "same.gguf").write_bytes(b"A" * 64)
    (new / "same.gguf").write_bytes(b"A" * 64)
    (old / "differs.gguf").write_bytes(b"B" * 64)  # same name and size, different bytes
    (new / "differs.gguf").write_bytes(b"C" * 64)
    (old / "only-old.gguf").write_bytes(b"D" * 64)
    with pytest.raises(ValueError):
        gguf_runtime.delete_legacy_duplicates()
    out = gguf_runtime.delete_legacy_duplicates(confirm=True)
    assert out["removed"] == ["same.gguf"] and out["kept"] == ["differs.gguf"]
    assert not (old / "same.gguf").exists()
    assert (old / "differs.gguf").exists() and (old / "only-old.gguf").exists()
    assert (new / "same.gguf").exists() and (new / "differs.gguf").exists()
