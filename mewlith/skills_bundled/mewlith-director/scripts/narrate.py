#!/usr/bin/env python3
"""Narration: script -> voice-over WAV, locally, from pinned weights, in the language AND accent you pick.

Engines (all stock voices, all licences allow commercial use worldwide, UK included - see ../data/voices.json):
  kokoro  Kokoro-82M (Apache-2.0): English US/UK, Spanish, French, Hindi, Italian, Japanese, Portuguese (BR), Mandarin.
  canora  Canora (Apache-2.0, Kokoro-82M architecture): Polish, German, French, Spanish (Spain), Italian, Portuguese
          (Portugal), Russian, Dutch, Turkish, Norwegian, Korean. Needs the espeak-ng program.
  piper   Piper voices (per-voice CC0 / CC BY / Apache / public domain): Romanian, Ukrainian, Arabic (MSA), Spanish
          (Mexico), British regional accents, ... Piper itself is GPL-3.0 and runs as its own program.
  parler  Indic Parler-TTS (Apache-2.0): Bangla and Hindi speakers.
Each line picks its own voice (shot list vo.voice / dialogue character voice / --voice), as engine:voice
(kokoro:bf_emma, canora:zofia, piper:ro_RO-mihai-medium, piper:en_GB-vctk-medium#12, parler:Aditi).
For a language or accent with no licensed local voice (Egyptian, Levantine, Maghrebi, Iraqi or Gulf Arabic,
Canadian French, Urdu ...) nothing is faked: the line is not voiced and the script prints the copy-ready
text plus options, free first. No voice cloning here: only stock voices.

Text is used exactly as written (religious or quoted text must be supplied verbatim by the person), except that words in the pronunciation list are rewritten for the voice; captions keep the original spelling.

Usage:
  narrate.py --models-dir <dir> --shotlist script/shotlist.json --audio-dir audio [--style-bible sb.json] [--shot S01-01 ...]
  narrate.py --models-dir <dir> --text-file vo.txt | --text "..." --lang en-GB --out audio/narration.wav [--voice piper:en_GB-alba-medium]
  narrate.py --voices [--lang ar]      the accent picker: every language/accent, its voices and status
  options:   [--speed 1.0] [--device auto|cpu|cuda] [--gap 0.25] [--credits CREDITS.md] [--check] [--verify]
             [--pronounce FILE]   extra pronunciations (JSON); also auto-loads script/pronunciations.json
--check prints what would be voiced (and by which engine and voice), without loading any engine.
Exit codes: 0 done, 2 bad input, 5 some lines have no local voice (options printed),
            6 engine or model files missing (install steps printed), 8 an engine failed while speaking.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import _registry as R  # noqa: E402
import _voices as V  # noqa: E402
import _langs as LG  # noqa: E402
from _pronounce import apply as pronounce, lexicon as load_lexicon  # noqa: E402
from _engines import ENGINE_FAILED, NO_ENGINE, NOT_COVERED, check_files, die, offline_env, pins, sha256, to_floats, write_wav  # noqa: E402

FOLDER = "kokoro-82m"
_CLONE = re.compile(r"[/\\]|\.(wav|mp3|flac|ogg|m4a)$|^clone:", re.I)


def kokoro_lang(lang: str) -> dict | None:
    """The Kokoro entry for a language code, or None when Kokoro does not speak it (kept for older callers)."""
    k = pins()["kokoro"]
    key = str(lang or "").strip().replace("_", "-")
    key = k["aliases"].get(key.lower(), key)
    for code, entry in k["languages"].items():
        if code.lower() == key.lower():
            return {"lang": code, **entry}
    return None


def coverage_text() -> str:
    locs = V.catalogue()["locales"]
    return ", ".join(f"{e['name']} (`{c}`)" for c, e in locs.items() if e["status"] == "local")


def voices_for(lang: str) -> list[str]:
    loc = V.locale(lang)
    if loc:
        return list(loc[1].get("voices", []))
    return [V.voice_id(e, n) for e in V.ENGINES for n in sorted(V.names(e))
            if any(V.base(l) == V.base(lang) for l in V.locales_of(e, n))]


def _wanted(line: dict, bible: dict | None, override: str) -> str:
    want = override or line.get("voice") or ""
    if not want and bible and line.get("character"):
        for c in bible.get("characters", []):
            if c.get("id") == line["character"] and c.get("voice"):
                want = c["voice"]
    if isinstance(want, dict):  # style bible form: {"engine": "kokoro", "voice_id": "af_heart", "cloned": false}
        if want.get("cloned"):
            die(f"character '{line.get('character')}' has a cloned voice: narration uses stock voices only (no voice cloning "
                "here); a consented clone is made outside narration and imported (director_import_asset kind=voice).")
        engine, vid = str(want.get("engine") or "").strip(), str(want.get("voice_id") or "").strip()
        want = f"{engine}:{vid}" if engine in V.ENGINES and vid else vid
    return str(want).strip()


def _ready(models: Path, engine: str, name: str) -> bool:
    return not V.missing_files(models, engine, name) and not V.missing_software(engine)


def _is_share_alike(engine: str, name: str) -> bool:
    return R.voice_verdict(engine, name, V.catalogue()) != "OK"


def route(line: dict, bible: dict | None, override: str, models: Path) -> dict:
    """Which engine and stock voice speak this line: {"engine","name","speaker","locale"} or {"other": why}."""
    want = _wanted(line, bible, override)
    lang = line["lang"]
    fb = LG.fallback_for(lang, line.get("text", ""))  # Sylheti has no voice of its own: standard Bangla, labelled, never silent about it
    if fb and fb.get("blocked"):
        return {"other": fb["blocked"]}
    if fb:
        r = route({**line, "lang": fb["to"]}, bible, override, models)
        return {**r, "fallback": {"from": lang, "to": fb["to"], "note": fb["note"]}} if "other" not in r else r
    loc = V.locale(lang)
    if want and want.lower() not in ("default", "stock"):
        if _CLONE.search(want):
            die(f"'{want}' looks like a recording: narration uses stock voices only (no voice cloning here). "
                "Cloning needs the consent gate (consent_check) and is not part of narration.")
        asked = want.split(":", 1)[0].strip().lower() if ":" in want else ""
        if asked and asked not in V.ENGINES and R.entry(asked) is not None:
            try:
                R.check(asked)
            except R.LicenceRefused as exc:
                die(f"licence gate: {exc} For {lang} use one of: " + ", ".join(voices_for(lang)[:16]))
        try:
            engine, name, spk = V.parse(want)
        except V.VoiceError as exc:
            die(f"{exc}. Narration uses stock voices only (no voice cloning here). For {lang} use one of: "
                + ", ".join(voices_for(lang)[:16]))
        homes = V.locales_of(engine, name)
        if V.base(lang) not in {V.base(h) for h in homes}:
            die(f"voice '{want}' is for another language ({', '.join(homes) or '?'}); for {lang} use one of: "
                + ", ".join(voices_for(lang)[:16]))
        return {"engine": engine, "name": name, "speaker": spk, "locale": loc[0] if loc else lang}
    if not loc or loc[1]["status"] != "local":
        return {"other": (loc[1].get("note") if loc else "") or "no licensed local voice for this language"}
    code, entry = loc
    cands = []
    for vid in entry.get("voices", []):
        e, n, s = V.parse(vid)
        if not _is_share_alike(e, n):  # share-alike voices are offered, never picked silently
            cands.append((e, n, s))
    for e, n, s in cands:
        if _ready(models, e, n):
            return {"engine": e, "name": n, "speaker": s, "locale": code}
    for e, n, s in cands:
        if e == "kokoro":  # the base engine: say exactly what is missing when it runs
            return {"engine": e, "name": n, "speaker": s, "locale": code}
    setup = sorted({e for e, _, _ in cands})
    return {"other": "local voices exist for this language but are not set up on this computer yet: "
                     + ", ".join(V.voice_id(e, n, s) for e, n, s in cands[:6])
                     + ". Set them up with director_engines (copyable steps) and director_models_download engine="
                     + "/".join(setup) + ".",
            "setup": setup}


def _same_language(voice: str, lang: str) -> bool:
    """A --voice for a whole shot list applies to the lines in its own language only."""
    if not voice:
        return False
    try:
        e, n, _ = V.parse(voice)
    except V.VoiceError:
        return True  # let route() refuse it with the full message
    return V.base(lang) in {V.base(h) for h in V.locales_of(e, n)}


def lines_of(shot: dict) -> list[dict]:
    out = []
    for d in shot.get("dialogue", []) or []:
        out.append({"speaker": d.get("character", "voice"), "character": d.get("character"), "lang": d["lang"], "text": d["text"],
                    "voice": d.get("voice", ""), "religious": "religious_text" in d})
    if shot.get("vo"):
        v = shot["vo"]
        out.append({"speaker": "voice-over", "lang": v["lang"], "text": v["text"], "voice": v.get("voice", ""),
                    "religious": "religious_text" in v})
    return out


def picker(lang: str = "") -> str:
    """The accent picker: every language/accent with its voices, status, licences and notes."""
    c = V.catalogue()
    rows = ["# Voices by language and accent", "",
            f"Checked {c['checked']}. local = spoken on this computer; fallback = copy-ready lines and free-first options "
            "(record it, or a voice service you choose). Every voice listed allows commercial use worldwide; credit lines go in CREDITS.md.", ""]
    want = V.locale(lang)[0] if lang and V.locale(lang) else ""
    for code, e in c["locales"].items():
        if lang and code != want and V.base(code) != V.base(lang):
            continue
        rows.append(f"## {e['name']} (`{code}`) - {e['status']}")
        for vid in e.get("voices", []):
            en, n, _ = V.parse(vid)
            extra = ""
            if en == "piper":
                pv = c["engines"]["piper"]["voices"][n]
                extra = f" - {pv['note']}; {pv['licence']}" + (" (share-alike: pick it yourself)" if pv["verdict"] != "OK" else "")
            elif en == "canora":
                extra = " - Canora (Apache-2.0)"
            elif en == "parler":
                extra = " - Indic Parler-TTS (Apache-2.0; one-time Hugging Face sign-in to download)"
            elif en == "kokoro":
                extra = " - Kokoro-82M (Apache-2.0)"
            rows.append(f"- `{vid}`{extra}")
        for k in ("accents", "setup", "note"):
            if e.get(k):
                rows.append(f"- {e[k]}")
        rows.append("")
    if lang and not want:
        rows.append(f"`{lang}` is not in the catalogue: lines in it get the copy-ready fallback (nothing is faked).")
    rows.append("Pick per line with the voice field (`engine:voice`), or one voice for a whole narration.")
    return "\n".join(rows)


def fallback(items: list[dict]) -> str:
    """Copy-ready text and free-first options for lines Kokoro cannot voice. Every copyable part is a fenced block."""
    import prompt_pack
    import tts_voices
    d = prompt_pack.providers()
    out = ["# Narration: lines to make another way", "",
           f"Spoken locally on this computer: {coverage_text()}.",
           "These lines are in a language or accent with no local voice set up here, so they were **not** voiced (nothing is faked or "
           "read with the wrong language's voice). Options, free first:", "",
           "1. **Record it yourself** (or someone with a recorded consent statement): free, any language, any dialect, best for "
           "names and religious text.",
           "2. **A voice service you choose** (below). You use their site; I never contact a provider or handle your keys.",
           "3. **Captions only**: skip the voice and keep the subtitles.", ""]
    langs = sorted({it["lang"] for it in items})
    for lang in langs:
        out += [f"## Voice coverage for `{lang}`", "", "```text", tts_voices.render(tts_voices.coverage(lang)), "```", ""]
    out += ["## Lines to paste (copy exactly)", ""]
    for it in items:
        where = f"{it['shot']} - " if it.get("shot") else ""
        out += [f"**{where}{it['speaker']}** (`{it['lang']}`) - save as `{it['target']}`:", "", "```text", it["text"], "```", ""]
        if it.get("why"):
            out += [f"Why not voiced here: {it['why']}", ""]
        if it.get("religious"):
            out += ["Religious text: keep it exactly as supplied, with its reference; listen back before use.", ""]
    fams = {l.replace("_", "-").split("-")[0].lower() for l in langs}
    out += [f"## Where to make it (free first; checked {d['checked']})", ""]
    for p in prompt_pack.options_for("voice"):
        covered = p.get("languages")
        if covered and not fams & {c.split("-")[0].lower() for c in covered}:
            continue
        out.append(f"- **{p['name']}** - {d['cost_labels'].get(p['cost'], p['cost'])}. {p['free_short']} "
                   f"Commercial: {p['commercial_short']} {p['url']}")
    out += ["", "Free tiers and terms change: re-read the linked page before commercial work.", "",
            "## When you have the file",
            "Put it in the project (for example `imports/`) and import it as kind `voice` for that shot "
            "(`director_import_asset`, or `import_asset.py <project> --shot <id> --file <path> --kind voice --provider <id> --plan free|paid|local|other`). "
            "It is then conformed to 48 kHz and placed by the mixer like any other voice-over."]
    return "\n".join(out)


# -- engines ----------------------------------------------------------------------------------------
def _device(device: str) -> str:
    if device != "auto":
        return device
    try:
        import torch
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001 - no torch CUDA -> CPU
        return "cpu"


def _not_ready(engine: str, name: str, models: Path, deep: bool) -> None:
    sw = V.missing_software(engine)
    if sw:
        die(f"the {engine} engine is not installed in this Python: install {sw} (Mewlith: director_engines shows the exact commands)",
            NO_ENGINE)
    bad = []
    for folder, files in V.folders(engine, name):
        bad += [f"{folder}: {b}" for b in check_files(models / folder, files, deep=deep)]
    if bad:
        hint = ("director_models_download engine=parler shows the sign-in steps (gated download)" if engine == "parler"
                else f"director_models_download engine={engine} voices=[\"{name}\"]")
        die(f"{engine} voice '{name}' files are not ready (" + "; ".join(bad[:4]) + f"). Download them first (Mewlith: {hint}), "
            f"or copy the pinned files into {models}", NO_ENGINE)


def _chunks(text: str, limit: int) -> list[str]:
    """Sentence-sized pieces (never splitting a word) so long lines stay inside each model's window."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?\u0964\u06d4\u061f\u3002])\s+|\n+", text) if p.strip()]
    out: list[str] = []
    for p in parts:
        while len(p) > limit:
            cut = p.rfind(" ", 0, limit)
            cut = cut if cut > limit // 3 else limit
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if p:
            out.append(p)
    return out


