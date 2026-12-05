"""Test stand-in for the diffusers pieces make_visuals.py uses: FLUX.1-schnell and Wan2.2 image-to-video.
Pictures are real PNGs (colour from the seed); clips are real videos made by ffmpeg. FAKE_I2V_FAIL=1 fails the
image-to-video call like an out-of-memory error."""
from __future__ import annotations

import os
import struct
import zlib
from pathlib import Path

import _fakelog


def _local(path, kw, sub=""):
    assert kw.get("local_files_only") is True, "models load from the pinned local folder only"
    assert (Path(path) / sub).is_dir(), f"missing {path}/{sub}"


class GGUFQuantizationConfig:
    def __init__(self, compute_dtype=None):
        self.compute_dtype = compute_dtype


class _Single:
    @classmethod
    def from_single_file(cls, path, quantization_config=None, config="", subfolder="", torch_dtype=None):
        assert Path(path).is_file() and str(path).endswith(".gguf")
        assert isinstance(quantization_config, GGUFQuantizationConfig)
        assert (Path(config) / subfolder / "config.json").is_file()
        _fakelog.event(event="gguf", file=Path(path).name)
        return cls()


class FluxTransformer2DModel(_Single):
    def enable_group_offload(self, onload_device=None, offload_device=None, offload_type="", num_blocks_per_group=0, **kw):
        assert str(onload_device) == "cuda" and str(offload_device) == "cpu" and not kw.get("use_stream"), "no pinned memory"
        _fakelog.event(event="placement", pipe="FluxPipeline", how="group_offload")


class _Vae:
    def to(self, dev):
        return self


class WanTransformer3DModel(_Single):
    pass


class AutoencoderKLWan:
    @classmethod
    def from_pretrained(cls, path, subfolder="", torch_dtype=None, **kw):
        _local(path, kw, subfolder)
        o = cls()
        o.dtype = torch_dtype
        return o

    def enable_tiling(self):
        return None


class Image:
    def __init__(self, w, h, seed=0):
        self.size, self.seed = (w, h), seed

    def resize(self, size):
        return Image(size[0], size[1], self.seed)

    def save(self, path):
        w, h = self.size
        rgb = bytes(((self.seed * 37) % 256, (self.seed * 91) % 256, (self.seed * 53) % 256))
        raw = b"".join(b"\x00" + rgb * w for _ in range(h))

        def chunk(t, d):
            return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                               + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class _Out:
    def __init__(self, images=None, frames=None):
        self.images, self.frames = images, frames


class _Pipe:
    def to(self, dev):
        _fakelog.event(event="placement", pipe=type(self).__name__, how=f"to:{dev}")
        return self

    def enable_model_cpu_offload(self):
        _fakelog.event(event="placement", pipe=type(self).__name__, how="model_offload")


class FluxPipeline(_Pipe):
    @classmethod
    def from_pretrained(cls, path, transformer=None, torch_dtype=None, **kw):
        _local(path, kw)
        o = cls()
        o.text_encoder = o.text_encoder_2 = object()
        o.transformer, o.vae = transformer, _Vae()
        return o

    def encode_prompt(self, prompt, prompt_2=None, device="cpu", max_sequence_length=256):
        import torch
        assert device == "cpu", "text encoders run on the CPU"
        return torch.Tensor((1, 256, 4096)), torch.Tensor((1, 768)), None

    def __call__(self, prompt_embeds=None, pooled_prompt_embeds=None, width=0, height=0, num_inference_steps=0,
                 guidance_scale=None, generator=None, callback_on_step_end=None):
        assert prompt_embeds.device == "cuda" and self.text_encoder is None and self.transformer is not None
        for i in range(num_inference_steps):
            if callback_on_step_end:
                callback_on_step_end(self, i, 0, {})
        _fakelog.event(event="still", seed=generator.seed, size=f"{width}x{height}", steps=num_inference_steps)
        return _Out(images=[Image(width, height, generator.seed)])


class WanImageToVideoPipeline(_Pipe):
    @classmethod
    def from_pretrained(cls, path, transformer=None, vae=None, text_encoder="x", **kw):
        _local(path, kw)
        assert text_encoder is None and transformer is not None
        o = cls()
        o.vae = vae
        return o

    def __call__(self, image=None, prompt_embeds=None, negative_prompt_embeds=None, height=0, width=0, num_frames=0,
                 num_inference_steps=0, guidance_scale=None, generator=None, callback_on_step_end=None):
        assert prompt_embeds.device == "cuda" and negative_prompt_embeds.device == "cuda"
        assert (num_frames - 1) % 4 == 0 and image.size == (width, height)
        if os.environ.get("FAKE_I2V_FAIL"):
            raise RuntimeError("CUDA out of memory (fake)")
        for i in range(num_inference_steps):
            callback_on_step_end(self, i, 0, {})
        _fakelog.event(event="i2v", seed=generator.seed, frames=num_frames, size=f"{width}x{height}", steps=num_inference_steps,
                       vae=getattr(self.vae, "dtype", None))
        return _Out(frames=[[image] * num_frames])
