"""Test stand-in for the bit of ``torch`` Director's make_visuals.py uses. FAKE_CUDA_GB=8 pretends an 8 GB NVIDIA GPU."""
from __future__ import annotations

import contextlib
import os

bfloat16, float32 = "bfloat16", "float32"


class Tensor:
    def __init__(self, shape=(1, 512, 4096), device="cpu"):
        self.shape, self.device = tuple(shape), device

    def __getitem__(self, _k):
        return self

    def size(self, i):
        return self.shape[i]

    def new_zeros(self, *shape):
        return Tensor(shape, self.device)

    def to(self, *args, **_kw):
        dev = next((a for a in args if a in ("cuda", "cpu")), self.device)
        return Tensor(self.shape, dev)

    def sum(self):
        return 7


def cat(tensors, _dim=0):
    return Tensor(tensors[0].shape, tensors[0].device)


def no_grad():
    return contextlib.nullcontext()


class Generator:
    def __init__(self, device="cpu"):
        self.device, self.seed = device, None

    def manual_seed(self, s):
        self.seed = int(s)
        return self


class _Props:
    def __init__(self, gb):
        self.name, self.total_memory = "Fake NVIDIA GPU", int(gb * 2**30)


class cuda:  # noqa: N801 - same shape as torch.cuda
    @staticmethod
    def _gb() -> float:
        return float(os.environ.get("FAKE_CUDA_GB") or 0)

    @staticmethod
    def is_available() -> bool:
        return cuda._gb() > 0

    @staticmethod
    def get_device_properties(_i):
        return _Props(cuda._gb())

    @staticmethod
    def mem_get_info():
        total = int(cuda._gb() * 2**30)
        return (int(float(os.environ.get("FAKE_CUDA_FREE_GB") or cuda._gb()) * 2**30), total)

    @staticmethod
    def reset_peak_memory_stats():
        return None

    @staticmethod
    def max_memory_allocated():
        return int(6.5 * 2**30)

    @staticmethod
    def empty_cache():
        return None


def device(name):
    return name