class Kokoro:
    def __init__(self, models: Path, device: str, verify: bool):
        self.models, self.pipes = models, {}
        k = pins()["kokoro"]
        root = models / FOLDER
        bad = check_files(root, k["files"], deep=verify)
        if bad:
            die("Kokoro model files are not ready (" + "; ".join(bad[:4]) + "). Download them first (Mewlith: "
                "director_models_download engine=kokoro), or copy the pinned files into " + str(root), NO_ENGINE)
        offline_env()
        try:
            from kokoro import KModel, KPipeline  # noqa: F401
        except ImportError as exc:
            die(f"the Kokoro engine is not installed in this Python ({exc}). Install it (Python 3.10-3.12): "
                "python -m pip install \"kokoro>=0.9.4,<1\" (Mewlith: director_engines shows the exact commands)", NO_ENGINE)
        self.dev = _device(device)
        self.model = KModel(repo_id=k["repo"], config=str(root / "config.json"), model=str(root / "kokoro-v1_0.pth")).to(self.dev).eval()
        self.rate = int(k["sample_rate"])

    def say(self, name: str, speaker, text: str, speed: float) -> list[float]:
        from kokoro import KPipeline
        k = pins()["kokoro"]
        code = name[0]  # the voice's own accent: bf_/bm_ read with British rules even on an en-US line
        if code not in self.pipes:
            self.pipes[code] = KPipeline(lang_code=code, repo_id=k["repo"], model=self.model)
        vfile = self.models / FOLDER / "voices" / f"{name}.pt"
        meta = k["voices"][name]
        if not vfile.is_file() or vfile.stat().st_size != int(meta["size"]):
            die(f"voice '{name}' is not downloaded yet (Mewlith: director_models_download engine=kokoro voices=[\"{name}\"])", NO_ENGINE)
        samples: list[float] = []
        for r in self.pipes[code](text, voice=str(vfile), speed=speed):
            audio = getattr(r, "audio", None)
            if audio is None and isinstance(r, tuple) and len(r) >= 3:
                audio = r[2]
            samples += to_floats(audio)
        return samples


