#!/usr/bin/env python3
"""Build the full audio mix from the timeline: VO/dialogue + music (auto-ducked) + SFX.

File naming in --audio-dir (anything missing is reported, not fatal):
  <shot_id>_vo.wav            dialogue / voice-over for that shot, placed at shot start + --vo-offset, or after the
                              incoming transition when that is longer (start + transition + 0.05 s), so a line never
                              plays under a crossfade into the shot before it
  <shot_id>_sfx1.wav, _sfx2…  one file per entry of the shot's "sfx" list, placed at start + at_s
Music: --music file.wav (looped/trimmed to the runtime, faded in/out, ducked under speech).

Chain: VO = high-pass 80 Hz -> light afftdn denoise -> gentle compressor.
       Music = fade -> volume --music-db -> ducked by exactly --duck-db (default 12 dB) wherever someone speaks:
       the speech spans are found in the voice files (silencedetect), and a smooth gain envelope (attack
       --duck-attack, release --duck-release) is multiplied in, so the depth is what you ask for at any voice
       level. --duck-mode sidechain keeps the older compressor ducking (--duck-ratio).
       Sum = amix(normalize=0) -> alimiter. Output 48 kHz stereo WAV (then run loudnorm_2pass.py).

One long narration instead of per-shot files: --narration audio/narration.wav [--narration-at 0.5]
(the shot list and timeline are then optional; the mix lasts the narration plus a short tail).
Loudness in the same step: --platform tiktok|youtube|... or --preset social|podcast|ebu_r128|... runs
loudnorm_2pass.py on the mix (two-pass, verified) so the WAV is already at the platform target.

Usage: mix_audio.py --shotlist sl.json --timeline edit/rough.mp4.timeline.json --audio-dir audio \
         --music audio/music/M1.wav --out audio/mix.wav [--stems audio/stems] [--no-denoise] [--platform tiktok]
       mix_audio.py --narration audio/narration.wav --music audio/music/M1.wav --out audio/mix.wav --preset social
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import subprocess
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import all_shots, die, duration_of, load_json, need, run  # noqa: E402


def speech_spans(path: Path, offset: float, floor_db: float = -40.0, min_gap: float = 0.35) -> list[tuple[float, float]]:
    """Where someone is speaking in a voice file (seconds on the mix timeline), from ffmpeg's silencedetect."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",  # nosec B603 - fixed args, no shell
                        f"silencedetect=n={floor_db}dB:d={min_gap}", "-f", "null", "-"], capture_output=True, text=True)
    dur = duration_of(path)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    spans, t = [], 0.0
    for k, s0 in enumerate(starts):
        if s0 > t + 0.02:
            spans.append((t, s0))
        t = ends[k] if k < len(ends) else dur
    if t < dur - 0.02:
        spans.append((t, dur))
    return [(max(0.0, a + offset), b + offset) for a, b in spans if b - a > 0.05]


def vo_lead(incoming_s: float, vo_offset: float = 0.15) -> float:
    """Where a shot's voice starts, after the shot starts: past the incoming transition (Storyboard uses the same rule)."""
    return round(max(vo_offset, incoming_s + 0.05 if incoming_s > 0 else 0.0), 3)


def merge(spans: list[tuple[float, float]], hold: float) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted(spans):
        if out and a - out[-1][1] <= hold:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def envelope(spans: list[tuple[float, float]], total: float, depth_db: float, attack: float, release: float,
             rate: int = 1000) -> list[float]:
    """Music gain per 1 ms: 1.0 in the clear, 10^(-depth/20) under speech, with smooth ramps either side."""
    n = int(total * rate) + 1
    duck = [0.0] * n
    for a, b in spans:
        lo, hi = max(0, int((a - attack) * rate)), min(n, int((b + release) * rate) + 1)
        for i in range(lo, hi):
            t = i / rate
            x = 1.0 if a <= t <= b else ((t - (a - attack)) / attack if t < a else ((b + release) - t) / release)
            x = max(0.0, min(1.0, x))
            x = x * x * (3 - 2 * x)  # smoothstep: no clicks at the corners
            if x > duck[i]:
                duck[i] = x
    floor = 10 ** (-depth_db / 20)
    return [1.0 - (1.0 - floor) * d for d in duck]


