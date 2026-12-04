#!/usr/bin/env python3
"""Automated QC for a rendered video. Catches the mechanical problems; the AI-specific visual ones
(identity drift, hands, text artefacts, lip-sync) still need eyes - a contact sheet is produced for that.

Checks (PASS / WARN / FAIL):
  container   video+audio present, H.264 yuv420p, size matches the shot list aspect, fps, duration vs plan
  black       black frames inside the video (not the first/last 0.3 s)             FAIL if > 0.3 s
  freeze      frozen picture                                                      FAIL if > 1.5 s, WARN if > 0.8 s
  silence     dead air (audio below -45 dB)                                       WARN if > 0.6 s
  loudness    integrated LUFS and true peak vs target (default -14 LUFS / -1 dBTP) FAIL if off by > 1 LU / peak > -0.7
  flicker     frame-to-frame brightness jumps away from planned cuts/transitions  WARN if >= 3 events
  captions    with --captions: cues inside the video, no overlaps, on screen >= 0.7 s, <= 2 lines,
              reading speed (<= 20 characters/s, <= 10 for CJK/Thai)               FAIL outside/overlap, WARN others
Writes <video>.qc.json and <video>.qc.md, and with --contact-sheet a PNG with one frame per shot.

Usage: qc_check.py final.mp4 --shotlist shotlist.json [--timeline final.mp4.timeline.json] [--lufs -14 | --platform tiktok]
                   [--captions captions/Project.srt] [--contact-sheet]
Exit: 0 no FAIL, 1 at least one FAIL.
"""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ASPECTS, all_shots, die, ffprobe_json, load_json, need, run, timeline, total_duration  # noqa: E402
import _scripts  # noqa: E402

AI_MANUAL = [
    "Identity: same face/hair/wardrobe for each character across ALL shots (compare the contact sheet side by side)",
    "Hands and fingers: count them on every close-up; no melting objects or extra limbs",
    "Text in frame: no garbled signs/labels (AI cannot spell reliably) - replace with real text overlays",
    "Flicker/morphing: scrub each AI shot at 0.25x; textures/backgrounds must not crawl or change identity",
    "Lip-sync: mouth shapes match the dialogue; if not, cut away or use a reaction/over-shoulder shot",
    "Physics: gravity, reflections, shadows direction consistent; no objects appearing/vanishing",
    "Faces of real people: none unless the user supplied consented photos; no logos/trademarks from the model",
    "Audio: no robotic clicks/breaths at TTS joins; cloned voice (if any) has consent log entry + disclosed in credits",
    "Captions: complex-script shaping and right-to-left order correct in the grab (Arabic/Urdu/Hebrew joins and direction, Indic conjuncts, Thai marks, CJK line breaks); religious text exactly as the person supplied it",
    "Brand: the person's own mark (if they configured one) is present and clear of platform UI; end card / call to action if wanted; CREDITS.md complete",
    "Disclosure: AI-generated media is labelled (CREDITS.md, file metadata via ai_label.py, and an on-screen label where the audience or platform expects one: realistic people, synthetic voices, China-bound platforms)",
]



def _rate(text: str) -> float:
    """ffprobe frame rate such as '30000/1001' or '25' (never eval'd)."""
    try:
        f = Fraction(str(text).strip())
    except (ValueError, ZeroDivisionError):
        return 0.0
    return float(f)

def parse_cue_times(text: str) -> list[tuple[float, float, str]]:
    """(start s, end s, text) for every cue of an .srt or .vtt file."""
    out = []
    pat = re.compile(r"(?:(\d+):)?(\d\d):(\d\d)[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d\d):(\d\d)[.,](\d{3})")
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").lstrip("\ufeff").strip()):
        lines = [l for l in block.split("\n") if l.strip()]
        for i, l in enumerate(lines):
            m = pat.search(l)
            if m:
                g = [int(x) if x else 0 for x in m.groups()]
                t0 = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
                t1 = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
                out.append((t0, t1, "\n".join(lines[i + 1:])))
                break
    return out