class Canora:
    """Kokoro-architecture models per language; phonemes from the model's own pinned G2P file (checked by SHA-256)."""

    def __init__(self, models: Path, device: str, verify: bool):
        self.models, self.verify, self.dev = models, verify, _device(device)
        self.loaded: dict = {}
        self.rate = int(V.catalogue()["engines"]["canora"]["sample_rate"])
        offline_env()
        exe = V.espeak_bin()
        if exe:
            os.environ["ESPEAK_NG_BIN"] = exe

    def _load(self, name: str):
        code, m = V.canora_model(name)
        if code in self.loaded:
            return self.loaded[code]
        _not_ready("canora", name, self.models, self.verify)
        root = self.models / m["id"]
        g2p_file = root / f"{m['g2p']}.py"
        if sha256(g2p_file) != m["files"][g2p_file.name]["sha256"]:  # it is code: always check every byte
            die(f"{g2p_file} does not match its pinned SHA-256, so it was not run. Download it again.", NO_ENGINE)
        spec = importlib.util.spec_from_file_location(f"canora_{m['g2p']}", g2p_file)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        from kokoro import KModel
        model = KModel(repo_id=m["repo"], config=str(root / "config.json"), model=str(root / m["model"])).to(self.dev).eval()
        self.loaded[code] = (model, getattr(mod, m["g2p_class"])(), root)
        return self.loaded[code]

    def say(self, name: str, speaker, text: str, speed: float) -> list[float]:
        import torch
        model, g2p, root = self._load(name)
        pack = torch.load(str(root / "voices" / f"{name}.pt"), weights_only=True)
        out: list[float] = []
        for piece in _chunks(text, 220):
            ps, _ = g2p(piece)
            ps = str(ps or "")[:510]
            if not ps:
                continue
            ref = pack[len(ps) - 1]
            with torch.no_grad():
                out += to_floats(model(ps, ref, speed))
            out += [0.0] * int(self.rate * 0.12)
        return out


