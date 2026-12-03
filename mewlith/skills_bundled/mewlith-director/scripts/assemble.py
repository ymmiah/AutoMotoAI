#!/usr/bin/env python3
"""Assemble finished shots into one video, following the shot list.

1. Each shot clip (<clips-dir>/<shot_id>.mp4|mov|mkv|webm|png|jpg) is conformed to the target
   size / fps / audio format and trimmed (or last-frame padded) to its duration_s.
   Stills get a slow push-in (Ken Burns) so they are not dead frames.
2. Shots joined by a cut are concatenated losslessly (concat demuxer, -c copy). Shots joined by
   a transition are cross-faded with xfade/acrossfade.
3. Writes <out>.timeline.json (start/end of every shot - used by mix_audio.py and qc_check.py).

Usage: assemble.py shotlist.json --clips-dir gen/video --out edit/rough.mp4 [--audio mix.wav]
       [--crf 18] [--keep-work]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ASPECTS, XFADE, all_shots, die, duration_of, has_audio, load_json, need, run, timeline  # noqa: E402

VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp")


def find_clip(d: Path, shot_id: str) -> Path:
    for ext in VIDEO_EXT + IMG_EXT:
        p = d / f"{shot_id}{ext}"
        if p.exists():
            return p
    die(f"no clip for {shot_id} in {d} (looked for {shot_id}.mp4/.mov/.mkv/.webm/.png/.jpg)")
    raise SystemExit


def conform(src: Path, dst: Path, w: int, h: int, fps: int, dur: float, crf: int) -> None:
    is_img = src.suffix.lower() in IMG_EXT
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,"
          f"setsar=1,fps={fps}")
    if is_img:
        frames = max(1, round(dur * fps))
        # slow push-in on a stills: zoompan on a 2x upscaled frame to avoid shimmer
        vf = (f"scale={w*2}:{h*2}:force_original_aspect_ratio=decrease,pad={w*2}:{h*2}:(ow-iw)/2:(oh-ih)/2,"
              f"zoompan=z='min(zoom+0.0006,1.08)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={w}x{h}:fps={fps},setsar=1")
        cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", src]
    else:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", src]
        vf += f",tpad=stop_mode=clone:stop_duration={dur}"  # pad short clips with the last frame, then trim
    src_has_audio = (not is_img) and has_audio(src)
    if not src_has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    af = "aresample=48000,aformat=channel_layouts=stereo,apad"
    cmd += ["-filter_complex", f"[0:v]{vf}[v];[{0 if src_has_audio else 1}:a]{af}[a]",
            "-map", "[v]", "-map", "[a]", "-t", f"{dur}",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", dst]
    run(cmd)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shotlist")
    ap.add_argument("--clips-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--audio", help="final mixed audio (wav/m4a) to replace the clips' own audio")
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--keep-work", action="store_true")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")

    sl = load_json(Path(a.shotlist))
    w, h = ASPECTS[sl["aspect"]]
    fps = int(sl["fps"])
    shots = all_shots(sl)
    out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="assemble_", dir=out.parent))

    norm: list[Path] = []
    for sh in shots:
        dst = work / f"{sh['shot_id']}.mp4"
        conform(find_clip(Path(a.clips_dir), sh["shot_id"]), dst, w, h, fps, float(sh["duration_s"]), a.crf)
        norm.append(dst)
        print(f"  conformed {sh['shot_id']} ({sh['duration_s']}s)")

    # split into runs joined by cuts; transitions sit between runs
    runs: list[list[int]] = [[0]]
    trans: list[dict] = []
    for i in range(len(shots) - 1):
        tr = shots[i].get("transition_out", {"type": "cut", "duration_s": 0})
        if tr["type"] == "cut":
            runs[-1].append(i + 1)
        else:
            trans.append(tr); runs.append([i + 1])

    seg_files: list[Path] = []
    for n, idxs in enumerate(runs):
        seg = work / f"seg{n}.mp4"
        lst = work / f"seg{n}.txt"
        quoted = (norm[i].as_posix().replace("'", "'\\''") for i in idxs)  # concat-list quoting for names with '
        lst.write_text("".join(f"file '{q}'\n" for q in quoted), encoding="utf-8")
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", seg])
        seg_files.append(seg)

    joined = work / "joined.mp4"
    if len(seg_files) == 1:
        shutil.copy(seg_files[0], joined)
    else:
        cmd: list = ["ffmpeg", "-y", "-v", "error"]
        for s in seg_files:
            cmd += ["-i", s]
        durs = [duration_of(s) for s in seg_files]
        fc, vlast, alast, acc = [], "[0:v]", "[0:a]", durs[0]
        for k, tr in enumerate(trans, start=1):
            d = float(tr["duration_s"])
            off = acc - d
            vo, ao = f"[v{k}]", f"[a{k}]"
            fc.append(f"{vlast}[{k}:v]xfade=transition={XFADE[tr['type']]}:duration={d}:offset={off:.3f}{vo}")
            fc.append(f"{alast}[{k}:a]acrossfade=d={d}{ao}")
            vlast, alast = vo, ao
            acc = off + durs[k]
        cmd += ["-filter_complex", ";".join(fc), "-map", vlast, "-map", alast,
                "-c:v", "libx264", "-crf", str(a.crf), "-pix_fmt", "yuv420p", "-r", str(fps),
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", joined]
        run(cmd)

    if a.audio:
        run(["ffmpeg", "-y", "-v", "error", "-i", joined, "-i", a.audio, "-map", "0:v", "-map", "1:a",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", "-movflags", "+faststart", out])
    else:
        run(["ffmpeg", "-y", "-v", "error", "-i", joined, "-c", "copy", "-movflags", "+faststart", out])

    tl = timeline(sl)
    Path(str(out) + ".timeline.json").write_text(json.dumps(tl, indent=2), encoding="utf-8")
    real, expect = duration_of(out), tl[-1]["end"]
    print(f"OK {out}  length {real:.2f}s (shot list says {expect:.2f}s)")
    if abs(real - expect) > 0.25:
        print(f"WARNING: length differs from shot list by {real-expect:+.2f}s", file=sys.stderr)
    if not a.keep_work:
        shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
