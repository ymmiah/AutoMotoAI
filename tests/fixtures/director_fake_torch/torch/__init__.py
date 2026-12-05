"""Test stand-in for the bit of ``torch`` the Canora engine uses: load a voice pack, no_grad, cuda check."""
from __future__ import annotations

import contextlib
from pathlib import Path


class cuda:  # noqa: N801 - same shape as torch.cuda
    @staticmethod
    def is_available() -> bool:
        return False


def load(path, weights_only=False, **kw):
    assert weights_only, "voice packs are loaded with weights_only=True"
    assert Path(path).is_file()
    return [[0.0] * 256 for _ in range(510)]


def no_grad():
    return contextlib.nullcontext()