def caption_checks(cues: list[tuple[float, float, str]], dur: float) -> tuple[str, str]:
    if not cues:
        return "WARN", "no caption cues in the file"
    problems, warns = [], []
    for k, (t0, t1, txt) in enumerate(cues, start=1):
        if t1 <= t0:
            problems.append(f"#{k} ends before it starts")
        if t0 > dur + 0.05 or t1 > dur + 0.5:
            problems.append(f"#{k} runs past the video end ({t1:.2f}s > {dur:.2f}s)")
        if k < len(cues) and cues[k][0] < t1 - 0.01:
            problems.append(f"#{k} overlaps #{k + 1}")
        flat = txt.replace("\n", " ").strip()
        if not flat:
            warns.append(f"#{k} is empty"); continue
        if t1 - t0 < 0.7:
            warns.append(f"#{k} on screen {t1 - t0:.2f}s (< 0.7 s)")
        if txt.count("\n") >= 2:
            warns.append(f"#{k} has {txt.count(chr(10)) + 1} lines (keep to 2)")
        scripts = _scripts.detect(flat)
        main = max(scripts, key=scripts.get) if scripts else "latin"
        cap = 10 if _scripts.SCRIPTS.get(main, {}).get("nospace") else 20
        cps = len(flat.replace(" ", "")) / max(0.01, t1 - t0)
        if cps > cap:
            warns.append(f"#{k} reads at {cps:.0f} characters/s (> {cap})")
    level = "FAIL" if problems else "WARN" if warns else "PASS"
    detail = f"{len(cues)} cue(s)" + ("; " + "; ".join((problems + warns)[:8]) if problems or warns else ", timing and reading speed fine")
    return level, detail


