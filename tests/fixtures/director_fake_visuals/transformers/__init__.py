"""Test stand-in: the UMT5 text encoder and tokenizer Wan2.2 uses (local folders only)."""
from pathlib import Path

import torch


def _local(path, kw, sub=""):
    assert kw.get("local_files_only") is True, "models load from the pinned local folder only"
    assert (Path(path) / sub).is_dir(), f"missing {path}/{sub}"


class _Ids:
    input_ids = torch.Tensor((1, 512))
    attention_mask = torch.Tensor((1, 512))


class AutoTokenizer:
    @classmethod
    def from_pretrained(cls, path, subfolder="", **kw):
        _local(path, kw, subfolder)
        return cls()

    def __call__(self, texts, **_kw):
        return _Ids()


class _Out:
    last_hidden_state = torch.Tensor((1, 512, 4096))


class UMT5EncoderModel:
    @classmethod
    def from_pretrained(cls, path, subfolder="", **kw):
        _local(path, kw, subfolder)
        return cls()

    def __call__(self, *_a):
        return _Out()
