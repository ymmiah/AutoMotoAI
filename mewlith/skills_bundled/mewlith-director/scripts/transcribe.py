#!/usr/bin/env python3
"""Auto-captions: speech -> timed .srt + .vtt with faster-whisper (MIT), locally, from pinned weights.

Reads any audio or video file (decoded by faster-whisper's PyAV, no ffmpeg needed), finds the language
(about 99, including Bangla, Urdu, Arabic, Hindi, Chinese, Japanese, Thai) or uses --lang, and writes
caption cues sized for the writing system: the same per-script line lengths and CJK/Thai breaking that
burn_captions.py uses, at most 2 lines and 6 s per cue, never overlapping. The .srt goes straight into
burn_captions.py and qc_check.py --captions.

--compare <script.txt> (or --shotlist: the VO/dialogue lines in the detected language) checks the speech
against the script (word match ratio + words missing) - the cheapest QC for a TTS voice-over.

Usage: transcribe.py <media> --models-dir <dir> --out-dir captions --name <Project> [--model base]
       [--lang auto|bn|en|...] [--device auto|cpu|cuda] [--compute-type auto|int8|float16|float32]
       [--max-cue-s 6] [--max-lines 2] [--compare script.txt | --shotlist sl.json] [--verify]
Exit codes: 0 done, 1 the speech does not match the script (with --compare), 6 engine/model missing, 2 bad input.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _scripts  # noqa: E402
from _engines import NO_ENGINE, check_files, die, offline_env, pins  # noqa: E402

SIZES = ("tiny", "base", "small", "medium", "large-v3")
END = re.compile(r"[.!?\u0964\u06d4\u3002\uff01\uff1f\u061f]$")  # . ! ? । ۔ 。 ！ ？ ؟


def ts(t: float, sep: str = ",") -> str:
    ms = max(0, int(round(t * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def layout(text: str, lang: str = "") -> tuple[int, bool]:
    scripts = _scripts.detect(text, lang)
    main = max(scripts, key=scripts.get) if scripts else "latin"
    return _scripts.lines_width(scripts), bool(_scripts.SCRIPTS.get(main, {}).get("nospace"))


def cues_from_words(words: list[dict], lang: str = "", max_s: float = 6.0, max_lines: int = 2) -> list[dict]:
    """Group timed words into readable cues: break at sentence ends, pauses, the per-script length and max_s."""
    if not words:
        return []
    alltext = "".join(w["word"] for w in words)
    cpl, nospace = layout(alltext, lang)
    width = (lambda s: sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)) if nospace else len

    def overflows(text: str) -> bool:  # would it need more than max_lines lines at this script's line length?
        return len(_scripts.wrap(text, cpl, 99, nospace).split("\n")) > max_lines

    cues: list[dict] = []
    cur: list[dict] = []

    def flush():
        if not cur:
            return
        raw = "".join(w["word"] for w in cur) if nospace else " ".join(w["word"].strip() for w in cur)
        raw = " ".join(raw.split())
        if raw:
            cues.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": _scripts.wrap(raw, cpl, max_lines, nospace)})
        cur.clear()

    for w in words:
        if cur:
            joined = "".join(x["word"] for x in cur) + w["word"] if nospace else " ".join(x["word"].strip() for x in cur + [w])
            too_long = overflows(joined.strip())
            too_slow = w["end"] - cur[0]["start"] > max_s
            pause = w["start"] - cur[-1]["end"] > 0.8
            sentence = END.search(cur[-1]["word"].strip()) and width("".join(x["word"] for x in cur)) > cpl * 0.5
            if too_long or too_slow or pause or sentence:
                flush()
        cur.append(w)
    flush()
    # readable timing: at least 0.7 s on screen when there is room, never overlapping the next cue
    for i, c in enumerate(cues):
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else c["end"] + 1.0
        if c["end"] - c["start"] < 0.7:
            c["end"] = min(c["start"] + 0.7, nxt - 0.04)
        c["end"] = max(min(c["end"], nxt - 0.04), c["start"] + 0.04)
    return cues


def words_from_segments(segments: list[dict]) -> list[dict]:
    words = []
    for s in segments:
        if s.get("words"):
            words += [w for w in s["words"] if w["word"].strip()]
        elif s["text"].strip():  # no word timings: spread the segment's words evenly
            toks = s["text"].split() or [s["text"]]
            step = (s["end"] - s["start"]) / len(toks)
            words += [{"start": s["start"] + k * step, "end": s["start"] + (k + 1) * step, "word": t} for k, t in enumerate(toks)]
    return words


def write_srt(cues: list[dict], path: Path) -> None:
    body = "\n".join(f"{i}\n{ts(c['start'])} --> {ts(c['end'])}\n{c['text']}\n" for i, c in enumerate(cues, start=1))
    path.write_text(body, encoding="utf-8")


def write_vtt(cues: list[dict], path: Path) -> None:
    body = "WEBVTT\n\n" + "\n".join(f"{ts(c['start'], '.')} --> {ts(c['end'], '.')}\n{c['text']}\n" for c in cues)
    path.write_text(body, encoding="utf-8")


def _norm_tokens(text: str, nospace: bool) -> list[str]:
    t = unicodedata.normalize("NFC", text).casefold()
    t = "".join(c if (unicodedata.category(c)[0] in "LMN" or c.isspace()) else " " for c in t)
    return [c for c in t if not c.isspace()] if nospace else t.split()


def compare(heard: str, script: str, lang: str = "") -> dict:
    _, nospace = layout(script or heard, lang)
    a, b = _norm_tokens(script, nospace), _norm_tokens(heard, nospace)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    missing = [x for op, i1, i2, _, _ in sm.get_opcodes() if op in ("delete", "replace") for x in a[i1:i2]]
    ratio = round(sm.ratio(), 3) if a else 0.0
    return {"match": ratio, "level": "PASS" if ratio >= 0.9 else "WARN" if ratio >= 0.75 else "FAIL",
            "missing": missing[:30], "script_tokens": len(a), "heard_tokens": len(b)}


def script_from_shotlist(path: Path, lang: str) -> str:
    sl = json.loads(path.read_text(encoding="utf-8"))
    fam = (lang or "").split("-")[0].lower()
    out = []
    for sc in sl["scenes"]:
        for sh in sc["shots"]:
            for ln in list(sh.get("dialogue") or []) + ([sh["vo"]] if sh.get("vo") else []):
                if not fam or ln["lang"].split("-")[0].lower() == fam:
                    out.append(ln["text"])
    return "\n".join(out)


def load_model(models: Path, size: str, device: str, compute: str, verify: bool):
    meta = pins()["whisper"]["sizes"][size]
    root = models / meta["id"]
    bad = check_files(root, meta["files"], deep=verify)
    if bad:
        die(f"faster-whisper '{size}' files are not ready (" + "; ".join(bad[:4]) + "). Download them first (Mewlith: "
            f"director_models_download engine=whisper size={size}), or copy the pinned files into {root}", NO_ENGINE)
    offline_env()
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        die(f"faster-whisper is not installed in this Python ({exc}). Install it: python -m pip install \"faster-whisper>=1.1,<2\" "
            "(Mewlith: director_engines shows the exact commands)", NO_ENGINE)
    dev = device
    if dev == "auto":
        try:
            import ctranslate2
            dev = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:  # noqa: BLE001
            dev = "cpu"
    ct = compute if compute != "auto" else ("float16" if dev == "cuda" else "int8")
    return WhisperModel(str(root), device=dev, compute_type=ct, local_files_only=True), dev, ct


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("media"); ap.add_argument("--models-dir", required=True)
    ap.add_argument("--out-dir", required=True); ap.add_argument("--name", required=True)
    ap.add_argument("--model", choices=SIZES, default="base"); ap.add_argument("--lang", default="auto")
    ap.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    ap.add_argument("--compute-type", choices=["auto", "int8", "int8_float16", "float16", "float32"], default="auto")
    ap.add_argument("--max-cue-s", type=float, default=6.0); ap.add_argument("--max-lines", type=int, default=2)
    ap.add_argument("--beam", type=int, default=5); ap.add_argument("--no-vad", action="store_true")
    ap.add_argument("--compare"); ap.add_argument("--shotlist"); ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    media = Path(a.media)
    if not media.is_file():
        die(f"not found: {media}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", a.name):
        die("--name: letters, digits, _ . - only")
    lang = None if a.lang in ("", "auto") else a.lang.split("-")[0].lower()
    model, dev, ct = load_model(Path(a.models_dir), a.model, a.device, a.compute_type, a.verify)
    segs, info = model.transcribe(str(media), language=lang, word_timestamps=True, vad_filter=not a.no_vad,
                                  beam_size=max(1, min(10, a.beam)))
    segments = []
    for s in segs:
        words = [{"start": float(w.start), "end": float(w.end), "word": w.word, "p": round(float(getattr(w, "probability", 0) or 0), 3)}
                 for w in (getattr(s, "words", None) or [])]
        segments.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(), "words": words})
    found = getattr(info, "language", lang) or lang or "und"
    cues = cues_from_words(words_from_segments(segments), found, a.max_cue_s, max(1, min(3, a.max_lines)))
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    srt, vtt, js = out / f"{a.name}.srt", out / f"{a.name}.vtt", out / f"{a.name}.words.json"
    write_srt(cues, srt); write_vtt(cues, vtt)
    record = {"engine": "faster-whisper", "model": a.model, "revision": pins()["whisper"]["sizes"][a.model]["revision"],
              "device": dev, "compute_type": ct, "language": found,
              "language_probability": round(float(getattr(info, "language_probability", 0) or 0), 3),
              "duration_s": round(float(getattr(info, "duration", 0) or 0), 3), "segments": segments}
    code = 0
    script = Path(a.compare).read_text(encoding="utf-8") if a.compare else (script_from_shotlist(Path(a.shotlist), found) if a.shotlist else "")
    if script.strip():
        heard = " ".join(s["text"] for s in segments)
        record["script_check"] = chk = compare(heard, script, found)
        code = 1 if chk["level"] == "FAIL" else 0
    js.write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"OK {len(cues)} caption cue(s), language {found} (p={record['language_probability']}), "
          f"faster-whisper {a.model} on {dev}/{ct}")
    print(f"Captions: {srt}\nWebVTT: {vtt}\nWords: {js}")
    if not cues:
        print("WARN no speech found (music only, silence, or the wrong --lang)")
    if "script_check" in record:
        c = record["script_check"]
        print(f"{c['level']} speech vs script: {c['match']:.0%} match" + (f"; not heard: {' '.join(c['missing'][:12])}" if c["missing"] else ""))
    return code


if __name__ == "__main__":
    sys.exit(main())
