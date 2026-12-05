#!/usr/bin/env python3
"""Auto-captions: speech -> timed .srt + .vtt with faster-whisper (MIT), locally, from pinned weights.

Reads any audio or video file (decoded by faster-whisper's PyAV, no ffmpeg needed), finds the language
(about 99, including Bangla, Urdu, Arabic, Hindi, Chinese, Japanese, Thai) or uses --lang, and writes
caption cues sized for the writing system: the same per-script line lengths and CJK/Thai breaking that
burn_captions.py uses, at most 2 lines and 6 s per cue, never overlapping. The .srt goes straight into
burn_captions.py and qc_check.py --captions.

--compare <script.txt> (or --shotlist: the VO/dialogue lines in the detected language) checks the speech
against the script (word match ratio + words missing) - the cheapest QC for a TTS voice-over.

--align-script <script.txt> writes the captions from YOUR script's words (exact spelling, brand names,
punctuation), timed by what Whisper heard: words it misheard ("Muleth" for Mewlith) take the heard
timing, words it missed are timed from their neighbours. With --hand-cues every non-empty line of the
script is one caption and " / " inside a line is the line break you want on screen.

--glossary <file> (one term per line, or "heard => Right" fix-ups; # comments) primes Whisper with your
brand words (initial prompt + hotwords) and corrects near-misses afterwards. The pronunciation lexicon
(bundled names plus script/pronunciations.json) is always merged in, so Mewlith stays Mewlith.

On Windows the NVIDIA DLLs that pip installs (nvidia-cublas-cu12, nvidia-cudnn-cu12) are found
automatically; if the GPU still fails (cuBLAS/cuDNN missing), captions run again on the CPU.

Usage: transcribe.py <media> --models-dir <dir> --out-dir captions --name <Project> [--model base]
       [--lang auto|bn|en|...] [--device auto|cpu|cuda] [--compute-type auto|int8|float16|float32]
       [--max-cue-s 6] [--max-lines 2] [--compare script.txt | --shotlist sl.json] [--verify]
       [--align-script script.txt [--hand-cues]] [--glossary glossary.txt]
Exit codes: 0 done, 2 bad input, 6 engine/model missing, 7 the speech does not match the script
            (captions still written), 8 the engine failed on GPU and CPU.
"""
from __future__ import annotations

import argparse
import difflib
import glob
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _registry as R  # noqa: E402
import _scripts  # noqa: E402
from _engines import ENGINE_FAILED, NO_ENGINE, SCRIPT_MISMATCH, check_files, die, offline_env, pins  # noqa: E402
from _pronounce import glossary_text, lexicon as load_lexicon  # noqa: E402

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


def _script_words(text: str, heard: list[dict], a: float, b: float, lang: str) -> list[dict]:
    """The line's own script words, timed inside [a, b]: each word's place in the text (by characters) is mapped onto
    the heard words' timing (so pauses in the speech move the breaks), or spread evenly when nothing was heard."""
    _, nospace = layout(text, lang)
    toks = [c for c in text if not c.isspace()] if nospace else text.split()
    if not toks:
        return []
    if nospace:  # keep punctuation with the character before it
        merged: list[str] = []
        for c in toks:
            if merged and unicodedata.category(c).startswith("P"):
                merged[-1] += c
            else:
                merged.append(c)
        toks = merged
    pts: list[tuple[float, float]] = [(0.0, a)]  # (fraction of the text, time)
    hw = [w for w in heard if str(w.get("word", "")).strip()]
    if hw:
        lens = [max(1, len(str(w["word"]).strip())) for w in hw]
        tot, acc = float(sum(lens)), 0
        for w, n in zip(hw, lens):
            pts.append((acc / tot, min(max(float(w["start"]), a), b)))
            acc += n
    pts.append((1.0, b))
    pts.sort()

    def at(f: float) -> float:
        for (f0, t0), (f1, t1) in zip(pts, pts[1:]):
            if f <= f1:
                return t0 if f1 <= f0 else t0 + (t1 - t0) * (f - f0) / (f1 - f0)
        return b
    lens = [max(1, len(t)) for t in toks]
    tot, acc, out = float(sum(lens)), 0, []
    for t, n in zip(toks, lens):
        s0, s1 = at(acc / tot), at((acc + n) / tot)
        out.append({"start": round(s0, 3), "end": round(max(s1, s0 + 0.02), 3), "word": t if nospace else " " + t})
        acc += n
    for x, y in zip(out, out[1:]):  # monotonic
        y["start"] = max(y["start"], x["start"])
    return out