class Piper:
    """Each line is spoken by the piper program in its own process (Piper is GPL-3.0; Mewlith only runs it)."""

    def __init__(self, models: Path, device: str, verify: bool):
        self.models, self.verify, self.rate, self.checked = models, verify, 22050, set()

    def say(self, name: str, speaker, text: str, speed: float) -> list[float]:
        if name not in self.checked:
            _not_ready("piper", name, self.models, self.verify)
            self.checked.add(name)
        files = list(V.folders("piper", name)[0][1])
        onnx = self.models / V.catalogue()["engines"]["piper"]["id"] / next(f for f in files if f.endswith(".onnx"))
        cfg = json.loads(onnx.with_name(onnx.name + ".json").read_text(encoding="utf-8"))
        nspk = int(cfg.get("num_speakers", 1) or 1)
        if speaker is not None and not 0 <= speaker < nspk:
            die(f"piper:{name} has speakers #0 to #{nspk - 1}")
        mod = "piper_tts" if importlib.util.find_spec("piper_tts") else "piper"
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "line.wav"
            cmd = [sys.executable, "-m", mod, "-m", str(onnx), "-c", str(onnx) + ".json", "-f", str(wav),
                   "--length-scale", f"{1.0 / speed:.3f}", "--sentence-silence", "0.12"]
            if speaker is not None:
                cmd += ["-s", str(speaker)]
            env = {**os.environ, "HF_HUB_OFFLINE": "1"}
            p = subprocess.run(cmd, input=" ".join(text.split()) + "\n", capture_output=True, text=True, encoding="utf-8",
                               cwd=td, env=env, timeout=900)
            if p.returncode != 0 or not wav.is_file():
                die(f"Piper could not speak this line (exit {p.returncode}): {(p.stderr or p.stdout)[-600:]}", ENGINE_FAILED)
            with wave.open(str(wav), "rb") as w:
                self.rate = w.getframerate()
                raw = w.readframes(w.getnframes())
                width = w.getsampwidth()
        if width != 2:
            die("Piper wrote an unexpected WAV format", ENGINE_FAILED)
        import array
        a = array.array("h"); a.frombytes(raw)
        if sys.byteorder == "big":
            a.byteswap()
        return [x / 32768.0 for x in a]


