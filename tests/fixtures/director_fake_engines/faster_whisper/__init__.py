"""Test stand-in for ``faster_whisper``: timed words from FAKE_WHISPER_TEXT spread over the audio length."""
from __future__ import annotations

import json
import os
import wave
from pathlib import Path
from types import SimpleNamespace


class WhisperModel:
    def __init__(self, model_size_or_path, device="auto", compute_type="default", local_files_only=False, **kw):
        assert local_files_only, "must never download"
        assert Path(model_size_or_path).is_dir(), "must be the local pinned folder"
        assert os.environ.get("HF_HUB_OFFLINE") == "1"
        self.device, self.compute_type = device, compute_type

    def transcribe(self, audio, language=None, word_timestamps=False, vad_filter=False, beam_size=5, **kw):
        log = os.environ.get("FAKE_WHISPER_LOG")
        if log:
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"device": self.device, "compute_type": self.compute_type,
                                     "initial_prompt": kw.get("initial_prompt"), "hotwords": kw.get("hotwords")}) + "\n")
        if os.environ.get("FAKE_WHISPER_CRASH") == "1":
            raise ValueError("a bug that is not about the GPU")
        if os.environ.get("FAKE_WHISPER_CUDA_FAIL") == "1" and self.device == "cuda":
            def broken():  # like ctranslate2: the GPU libraries fail when the segments are first read
                raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
                yield  # pragma: no cover
            return broken(), SimpleNamespace(language=language or "en", language_probability=0.9, duration=1.0)
        try:
            with wave.open(str(audio), "rb") as w:
                dur = w.getnframes() / float(w.getframerate())
        except (wave.Error, EOFError):
            dur = float(os.environ.get("FAKE_WHISPER_DURATION", "6"))
        text = os.environ.get("FAKE_WHISPER_TEXT", "hello world")
        lang = language or os.environ.get("FAKE_WHISPER_LANG", "en")
        nospace = os.environ.get("FAKE_WHISPER_NOSPACE") == "1"
        toks = list(text.replace(" ", "")) if nospace else text.split()
        start, end = 0.3, max(0.6, dur - 0.3)
        step = (end - start) / max(1, len(toks))
        words = [SimpleNamespace(start=start + k * step, end=start + (k + 0.9) * step,
                                 word=t if nospace or k == 0 else " " + t, probability=0.9) for k, t in enumerate(toks)]
        seg = SimpleNamespace(start=start, end=end, text=("" if nospace else " ") + ("".join(toks) if nospace else " ".join(toks)),
                              words=words if word_timestamps else None)
        info = SimpleNamespace(language=lang, language_probability=0.97, duration=dur)
        return iter([seg]), info