def cues_by_spans(words: list[dict], spans: list, lang: str = "", max_s: float = 6.0,
                  max_lines: int = 2) -> list[dict]:
    """Captions that follow known voice lines: each word goes to the line it is spoken in, cues never cross from one
    line to the next, a line's first caption starts with its speech and its last one ends before the next line.
    A span is [start, end] or {"start", "end", "text", "lang"}: with text, the caption shows the line's own script
    words (exact spelling, in its own language) timed by the speech, instead of what the recogniser heard."""
    norm = []
    for sp in spans:
        if isinstance(sp, dict):
            a, b, text, ln = float(sp["start"]), float(sp["end"]), str(sp.get("text") or ""), str(sp.get("lang") or "")
        else:
            a, b, text, ln = float(sp[0]), float(sp[1]), "", ""
        if b > a:
            norm.append((a, b, text, ln))
    norm.sort(key=lambda x: x[0])
    if not norm:
        return cues_from_words(words, lang, max_s, max_lines)
    groups: list[list[dict]] = [[] for _ in norm]
    for w in words:
        mid = (float(w["start"]) + float(w["end"])) / 2
        k = min(range(len(norm)), key=lambda i: 0.0 if norm[i][0] <= mid <= norm[i][1] else min(abs(mid - norm[i][0]), abs(mid - norm[i][1])))
        groups[k].append(w)
    cues: list[dict] = []
    for k, (a, b, text, ln) in enumerate(norm):
        nxt = norm[k + 1][0] if k + 1 < len(norm) else b + 1.0
        line_lang = (ln.split("-")[0] if ln else lang)
        timed = _script_words(text, groups[k], a, b, line_lang) if text.strip() else groups[k]
        part = cues_from_words(timed, line_lang, max_s, max_lines)
        if not part:
            continue
        part[0]["start"] = a  # the caption appears with the voice, not with Whisper's rounded first word
        for c in part:
            c["start"] = min(max(c["start"], a), b)
            c["end"] = max(c["start"] + 0.04, min(c["end"], nxt - 0.06))
        part[-1]["end"] = max(part[-1]["start"] + 0.04, min(max(part[-1]["end"], b), nxt - 0.06))
        cues += part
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


def _key(token: str) -> str:
    t = unicodedata.normalize("NFC", token).casefold()
    return "".join(c for c in t if unicodedata.category(c)[0] in "LMN")


def read_glossary_text(text: str) -> tuple[list[str], dict[str, str]]:
    """Terms (for the prompt and fuzzy fix-ups) and explicit 'heard => Right' fix-ups, from a string."""
    terms: list[str] = []
    fixes: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if "=>" in line:
            wrong, right = (x.strip() for x in line.split("=>", 1))
            if wrong and right:
                fixes[_key(wrong)] = right
                terms.append(right)
        else:
            terms.append(line)
    seen: set[str] = set()
    terms = [t for t in terms if not (t in seen or seen.add(t))]
    return terms[:60], fixes


def read_glossary(path: Path) -> tuple[list[str], dict[str, str]]:
    return read_glossary_text(path.read_text(encoding="utf-8"))


def glossary_prompt(terms: list[str]) -> str:
    return ("Glossary: " + ", ".join(terms) + ".") if terms else ""


def _skeleton(key: str) -> str:
    """Consonants only (vowels are what Whisper most often gets wrong in a new name: Muleth / Mewlith)."""
    return "".join(c for c in key if c not in "aeiouyw")


def _close(k: str, term: str) -> bool:
    if abs(len(term) - len(k)) > 3 or k[:1] != term[:1]:
        return False
    if difflib.SequenceMatcher(a=k, b=term).ratio() >= 0.75:
        return True
    sk, st = _skeleton(k), _skeleton(term)
    return len(st) >= 3 and difflib.SequenceMatcher(a=sk, b=st).ratio() >= 0.85


