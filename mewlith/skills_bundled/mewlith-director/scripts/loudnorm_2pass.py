#!/usr/bin/env python3
"""Two-pass EBU R128 loudness normalisation (ffmpeg loudnorm, linear mode) with verification.

Pass 1 measures; pass 2 applies the measured values with linear=true (no pumping, true-peak safe);
a final measurement is printed so the result is proven, not assumed.
Presets come from ../data/presets.json (see presets.py list): social -14 (default), podcast -16,
ebu_r128 -23 (alias broadcast), atsc_a85 -24, arib_tr_b32 -24. --platform <id> (youtube, tiktok, bilibili,
broadcast_eu, ...) picks the platform's preset. Only the broadcast presets are official standards.

Usage: loudnorm_2pass.py in.(wav|mp3|mp4|mov) out.(wav|mp4|m4a) [--preset <name> | --platform <id>]
       [--lufs -14 --tp -1 --lra 11]
Video input: the video stream is copied untouched, audio is re-encoded to AAC 192k/48 kHz.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import die, need, run  # noqa: E402
import presets  # noqa: E402


def measure(path: Path, i: float, tp: float, lra: float, extra: str = "") -> dict:
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af",
             f"loudnorm=I={i}:TP={tp}:LRA={lra}:print_format=json{extra}", "-f", "null", "-"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    if not m:
        die("could not parse loudnorm output:\n" + r.stderr[-400:])
    return json.loads(m.group(0))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src"); ap.add_argument("dst")
    ap.add_argument("--preset", default="social", help="loudness preset (presets.py list)")
    ap.add_argument("--platform", help="platform id; uses that platform's loudness preset")
    ap.add_argument("--lufs", type=float); ap.add_argument("--tp", type=float); ap.add_argument("--lra", type=float)
    a = ap.parse_args()
    need("ffmpeg")
    try:
        name = presets.platform(a.platform)["loudness"] if a.platform else a.preset
        i, tp, lra = presets.loudness(name)
    except KeyError as e:
        die(str(e.args[0]))
        raise
    i = a.lufs if a.lufs is not None else i
    tp = a.tp if a.tp is not None else tp
    lra = a.lra if a.lra is not None else lra
    src, dst = Path(a.src), Path(a.dst)

    m1 = measure(src, i, tp, lra)
    print(f"pass 1: input {m1['input_i']} LUFS, true peak {m1['input_tp']} dBTP, LRA {m1['input_lra']}")
    if m1["input_i"] in ("-inf", "inf"):
        die("input is silent; nothing to normalise")
    work_src = src
    is_video = bool(re.search(r"Video:", run(["ffmpeg", "-hide_banner", "-i", src], check=False).stderr))
    # AAC encoding adds a few tenths of a dB of inter-sample overshoot, so lossy outputs aim a little lower.
    margin = 0.0 if (dst.suffix.lower() == ".wav" and not is_video) else 0.5
    tp_aim = tp - margin

    def short_of_headroom(m):  # dB the true peak would overshoot the ceiling after the linear gain needed
        return float(m["input_tp"]) + (i - float(m["input_i"])) - tp_aim
    if short_of_headroom(m1) > 0.2:
        # Linear gain alone would clip, ffmpeg would silently drop to dynamic mode and land off target.
        # Tame the peaks first: gentle compressor, then a limiter whose ceiling is set from the measured headroom.
        print("peaks too high for a linear gain: pre-compressing + limiting ...")
        tmp = dst.with_suffix(".precomp.wav")
        chain = "acompressor=threshold=-24dB:ratio=3:attack=8:release=120:makeup=3"
        run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-af", chain, "-c:a", "pcm_s24le", tmp])
        m1 = measure(tmp, i, tp, lra)
        ceiling_db = None
        for _ in range(6):
            over = short_of_headroom(m1)
            if over <= 0.2:
                break
            # The limiter works on sample peaks and true (inter-sample) peaks land a little above its
            # ceiling, so lower the ONE limiter's ceiling step by step instead of stacking limiters.
            ceiling_db = (float(m1["input_tp"]) if ceiling_db is None else ceiling_db) - over - 0.3
            limited = chain + f",alimiter=limit={10 ** (ceiling_db / 20):.4f}:level=disabled:attack=3:release=60"
            run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vn", "-af", limited, "-c:a", "pcm_s24le", tmp])
            m1 = measure(tmp, i, tp, lra)
        work_src = tmp
        print(f"pass 1 (after pre-processing): input {m1['input_i']} LUFS, true peak {m1['input_tp']} dBTP, LRA {m1['input_lra']}")
    # ffmpeg only keeps linear mode when the measured LRA fits the target LRA; otherwise it silently switches to
    # dynamic mode and can land more than 1 LU off target (narration over ducked music easily measures LRA > 11).
    # Loudness range is not what a platform normalises, so widen the LRA to fit (ffmpeg accepts up to 20).
    lra2 = min(20.0, max(lra, float(m1["input_lra"]) + 0.5))
    flt = (f"loudnorm=I={i}:TP={tp_aim}:LRA={lra2}:measured_I={m1['input_i']}:measured_TP={m1['input_tp']}:"
           f"measured_LRA={m1['input_lra']}:measured_thresh={m1['input_thresh']}:offset={m1['target_offset']}:linear=true")
    audio_in = work_src
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", src]
    if is_video and work_src != src:
        cmd += ["-i", work_src, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", flt + ",aresample=48000", "-c:a", "aac", "-b:a", "192k"]
    elif is_video:
        cmd += ["-map", "0:v", "-map", "0:a", "-c:v", "copy", "-af", flt + ",aresample=48000", "-c:a", "aac", "-b:a", "192k"]
    elif dst.suffix.lower() == ".wav":
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", work_src, "-af", flt, "-ar", "48000", "-c:a", "pcm_s24le"]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", work_src, "-af", flt + ",aresample=48000", "-c:a", "aac", "-b:a", "192k"]
    run(cmd + [dst])
    if work_src != src:
        work_src.unlink(missing_ok=True)
    m2 = measure(dst, i, tp, lra)
    ok = abs(float(m2["input_i"]) - i) <= 1.0 and float(m2["input_tp"]) <= tp + 0.3
    print(f"result: {m2['input_i']} LUFS, true peak {m2['input_tp']} dBTP  (target {i} LUFS / {tp} dBTP) -> {'PASS' if ok else 'CHECK'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
