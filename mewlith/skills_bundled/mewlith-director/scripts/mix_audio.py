#!/usr/bin/env python3
"""Build the full audio mix from the timeline: VO/dialogue + music (auto-ducked) + SFX.

File naming in --audio-dir (anything missing is reported, not fatal):
  <shot_id>_vo.wav            dialogue / voice-over for that shot (placed at shot start + --vo-offset)
  <shot_id>_sfx1.wav, _sfx2…  one file per entry of the shot's "sfx" list, placed at start + at_s
Music: --music file.wav (looped/trimmed to the runtime, faded in/out, ducked under speech).

Chain: VO = high-pass 80 Hz -> light afftdn denoise -> gentle compressor.
       Music = fade -> volume --music-db -> sidechain-compressed by the VO bus (speech stays on top).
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
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import all_shots, die, duration_of, load_json, need, run  # noqa: E402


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
    ap.add_argument("--duck-ratio", type=float, default=10.0, help="sidechain ratio (higher = deeper ducking)")
    ap.add_argument("--no-denoise", action="store_true")
    a = ap.parse_args()
    need("ffmpeg")
    if a.platform and a.preset:
        die("give --platform or --preset, not both")
    if not a.narration and not (a.shotlist and a.timeline and a.audio_dir):
        die("give --shotlist, --timeline and --audio-dir (per-shot audio), or --narration (one voice-over file)")

    vo, sfx, missing = [], [], []
    if a.shotlist and a.timeline:
        sl, tl = load_json(Path(a.shotlist)), load_json(Path(a.timeline))
        start = {t["shot_id"]: t["start"] for t in tl}
        total = tl[-1]["end"]
        shots = all_shots(sl)
    else:
        start, shots, total = {}, [], 0.0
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
            (vo.append((f, start[sid] + a.vo_offset)) if f.exists() else missing.append(str(f)))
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
        if vo_labels:
            fc.append(mus + "[mraw]")
            fc.append(f"[mraw][vosc]sidechaincompress=threshold=0.02:ratio={a.duck_ratio}:attack=20:release=400:makeup=1[mduckraw]")
        else:
            fc.append(mus + "[mduckraw]")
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
    if out != final:  # loudness in the same step: the two-pass, verified normaliser on the mix
        sel = ["--platform", a.platform] if a.platform else ["--preset", a.preset]
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("loudnorm_2pass.py")), str(out), str(final), *sel],  # nosec B603 - sibling script, no shell
                           capture_output=True, text=True)
        out.unlink(missing_ok=True)
        if r.returncode != 0:
            die("loudness step failed:\n" + (r.stderr or r.stdout)[-800:], 1)
        print(r.stdout.strip())
    print(f"OK {final}  ({len(vo)} VO, {len(sfx)} SFX, music={'yes' if a.music else 'no'}, ducked={'yes' if (vo and a.music) else 'no'}, "
          f"{total:.1f}s{', ' + (a.platform or a.preset) + ' loudness' if (a.platform or a.preset) else ''})")
    if missing:
        print("missing audio files (skipped):\n  " + "\n  ".join(missing), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