def apply_glossary(words: list[dict], terms: list[str], fixes: dict[str, str]) -> int:
    """Your spelling for single-word terms (Automoto -> AutoMoto) and their near-misses (Muleth -> Mewlith), plus the
    explicit 'heard => Right' fix-ups. Returns how many words changed."""
    singles = {_key(t): t for t in terms if " " not in t.strip() and len(_key(t)) >= 4}
    n = 0
    for w in words:
        raw = w["word"]
        core = raw.strip()
        lead = raw[: len(raw) - len(raw.lstrip())]
        m = re.match(r"^(\W*)(.*?)(\W*)$", core, re.S)
        pre, body, post = (m.group(1), m.group(2), m.group(3)) if m else ("", core, "")
        k = _key(body)
        if not k:
            continue
        new = fixes.get(k) or singles.get(k)
        if new is None:
            near = [t for t in singles if _close(k, t)]
            if near:
                new = singles[max(near, key=lambda t: difflib.SequenceMatcher(a=k, b=t).ratio())]
        if new and new != body:
            w["word"] = lead + pre + new + post
            n += 1
    return n


def align_to_script(heard: list[dict], script: str, lang: str = "") -> tuple[list[dict], list[str]]:
    """The script's own tokens with times from the heard words (difflib alignment). Returns (timed words, unmatched)."""
    _, nospace = layout(script, lang)
    if nospace:  # characters are the tokens; each heard word's time is shared out over its characters
        toks = [c for c in script if not c.isspace()]
        hw = []
        for w in heard:
            cs = [c for c in w["word"] if not c.isspace()]
            step = (w["end"] - w["start"]) / max(1, len(cs))
            hw += [{"start": w["start"] + i * step, "end": w["start"] + (i + 1) * step, "word": c} for i, c in enumerate(cs)]
        heard = hw
    else:
        toks = script.split()
    a = [_key(t) for t in toks]
    b = [_key(w["word"]) for w in heard]
    times: list[tuple[float, float] | None] = [None] * len(toks)
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    unmatched: list[str] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                times[i1 + k] = (heard[j1 + k]["start"], heard[j1 + k]["end"])
        elif op == "replace" and j2 > j1:  # misheard: share the heard span out over the script words
            s0, e0, n = heard[j1]["start"], heard[j2 - 1]["end"], i2 - i1
            for k in range(n):
                times[i1 + k] = (s0 + (e0 - s0) * k / n, s0 + (e0 - s0) * (k + 1) / n)
            unmatched += toks[i1:i2]
        elif op == "delete":
            unmatched += toks[i1:i2]
    for i in range(len(times)):  # never heard: timed from the neighbours
        if times[i] is None:
            prev = next((times[j][1] for j in range(i - 1, -1, -1) if times[j]), 0.0)
            nxt = next((times[j][0] for j in range(i + 1, len(times)) if times[j]), prev + 0.4)
            times[i] = (prev, max(prev + 0.05, nxt))
    out = [{"start": t[0], "end": t[1], "word": (tok if nospace or i == 0 else " " + tok)} for i, (tok, t) in enumerate(zip(toks, times))]
    return out, unmatched


def hand_cues(timed: list[dict], script: str) -> list[dict]:
    """One caption per non-empty script line; ' / ' inside a line is an on-screen line break."""
    cues, k = [], 0
    for line in (ln for ln in script.splitlines() if ln.strip()):
        rows = [r.split() for r in line.split(" / ")]
        n = sum(len(r) for r in rows)
        if not n or k + n > len(timed):
            break
        cues.append({"start": timed[k]["start"], "end": timed[k + n - 1]["end"], "text": "\n".join(" ".join(r) for r in rows if r)})
        k += n
    for c in cues:
        c["start"] = max(0.0, c["start"] - 0.05)
    for i, c in enumerate(cues):
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else c["end"] + 1.0
        c["end"] = max(min(max(c["end"] + 0.2, c["start"] + 0.9), nxt - 0.04), c["start"] + 0.04)
    return cues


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


def cuda_dll_dirs() -> list[str]:
    """Windows: the bin folders of pip's NVIDIA wheels (nvidia-cublas-cu12, nvidia-cudnn-cu12 ...), made findable
    before ctranslate2 loads, so the GPU works without copying DLLs around. Elsewhere: nothing to do."""
    if os.name != "nt":
        return []
    found = []
    for sp in [p for p in sys.path if p.endswith("site-packages")]:
        for d in sorted(glob.glob(os.path.join(sp, "nvidia", "*", "bin"))):
            if os.path.isdir(d):
                found.append(d)
                try:
                    os.add_dll_directory(d)  # type: ignore[attr-defined]
                except (OSError, AttributeError):
                    pass
    if found:
        os.environ["PATH"] = os.pathsep.join(found + [os.environ.get("PATH", "")])
    return found


