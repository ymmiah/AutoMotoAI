"""Bounded re-encoding contract, no real audio or external providers."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def module(monkeypatch):
    folder = Path(__file__).resolve().parents[1] / "mewlith/skills_bundled/mewlith-director/scripts"
    monkeypatch.syspath_prepend(str(folder))
    spec = importlib.util.spec_from_file_location("loudnorm_retry_fixture", folder / "loudnorm_2pass.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "need", lambda _: "ffmpeg")
    return mod


def setup_trial(module, monkeypatch, tmp_path, peaks, loudness="-14.05"):
    src, dst = tmp_path / "source.mp4", tmp_path / "output.mp4"
    src.write_bytes(b"original fixture")
    dst.write_bytes(b"existing verified output")
    values = iter(peaks)
    commands = []
    def measure(path, *_args):
        if path == src:
            return dict(input_i="-14", input_tp="-8", input_lra="3", input_thresh="-24", target_offset="0")
        return dict(input_i=loudness, input_tp=str(next(values)))
    def run(cmd, **kwargs):
        if kwargs.get("check") is False:
            return SimpleNamespace(stderr="Video:")
        commands.append(cmd)
        Path(cmd[-1]).write_bytes(f"encoded trial {len(commands)}".encode())
        return SimpleNamespace(stderr="")
    monkeypatch.setattr(module, "measure", measure)
    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(module.sys, "argv", ["loudnorm", str(src), str(dst)])
    return src, dst, commands


def test_peak_retry_from_original_and_atomic_publish(module, monkeypatch, tmp_path, capsys):
    src,dst,commands=setup_trial(module,monkeypatch,tmp_path,[-0.48,-1.1])
    assert module.main()==0
    assert len(commands)==2
    assert all(src in c and "copy" in c for c in commands)
    assert "TP=-1.5:" in " ".join(map(str,commands[0]))
    assert "TP=-2.32:" in " ".join(map(str,commands[1]))
    assert dst.read_bytes()==b"encoded trial 2"
    assert src.read_bytes()==b"original fixture"
    assert "retrying from original" in capsys.readouterr().out
    assert not list(tmp_path.glob(".mewlith-loudnorm-*"))


def test_exhausted_retries_never_replace_existing_file(module, monkeypatch, tmp_path, capsys):
    src,dst,commands=setup_trial(module,monkeypatch,tmp_path,[-0.48,-0.4,-0.3])
    assert module.main()==1 and len(commands)==3
    assert dst.read_bytes()==b"existing verified output"
    assert src.read_bytes()==b"original fixture"
    assert "no verified output was published" in capsys.readouterr().out
    assert not list(tmp_path.glob(".mewlith-loudnorm-*"))


def test_loudness_failure_with_safe_peak_is_not_hidden(module, monkeypatch, tmp_path):
    _,dst,commands=setup_trial(module,monkeypatch,tmp_path,[-1.1],loudness="-17")
    assert module.main()==1 and len(commands)==1
    assert dst.read_bytes()==b"existing verified output"


def test_same_input_output_refused(module, monkeypatch, tmp_path):
    src=tmp_path/"input.mp4";src.write_bytes(b"original")
    monkeypatch.setattr(module.sys,"argv",["loudnorm",str(src),str(src)])
    with pytest.raises(SystemExit):module.main()
    assert src.read_bytes()==b"original"
