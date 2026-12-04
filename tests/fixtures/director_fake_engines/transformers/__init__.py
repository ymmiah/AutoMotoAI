"""Test stand-in for the bit of ``transformers`` Indic Parler-TTS uses (AutoTokenizer), offline only."""
from __future__ import annotations

import os
from pathlib import Path


class _Batch:
    def __init__(self, text):
        self.input_ids = text
        self.attention_mask = [1] * len(text)

    def to(self, device):
        return self


class AutoTokenizer:
    @classmethod
    def from_pretrained(cls, path, local_files_only=False, **kw):
        assert local_files_only and Path(path, "tokenizer_config.json").is_file(), "must load the local pinned folder"
        assert os.environ.get("HF_HUB_OFFLINE") == "1"
        return cls()

    def __call__(self, text, return_tensors=None):
        return _Batch(text)