GPU_ERR = re.compile(r"cublas|cudnn|cuda|cudart|dll|libcu|GPU|device", re.I)


def load_model(models: Path, size: str, device: str, compute: str, verify: bool):
    try:
        R.check("whisper")  # licence gate (data/engine_registry.json)
    except R.LicenceRefused as exc:
        die(f"licence gate: {exc}", NO_ENGINE)
    meta = pins()["whisper"]["sizes"][size]
    root = models / meta["id"]
    bad = check_files(root, meta["files"], deep=verify)
    if bad:
        die(f"faster-whisper '{size}' files are not ready (" + "; ".join(bad[:4]) + "). Download them first (Mewlith: "
            f"director_models_download engine=whisper size={size}), or copy the pinned files into {root}", NO_ENGINE)
    offline_env()
    cuda_dll_dirs()
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        die(f"faster-whisper is not installed in this Python ({exc}). Install it: python -m pip install \"faster-whisper>=1.1,<2\" \"av<19\" "
            "(Mewlith: director_engines shows the exact commands)", NO_ENGINE)
    dev = device
    if dev == "auto":
        try:
            import ctranslate2
            dev = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:  # noqa: BLE001
            dev = "cpu"
    ct = compute if compute != "auto" else ("float16" if dev == "cuda" else "int8")
    if dev == "cpu" and ct in ("float16", "int8_float16"):
        ct = "int8"
    return WhisperModel(str(root), device=dev, compute_type=ct, local_files_only=True), dev, ct


