"""Test stand-in for the ``kokoro`` package: same call shapes, synthetic audio, no model, no network."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path


def _log(event: dict) -> None:
    path = os.environ.get("FAKE_KOKORO_LOG")
    if path:
        event["offline"] = os.environ.get("HF_HUB_OFFLINE")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")


class KModel:
    def __init__(self, repo_id=None, config=None, model=None, disable_complex=False):
        assert config and Path(config).is_file(), "config must be the local pinned file"
        assert model and Path(model).is_file(), "model must be the local pinned file"
        _log({"event": "model", "repo": repo_id, "config": str(config), "model": str(model)})
        self.device = "cpu"

    def to(self, device):
        self.device = device
        return self

    def eval(self):
        return self


class _Result:
    def __init__(self, audio):
        self.audio = audio


class KPipeline:
    def __init__(self, lang_code, repo_id=None, model=True, **kw):
        self.lang_code = lang_code
        _log({"event": "pipeline", "lang_code": lang_code})

    def __call__(self, text, voice=None, speed=1, **kw):
        assert voice and Path(voice).is_file(), "voice must be a local pinned .pt file"
        _log({"event": "say", "lang_code": self.lang_code, "voice": Path(voice).name, "text": text, "speed": speed})
        n = int(24000 * max(0.3, 0.06 * len(text)) / float(speed))
        yield _Result([0.3 * math.sin(2 * math.pi * 220 * i / 24000) for i in range(n)])


def _model_call(self, phonemes, ref_s=None, speed=1, return_output=False):
    """KModel(phonemes, ref_s, speed) -> audio, as Canora (Kokoro architecture) calls it."""
    _log({"event": "phonemes", "phonemes": phonemes, "speed": speed})
    n = int(24000 * max(0.2, 0.05 * len(phonemes)) / float(speed))
    return [0.25 * math.sin(2 * math.pi * 330 * i / 24000) for i in range(n)]


KModel.__call__ = _model_call
