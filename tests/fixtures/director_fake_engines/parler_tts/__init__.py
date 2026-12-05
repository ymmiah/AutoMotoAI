"""Test stand-in for ``parler_tts``: same call shapes as Indic Parler-TTS, synthetic audio, no model, no network."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from types import SimpleNamespace


def _log(event: dict) -> None:
    path = os.environ.get("FAKE_KOKORO_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")


class ParlerTTSForConditionalGeneration:
    @classmethod
    def from_pretrained(cls, path, local_files_only=False, **kw):
        assert local_files_only and Path(path, "model.safetensors").is_file(), "must load the local pinned folder"
        assert os.environ.get("HF_HUB_OFFLINE") == "1"
        m = cls()
        m.config = SimpleNamespace(sampling_rate=44100)
        return m

    def to(self, device):
        return self

    def generate(self, input_ids=None, attention_mask=None, prompt_input_ids=None, prompt_attention_mask=None, **kw):
        _log({"event": "parler", "description": input_ids, "text": prompt_input_ids})
        n = int(44100 * max(0.3, 0.05 * len(str(prompt_input_ids))))
        return [0.2 * math.sin(2 * math.pi * 180 * i / 44100) for i in range(n)]