def run_whisper(model, media: Path, lang, vad: bool, beam: int, prompt: str, hot: str) -> tuple[list[dict], object]:
    kw = {"language": lang, "word_timestamps": True, "vad_filter": vad, "beam_size": beam}
    if prompt:
        kw["initial_prompt"] = prompt
    if hot:
        kw["hotwords"] = hot
    segs, info = model.transcribe(str(media), **kw)
    segments = []
    for s in segs:  # the work happens here (the segments are lazy), so GPU errors surface in this loop
        words = [{"start": float(w.start), "end": float(w.end), "word": w.word, "p": round(float(getattr(w, "probability", 0) or 0), 3)}
                 for w in (getattr(s, "words", None) or [])]
        segments.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(), "words": words})
    return segments, info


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
    ap.add_argument("--align-script", help="caption text from this script, timed by the speech")
    ap.add_argument("--hand-cues", action="store_true", help="with --align-script: one caption per line, ' / ' = line break")
    ap.add_argument("--glossary", help="brand words, one per line ('heard => Right' for fix-ups)")
    ap.add_argument("--speech-spans", help="JSON [[start, end], ...] or [{start, end, text, lang}, ...] of each voice line "
                    "in the media: captions follow them (with text: the line's own script words)")
    a = ap.parse_args()
    media = Path(a.media)
    if not media.is_file():
        die(f"not found: {media}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", a.name):
        die("--name: letters, digits, _ . - only")
    lang = None if a.lang in ("", "auto") else a.lang.split("-")[0].lower()
    terms, fixes = read_glossary(Path(a.glossary)) if a.glossary else ([], {})
    try:
        brand = load_lexicon(a.shotlist, None)
        bterms, bfixes = read_glossary_text(glossary_text(brand))
        for t_ in bterms:
            if t_ not in terms:
                terms.append(t_)
        for k, v in bfixes.items():
            fixes.setdefault(k, v)
        terms = terms[:60]
    except (OSError, ValueError):
        pass
    prompt = glossary_prompt(terms)
    hot = " ".join(terms)[:200]
    models = Path(a.models_dir)
    model, dev, ct = load_model(models, a.model, a.device, a.compute_type, a.verify)
    beam = max(1, min(10, a.beam))
    try:
        segments, info = run_whisper(model, media, lang, not a.no_vad, beam, prompt, hot)
    except Exception as exc:  # noqa: BLE001 - GPU libraries missing or broken: same job on the CPU
        if dev != "cuda" or not GPU_ERR.search(f"{type(exc).__name__} {exc}"):
            die(f"faster-whisper failed ({type(exc).__name__}: {str(exc)[:300]})", ENGINE_FAILED)
        print(f"WARN the GPU could not run Whisper ({str(exc)[:160]}). Running on the CPU instead; to use the GPU install "
              "NVIDIA's libraries in the same Python: python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*")
        try:
            model, dev, ct = load_model(models, a.model, "cpu", "int8", False)
            segments, info = run_whisper(model, media, lang, not a.no_vad, beam, prompt, hot)
        except SystemExit:
            raise
        except Exception as exc2:  # noqa: BLE001
            die(f"faster-whisper failed on the GPU and on the CPU ({type(exc2).__name__}: {str(exc2)[:300]})", ENGINE_FAILED)
    found = getattr(info, "language", lang) or lang or "und"
    words = words_from_segments(segments)
    fixed = apply_glossary(words, terms, fixes) if (terms or fixes) else 0
    if fixed:  # keep the segment text in step with the corrected words
        for seg in segments:
            if seg.get("words"):
                apply_glossary(seg["words"], terms, fixes)
                seg["text"] = " ".join(w["word"].strip() for w in seg["words"])
    unmatched: list[str] = []
    if a.align_script:
        script_txt = Path(a.align_script).read_text(encoding="utf-8")
        flat = script_txt.replace(" / ", " ") if a.hand_cues else script_txt
        timed, unmatched = align_to_script(words, flat, found)
        cues = hand_cues(timed, script_txt) if a.hand_cues else cues_from_words(timed, found, a.max_cue_s, max(1, min(3, a.max_lines)))
    elif a.speech_spans:
        cues = cues_by_spans(words, json.loads(Path(a.speech_spans).read_text(encoding="utf-8")), found, a.max_cue_s,
                             max(1, min(3, a.max_lines)))
    else:
        cues = cues_from_words(words, found, a.max_cue_s, max(1, min(3, a.max_lines)))
    out = Path(a.out_dir); out.mkdir(parents=True, exist_ok=True)
    srt, vtt, js = out / f"{a.name}.srt", out / f"{a.name}.vtt", out / f"{a.name}.words.json"
    write_srt(cues, srt); write_vtt(cues, vtt)
    record = {"engine": "faster-whisper", "model": a.model, "revision": pins()["whisper"]["sizes"][a.model]["revision"],
              "device": dev, "compute_type": ct, "language": found,
              "language_probability": round(float(getattr(info, "language_probability", 0) or 0), 3),
              "duration_s": round(float(getattr(info, "duration", 0) or 0), 3), "segments": segments,
              "glossary": {"terms": terms, "fixed": fixed} if terms or fixes else None,
              "aligned_to_script": bool(a.align_script), "script_words_not_heard": unmatched[:60]}
    code = 0
    script = Path(a.compare).read_text(encoding="utf-8") if a.compare else (script_from_shotlist(Path(a.shotlist), found) if a.shotlist else "")
    if not script.strip() and a.align_script:
        script = Path(a.align_script).read_text(encoding="utf-8").replace(" / ", " ")
    if script.strip():
        heard = " ".join(s["text"] for s in segments)
        record["script_check"] = chk = compare(heard, script, found)
        code = SCRIPT_MISMATCH if chk["level"] == "FAIL" else 0
    js.write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"OK {len(cues)} caption cue(s), language {found} (p={record['language_probability']}), "
          f"faster-whisper {a.model} on {dev}/{ct}")
    print(f"Captions: {srt}\nWebVTT: {vtt}\nWords: {js}")
    if not cues:
        print("WARN no speech found (music only, silence, or the wrong --lang)")
    if fixed:
        print(f"Glossary: {fixed} word(s) corrected to your spelling")
    if a.align_script:
        print("Captions use your script's words" + (f"; timed from neighbours (not clearly heard): {' '.join(unmatched[:12])}" if unmatched else ""))
    if "script_check" in record:
        c = record["script_check"]
        print(f"{c['level']} speech vs script: {c['match']:.0%} match" + (f"; not heard: {' '.join(c['missing'][:12])}" if c["missing"] else ""))
    return code


if __name__ == "__main__":
    sys.exit(main())