class Parler:
    """Indic Parler-TTS: a named speaker plus a plain-words style description (pace, clarity)."""

    def __init__(self, models: Path, device: str, verify: bool):
        self.models, self.verify, self.dev, self.m = models, verify, _device(device), None
        self.rate = int(V.catalogue()["engines"]["parler"]["sample_rate"])

    def _load(self, name: str):
        if self.m is None:
            _not_ready("parler", name, self.models, self.verify)
            offline_env()
            from parler_tts import ParlerTTSForConditionalGeneration
            from transformers import AutoTokenizer
            p = V.catalogue()["engines"]["parler"]
            root, troot = self.models / p["id"], self.models / p["tokenizer"]["id"]
            # Local folders only (no Hub access); every file was SHA-checked against the pinned revision first.
            model = ParlerTTSForConditionalGeneration.from_pretrained(str(root), local_files_only=True).to(self.dev)  # nosec B615
            tok = AutoTokenizer.from_pretrained(str(root), local_files_only=True)  # nosec B615
            desc_tok = AutoTokenizer.from_pretrained(str(troot), local_files_only=True)  # nosec B615
            self.m = (model, tok, desc_tok)
            self.rate = int(getattr(model.config, "sampling_rate", self.rate))
        return self.m

    def say(self, name: str, speaker, text: str, speed: float) -> list[float]:
        model, tok, dtok = self._load(name)
        pace = "slowly" if speed < 0.9 else "quickly" if speed > 1.15 else "at a moderate pace"
        desc = V.catalogue()["engines"]["parler"]["style"].format(voice=name, pace=pace)
        d = dtok(desc, return_tensors="pt").to(self.dev)
        out: list[float] = []
        for piece in _chunks(text, 200):
            t = tok(piece, return_tensors="pt").to(self.dev)
            gen = model.generate(input_ids=d.input_ids, attention_mask=d.attention_mask,
                                 prompt_input_ids=t.input_ids, prompt_attention_mask=t.attention_mask)
            out += to_floats(gen) + [0.0] * int(self.rate * 0.15)
        return out