def write_env(path: Path, gains: list[float], rate: int = 1000) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(gains)}h", *(int(round(g * 32767)) for g in gains)))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shotlist")
    ap.add_argument("--timeline")
    ap.add_argument("--audio-dir")
    ap.add_argument("--narration", help="one voice-over file for the whole piece (instead of per-shot files)")
    ap.add_argument("--narration-at", type=float, default=0.5, help="where the narration starts (s)")
    ap.add_argument("--tail", type=float, default=1.5, help="narration-only mix: music after the last word (s)")
    ap.add_argument("--platform", help="normalise the mix to this platform's loudness (presets.py list)")
    ap.add_argument("--preset", help="normalise the mix to this loudness preset (social, podcast, ebu_r128 ...)")
    ap.add_argument("--music")
    ap.add_argument("--out", required=True)
    ap.add_argument("--stems", help="folder to also write vo.wav / music_ducked.wav / sfx.wav stems")
    ap.add_argument("--vo-offset", type=float, default=0.15)
    ap.add_argument("--music-db", type=float, default=-16.0, help="music bed level before ducking")
    ap.add_argument("--duck-db", type=float, default=12.0, help="how far the music dips under speech, in dB (0-30)")
    ap.add_argument("--duck-attack", type=float, default=0.12, help="seconds the music takes to dip before speech")
    ap.add_argument("--duck-release", type=float, default=0.45, help="seconds the music takes to come back after speech")
    ap.add_argument("--duck-mode", choices=["envelope", "sidechain"], default="envelope")
    ap.add_argument("--duck-ratio", type=float, default=10.0, help="sidechain mode only: ratio (higher = deeper ducking)")
    ap.add_argument("--no-denoise", action="store_true")
    a = ap.parse_args()
    need("ffmpeg")
    if not 0 <= a.duck_db <= 30:
        die("--duck-db: 0 to 30")
    if not (0.01 <= a.duck_attack <= 2 and 0.01 <= a.duck_release <= 4):
        die("--duck-attack 0.01-2 s, --duck-release 0.01-4 s")
    if a.platform and a.preset:
        die("give --platform or --preset, not both")
    if not a.narration and not (a.shotlist and a.timeline and a.audio_dir):
        die("give --shotlist, --timeline and --audio-dir (per-shot audio), or --narration (one voice-over file)")

    vo, sfx, missing = [], [], []
    if a.shotlist and a.timeline:
        sl, tl = load_json(Path(a.shotlist)), load_json(Path(a.timeline))
        start = {t["shot_id"]: t["start"] for t in tl}
        # the incoming transition of each shot (the previous shot's transition_out, as actually cut)
        incoming = {t["shot_id"]: float((tl[i - 1].get("transition_out") or {}).get("duration_s") or 0) if i else 0.0
                    for i, t in enumerate(tl)}
        total = tl[-1]["end"]
        shots = all_shots(sl)
    else:
        start, shots, total, incoming = {}, [], 0.0, {}
    if a.narration:
        need("ffprobe")
        nd = duration_of(Path(a.narration))
        vo.append((Path(a.narration), max(0.0, a.narration_at)))
        total = max(total, max(0.0, a.narration_at) + nd + max(0.0, a.tail))
    adir = Path(a.audio_dir) if a.audio_dir else Path(".")

    for sh in shots:
        sid = sh["shot_id"]
        if sh.get("vo") or sh.get("dialogue"):
            f = adir / f"{sid}_vo.wav"
            lead = vo_lead(incoming.get(sid, 0.0), a.vo_offset)
            (vo.append((f, start[sid] + lead)) if f.exists() else missing.append(str(f)))
        for n, fx in enumerate(sh.get("sfx", []), start=1):
            f = adir / f"{sid}_sfx{n}.wav"
            (sfx.append((f, start[sid] + fx["at_s"], fx.get("gain_db", 0.0))) if f.exists() else missing.append(str(f)))
    if not (vo or sfx or a.music):
        die("nothing to mix: no VO, SFX or music files found")

    inputs: list = []
    fc: list[str] = []
    fmt = "aformat=sample_rates=48000:channel_layouts=stereo"
    idx = 0
    vo_labels, sfx_labels = [], []
    for f, t in vo:
        inputs += ["-i", f]
        clean = "highpass=f=80," + ("" if a.no_denoise else "afftdn=nr=10:nf=-45,") + "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=150"
        fc.append(f"[{idx}:a]{fmt},{clean},adelay={int(t*1000)}:all=1[vo{idx}]")
        vo_labels.append(f"[vo{idx}]"); idx += 1
    for f, t, g in sfx:
        inputs += ["-i", f]
        fc.append(f"[{idx}:a]{fmt},volume={g}dB,adelay={int(t*1000)}:all=1[sx{idx}]")
        sfx_labels.append(f"[sx{idx}]"); idx += 1

    mix_in: list[str] = []
    duck_info: dict = {}
    if vo_labels:
        fc.append(f"{''.join(vo_labels)}amix=inputs={len(vo_labels)}:normalize=0:duration=longest,apad=whole_dur={total:.3f}[vobus]")  # pad: sidechain must last as long as the music
        outs = ["[vomix]"] + (["[vosc]"] if a.music else []) + (["[vostem]"] if a.stems else [])
        fc.append(f"[vobus]asplit={len(outs)}{''.join(outs)}" if len(outs) > 1 else "[vobus]anull[vomix]")
        mix_in.append("[vomix]")
    if sfx_labels:
        fc.append(f"{''.join(sfx_labels)}amix=inputs={len(sfx_labels)}:normalize=0:duration=longest[sfxraw]")
        fc.append("[sfxraw]asplit=2[sfxbus][sfxstem]" if a.stems else "[sfxraw]anull[sfxbus]")
        mix_in.append("[sfxbus]")
    if a.music:
        inputs += ["-stream_loop", "-1", "-i", a.music]
        fade = min(1.5, total / 4)
        mus = (f"[{idx}:a]{fmt},atrim=0:{total:.3f},asetpts=PTS-STARTPTS,afade=t=in:d={fade:.2f},"
               f"afade=t=out:st={max(total-fade,0):.2f}:d={fade:.2f},volume={a.music_db}dB")
        if vo_labels and a.duck_mode == "sidechain":
            fc.append(mus + "[mraw]")
            fc.append(f"[mraw][vosc]sidechaincompress=threshold=0.02:ratio={a.duck_ratio}:attack=20:release=400:makeup=1[mduckraw]")
        elif vo_labels and a.duck_db > 0:
            need("ffprobe")
            spans = merge([sp for f, t in vo for sp in speech_spans(Path(f), t)], a.duck_attack + a.duck_release)
            env_file = Path(a.out).with_name(Path(a.out).stem + ".duck.wav")
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            write_env(env_file, envelope(spans, total, a.duck_db, a.duck_attack, a.duck_release))
            duck_info = {"mode": "envelope", "depth_db": a.duck_db, "attack_s": a.duck_attack, "release_s": a.duck_release,
                         "speech_spans": [[round(x, 3), round(y, 3)] for x, y in spans]}
            inputs += ["-i", env_file]
            fc.append(mus + "[mraw]")
            fc.append(f"[{idx + 1}:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{total:.3f}[menv]")
            fc.append("[mraw][menv]amultiply[mduckraw]")
            fc.append("[vosc]anullsink")
        else:
            fc.append(mus + "[mduckraw]")
            if vo_labels:
                fc.append("[vosc]anullsink")
        fc.append("[mduckraw]asplit=2[mduck][mstem]" if a.stems else "[mduckraw]anull[mduck]")
        mix_in.append("[mduck]")
    fc.append(f"{''.join(mix_in)}amix=inputs={len(mix_in)}:normalize=0:duration=longest,alimiter=limit=0.89,"
              f"atrim=0:{total:.3f},{fmt}[out]")

    final = Path(a.out); final.parent.mkdir(parents=True, exist_ok=True)
    out = final.with_name(final.stem + ".premix.wav") if (a.platform or a.preset) else final
    maps = ["-map", "[out]", "-c:a", "pcm_s24le", out]
    if a.stems:
        sd = Path(a.stems); sd.mkdir(parents=True, exist_ok=True)
        for name, lab in (("vo", "[vostem]"), ("sfx", "[sfxstem]"), ("music_ducked", "[mstem]")):
            if any(lab in x for x in fc):
                maps += ["-map", lab, "-c:a", "pcm_s24le", sd / f"{name}.wav"]
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(fc), *maps])
    if duck_info:
        Path(str(final) + ".ducking.json").write_text(json.dumps(duck_info, indent=1), encoding="utf-8")
        Path(a.out).with_name(Path(a.out).stem + ".duck.wav").unlink(missing_ok=True)
    if out != final:  # loudness in the same step: the two-pass, verified normaliser on the mix
        sel = ["--platform", a.platform] if a.platform else ["--preset", a.preset]
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("loudnorm_2pass.py")), str(out), str(final), *sel],  # nosec B603 - sibling script, no shell
                           capture_output=True, text=True)
        out.unlink(missing_ok=True)
        if r.returncode != 0:
            die("loudness step failed:\n" + (r.stderr or r.stdout)[-800:], 1)
        print(r.stdout.strip())
    ducked = ("%g dB" % a.duck_db if a.duck_mode == "envelope" else "sidechain") if (vo and a.music) else "no"
    print(f"OK {final}  ({len(vo)} VO, {len(sfx)} SFX, music={'yes' if a.music else 'no'}, ducked={ducked}, "
          f"{total:.1f}s{', ' + (a.platform or a.preset) + ' loudness' if (a.platform or a.preset) else ''})")
    if missing:
        print("missing audio files (skipped):\n  " + "\n  ".join(missing), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