def parse_intervals(stderr: str, start_key: str, end_key: str) -> list[tuple[float, float]]:
    starts = [float(x) for x in re.findall(start_key + r"[:=]\s*([\d.]+)", stderr)]
    ends = [float(x) for x in re.findall(end_key + r"[:=]\s*([\d.]+)", stderr)]
    out = []
    for i, s in enumerate(starts):
        out.append((s, ends[i] if i < len(ends) else float("inf")))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video"); ap.add_argument("--shotlist"); ap.add_argument("--timeline")
    ap.add_argument("--lufs", type=float, default=-14.0); ap.add_argument("--tp", type=float, default=-1.0)
    ap.add_argument("--contact-sheet", action="store_true")
    ap.add_argument("--captions", help=".srt/.vtt to check against the video (timing, overlaps, reading speed)")
    ap.add_argument("--platform", help="take the loudness target from this platform preset (presets.py list)")
    a = ap.parse_args()
    need("ffmpeg"); need("ffprobe")
    if a.platform:
        import presets
        try:
            pv = presets.platform(a.platform)["loudness_values"]
        except KeyError as e:
            die(str(e.args[0]))
            raise
        a.lufs, a.tp = float(pv["lufs"]), float(pv["tp"])
    v = Path(a.video)
    results: list[dict] = []

    def add(name, level, detail):
        results.append({"check": name, "level": level, "detail": detail})

    pj = ffprobe_json(v)
    vs = [s for s in pj["streams"] if s["codec_type"] == "video"]
    au = [s for s in pj["streams"] if s["codec_type"] == "audio"]
    dur = float(pj["format"]["duration"])
    sl = load_json(Path(a.shotlist)) if a.shotlist else None
    if not vs: add("container", "FAIL", "no video stream")
    else:
        s = vs[0]; w, h = int(s["width"]), int(s["height"])
        fr = _rate(s.get("r_frame_rate", "0"))
        msgs, level = [f"{w}x{h} {s['codec_name']} {s.get('pix_fmt')} {fr:.2f}fps {dur:.2f}s"], "PASS"
        if s["codec_name"] != "h264" or s.get("pix_fmt") != "yuv420p":
            level = "WARN"; msgs.append("not H.264/yuv420p (some platforms re-encode or reject)")
        if sl:
            ew, eh = ASPECTS[sl["aspect"]]
            if (w, h) != (ew, eh): level = "FAIL"; msgs.append(f"size should be {ew}x{eh} for {sl['aspect']}")
            if abs(fr - sl["fps"]) > 0.05: level = "FAIL"; msgs.append(f"fps should be {sl['fps']}")
            exp = total_duration(sl)
            if abs(dur - exp) > 0.5: level = "FAIL"; msgs.append(f"duration differs from plan ({exp:.2f}s)")
        if not au: level = "FAIL"; msgs.append("no audio stream")
        add("container", level, "; ".join(msgs))

    # black frames (ignore first/last 0.3 s: intentional fades)
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", v, "-vf", "blackdetect=d=0.1:pic_th=0.98:pix_th=0.10", "-an", "-f", "null", "-"])
    blk = [(s_, min(e_, dur)) for s_, e_ in parse_intervals(r.stderr, "black_start", "black_end")]
    bad = [(s_, e_) for s_, e_ in blk if e_ - s_ > 0.3 and s_ > 0.3 and e_ < dur - 0.3]
    add("black", "FAIL" if bad else "PASS", f"{len(bad)} mid-video black span(s) > 0.3 s: " + ", ".join(f"{s_:.2f}-{e_:.2f}s" for s_, e_ in bad) if bad else "none")

    # freeze
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", v, "-vf", "freezedetect=n=-60dB:d=0.8", "-an", "-f", "null", "-"])
    fz = list(zip([float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)],
                  [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)] + [dur] * 9))
    # frozen picture is expected on 'graphics' shots (end cards, titles); everywhere else it means a dead AI/footage clip
    src_of: list[tuple[float, float, str]] = []
    if sl and (a.timeline or Path(str(v) + ".timeline.json").exists()):
        tl0 = load_json(Path(a.timeline or str(v) + ".timeline.json"))
        kinds = {sh["shot_id"]: sh["source"] for sc in sl["scenes"] for sh in sc["shots"]}
        src_of = [(t["start"], t["end"], kinds.get(t["shot_id"], "generate")) for t in tl0]
    def graphic(s_, e_):
        return any(k == "graphics" and s_ >= lo - 0.2 and e_ <= hi + 0.2 for lo, hi, k in src_of)
    real_fz = [(s_, e_) for s_, e_ in fz if not graphic(s_, e_)]
    worst = max([e_ - s_ for s_, e_ in real_fz], default=0)
    add("freeze", "FAIL" if worst > 1.5 else "WARN" if real_fz else "PASS",
        "none" if not real_fz else ", ".join(f"{s_:.2f}-{e_:.2f}s" for s_, e_ in real_fz) + (f" (+{len(fz)-len(real_fz)} on graphics shots, ignored)" if len(fz) != len(real_fz) else ""))

    # silence / dead air
    if au:
        r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", v, "-vn", "-af", "silencedetect=noise=-45dB:d=0.6", "-f", "null", "-"])
        sil = list(zip([float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr)],
                       [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)] + [dur] * 9))
        add("silence", "WARN" if sil else "PASS", "none" if not sil else "dead air: " + ", ".join(f"{s_:.2f}-{e_:.2f}s" for s_, e_ in sil))
        # loudness
        r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", v, "-vn", "-af", f"loudnorm=I={a.lufs}:TP={a.tp}:print_format=json", "-f", "null", "-"])
        m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
        if m:
            d = json.loads(m.group(0)); i, tp = float(d["input_i"]), float(d["input_tp"])
            lvl = "FAIL" if (abs(i - a.lufs) > 1.0 or tp > a.tp + 0.3) else "PASS"
            add("loudness", lvl, f"{i:.1f} LUFS, true peak {tp:.1f} dBTP (target {a.lufs} / {a.tp})")

    # flicker: brightness jump between consecutive frames, ignoring planned cut/transition windows
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", v, "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-an", "-f", "null", "-"])
    ys = [(float(t), float(y)) for t, y in re.findall(r"pts_time:([\d.]+)\s*\n?lavfi\.signalstats\.YAVG=([\d.]+)", r.stdout)]
    cut_times: list[float] = []
    if a.timeline or (sl and Path(str(v) + ".timeline.json").exists()):
        tl = load_json(Path(a.timeline or str(v) + ".timeline.json"))
        for t in tl:
            cut_times += [t["start"], t["end"]]
        win = [(t["end"] - t["transition_out"].get("duration_s", 0) - 0.1, t["end"] + 0.1) for t in tl]
    else:
        win = []
    diffs = [(ys[k][0], abs(ys[k][1] - ys[k - 1][1])) for k in range(1, len(ys))]
    med = statistics.median([d for _, d in diffs]) if diffs else 0
    thr = max(12.0, med * 8)
    ev = [t for t, d in diffs if d > thr and not any(abs(t - c) < 0.1 for c in cut_times) and not any(lo <= t <= hi for lo, hi in win)]
    add("flicker", "WARN" if len(ev) >= 3 else "PASS", f"{len(ev)} unplanned brightness jump(s) > {thr:.0f} levels" + (": " + ", ".join(f"{t:.2f}s" for t in ev[:8]) if ev else ""))

    if a.contact_sheet and sl:
        try:
            from PIL import Image
            tl = timeline(sl); frames = []
            sd = Path(str(v) + ".sheet"); sd.mkdir(exist_ok=True)
            for t in tl:
                mid = (t["start"] + t["end"]) / 2; fp = sd / f"{t['shot_id']}.png"
                run(["ffmpeg", "-y", "-v", "error", "-ss", f"{mid:.3f}", "-i", v, "-frames:v", "1", "-vf", "scale=-2:360", fp])
                frames.append(Image.open(fp))
            cols = min(6, len(frames)); rows = -(-len(frames) // cols)
            cw, ch = max(f.width for f in frames), max(f.height for f in frames)
            sheet = Image.new("RGB", (cols * cw, rows * ch), (20, 20, 20))
            for k, f in enumerate(frames): sheet.paste(f, ((k % cols) * cw, (k // cols) * ch))
            sp = Path(str(v) + ".contact.png"); sheet.save(sp)
            add("contact-sheet", "PASS", f"{sp} - check identity drift / hands / text by eye")
        except ImportError:
            add("contact-sheet", "WARN", "Pillow not installed; pip install pillow")

    if a.captions:
        try:
            cue_text = Path(a.captions).read_text(encoding="utf-8")
        except OSError as e:
            die(f"cannot read captions {a.captions}: {e}")
            raise
        add("captions", *caption_checks(parse_cue_times(cue_text), dur))

    if sl:  # provenance: imported assets that are not cleared for commercial use (from import_asset.py)
        flagged = [(sh["shot_id"], x["provider"]) for sh in all_shots(sl)
                   for x in sh.get("assets", []) if x.get("commercial_cleared") == "no"]
        add("provenance", "WARN" if flagged else "PASS",
            ("not cleared for commercial use: " + ", ".join(f"{s_} ({p_})" for s_, p_ in flagged) + " - fine for personal use; replace or upgrade the plan for commercial work") if flagged
            else "no imported asset is flagged as non-commercial")
    fails = [x for x in results if x["level"] == "FAIL"]
    Path(str(v) + ".qc.json").write_text(json.dumps({"results": results, "manual": AI_MANUAL}, indent=2), encoding="utf-8")
    md = ["# QC report", ""] + [f"- **{x['level']}** {x['check']}: {x['detail']}" for x in results] + ["", "## Manual AI checks (tick each)", ""] + [f"- [ ] {m}" for m in AI_MANUAL]
    Path(str(v) + ".qc.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    for x in results: print(f"{x['level']:5s} {x['check']:12s} {x['detail']}")
    print(f"\n{'FAILED' if fails else 'automated checks passed'} - manual AI checklist: {v}.qc.md")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