ENGINE_CLASSES = {"kokoro": Kokoro, "canora": Canora, "piper": Piper, "parler": Parler}  # legacy dispatch


def engine_class(engine: str):
    """The adapter class for a voice engine, after the licence gate (data/engine_registry.json).
    MEWLITH_ENGINE_REGISTRY=legacy uses the built-in ENGINE_CLASSES; the gate runs either way."""
    try:
        R.check(engine)
        cls = ENGINE_CLASSES.get(engine) if R.mode() == "legacy" else R.resolve(engine)
    except R.LicenceRefused as exc:
        die(f"licence gate: {exc}", NO_ENGINE)
    if cls is None:
        die(f"no voice engine adapter for '{engine}'", NO_ENGINE)
    return cls


def resample(samples: list[float], src: int, dst: int) -> list[float]:
    """Linear resampling (lines from engines with different rates share one file)."""
    if src == dst or not samples:
        return samples
    n = max(1, int(round(len(samples) * dst / src)))
    step = (len(samples) - 1) / max(1, n - 1)
    out = []
    for i in range(n):
        x = i * step
        j = int(x)
        f = x - j
        b = samples[j + 1] if j + 1 < len(samples) else samples[j]
        out.append(samples[j] * (1 - f) + b * f)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models-dir")
    ap.add_argument("--shotlist"); ap.add_argument("--audio-dir"); ap.add_argument("--style-bible")
    ap.add_argument("--shot", action="append", default=[])
    ap.add_argument("--text-file"); ap.add_argument("--text", help="the narration itself (instead of --text-file)")
    ap.add_argument("--lang"); ap.add_argument("--out")
    ap.add_argument("--voice", default="")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    ap.add_argument("--gap", type=float, default=0.25, help="silence between lines of one shot (s)")
    ap.add_argument("--credits"); ap.add_argument("--check", action="store_true"); ap.add_argument("--verify", action="store_true")
    ap.add_argument("--pronounce", default="", help="JSON pronunciation file (overrides the bundled lexicon; script/pronunciations.json in the project is also loaded when --shotlist is used)")
    ap.add_argument("--voices", action="store_true", help="list languages, accents and voices (the accent picker)")
    a = ap.parse_args()
    if a.voices:
        print(picker(a.lang or ""))
        return 0
    if not a.models_dir:
        die("--models-dir is required")
    if not 0.5 <= a.speed <= 2.0:
        die("speed: 0.5 to 2.0")
    models = Path(a.models_dir).resolve()  # absolute: Piper runs in its own temp folder
    bible = json.loads(Path(a.style_bible).read_text(encoding="utf-8")) if a.style_bible else None
    try:
        lex = load_lexicon(a.shotlist, a.pronounce or None)
    except (OSError, ValueError) as exc:
        die(f"pronunciation file: {exc}")

    jobs: list[dict] = []  # one output file each: {"target", "shot", "lines"}
    if a.text_file or a.text:
        if not (a.lang and a.out):
            die("--text/--text-file needs --lang and --out")
        text = (a.text if a.text else Path(a.text_file).read_text(encoding="utf-8")).strip()
        if not text:
            die("the text file is empty")
        jobs.append({"target": a.out, "shot": "", "lines": [{"speaker": "narration", "lang": a.lang, "text": text, "voice": a.voice}]})
    elif a.shotlist:
        if not a.audio_dir:
            die("--shotlist needs --audio-dir")
        sl = json.loads(Path(a.shotlist).read_text(encoding="utf-8"))
        want = set(a.shot)
        for sc in sl["scenes"]:
            for sh in sc["shots"]:
                if want and sh["shot_id"] not in want:
                    continue
                ls = lines_of(sh)
                if ls:
                    jobs.append({"target": str(Path(a.audio_dir) / f"{sh['shot_id']}_vo.wav"), "shot": sh["shot_id"], "lines": ls})
        if want - {j["shot"] for j in jobs}:
            die("no spoken line in shot(s): " + ", ".join(sorted(want - {j["shot"] for j in jobs})))
    else:
        die("give --shotlist + --audio-dir, or --text-file + --lang + --out")

    ready, other = [], []
    for j in jobs:
        plan = [(ln, route(ln, bible, a.voice if not j["shot"] or _same_language(a.voice, ln["lang"]) else "", models))
                for ln in j["lines"]]
        if all("other" not in r for _, r in plan):
            ready.append((j, plan))
        else:  # a shot is voiced whole or not at all: never half a shot in a wrong voice
            other += [{**ln, "shot": j["shot"], "target": j["target"], "why": r["other"]} for ln, r in plan if "other" in r]

    for j, plan in ready:
        desc = "; ".join(f"{r['locale']} {V.voice_id(r['engine'], r['name'], r['speaker'])}"
                         + (f" [FALLBACK {r['fallback']['from']}->{r['fallback']['to']}: {r['fallback']['note']}]" if r.get("fallback") else "")
                         for _, r in plan)
        print(f"{'PLAN' if a.check else 'VOICE'} {j['shot'] or 'narration'} -> {j['target']} ({desc})")
    for it in other:
        print(f"OTHER {it['shot'] or 'narration'} {it['lang']}: {it['why']}")
    if a.check:
        if other:
            print("\n" + fallback(other))
        return NOT_COVERED if other else 0

    made, engines = [], {}
    for j, plan in ready:
        parts: list[tuple[list[float], int]] = []
        for ln, r in plan:
            e = r["engine"]
            if e not in engines:
                engines[e] = engine_class(e)(models, a.device, a.verify)
            eng = engines[e]
            try:
                spoken = pronounce(ln["text"], lex, engine=e)
                samples = eng.say(r["name"], r["speaker"], spoken, a.speed)
            except SystemExit:
                raise
            except Exception as exc:  # noqa: BLE001 - reported with its own exit code
                die(f"{e} failed while speaking {j['shot'] or 'the narration'} ({type(exc).__name__}: {str(exc)[:300]})", ENGINE_FAILED)
            if not samples:
                die(f"{e} returned no audio for: {ln['text'][:60]}", ENGINE_FAILED)
            parts.append((samples, eng.rate))
        rate = max(r for _, r in parts)
        out: list[float] = []
        for n, (samples, r) in enumerate(parts):
            if n:
                out += [0.0] * int(rate * max(0.0, a.gap))
            out += resample(samples, r, rate)
        secs = write_wav(Path(j["target"]), out, rate)
        made.append((j, plan, secs))
        devs = sorted({getattr(engines[r["engine"]], "dev", "cpu") for _, r in plan})
        print(f"OK {j['target']}  {secs:.2f}s  ({', '.join(devs)})")
    if made and a.credits:
        used = sorted({(r["engine"], r["name"]) for _, plan, _ in made for _, r in plan})
        with Path(a.credits).open("a", encoding="utf-8") as fh:
            for e, n in used:
                fh.write(f"\n- AI-generated voice-over: {V.credit(e, n)}\n")
    if other:
        print("\n" + fallback(other))
        return NOT_COVERED
    return 0


if __name__ == "__main__":
    sys.exit(main())
