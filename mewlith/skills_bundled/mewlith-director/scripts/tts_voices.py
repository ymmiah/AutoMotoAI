#!/usr/bin/env python3
"""Which commercially usable open voice covers a language? Honest answer, per language.

Usage: tts_voices.py <language code>   |   tts_voices.py --table      e.g. bn  |  ur  |  pt  |  zh  |  en_GB
Sources (checked 2026-12-03): Kokoro-82M README (Apache-2.0), Chatterbox Multilingual README (MIT, retired
research), Piper voices (per-voice MODEL_CARD licence -> ../data/piper_voices.tsv). Licences are per voice
for Piper: only the OK rows are safe defaults; SHARE-ALIKE needs a read; EXCLUDE/UNVERIFIED are not defaults.

When no open voice exists the answer says so: use subtitles only, a user-recorded voice-over, or a paid/
hosted voice the person chooses (see providers.py / the providers section) - never a non-commercial model.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "piper_voices.tsv"
KOKORO = {"en": "a (US) / b (UK)", "es": "e", "fr": "f", "hi": "h", "it": "i", "ja": "j", "pt": "p (Brazilian)", "zh": "z (Mandarin)"}
CHATTERBOX = {"ar", "da", "de", "el", "en", "es", "fi", "fr", "he", "hi", "it", "ja", "ko", "ms", "nl", "no", "pl", "pt", "ru", "sv", "sw", "tr", "zh"}
FALLBACK = ("No commercially usable open voice for this language in the default set. Options: (1) captions/subtitles only; "
            "(2) the person records the voice-over (or a friend/colleague with a consent record); (3) a hosted voice service of the "
            "person's choosing - see the providers section for terms; (4) check Piper SHARE-ALIKE/UNVERIFIED voices manually before use.")


def piper_rows() -> list[dict]:
    with DATA.open(encoding="utf-8") as fh:
        lines = [l for l in fh if not l.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))


def coverage(lang: str) -> dict:
    fam = lang.replace("-", "_").split("_")[0].lower()
    voices = [r for r in piper_rows() if r["lang"].split("_")[0] == fam]
    by: dict[str, list[str]] = {}
    for r in voices:
        by.setdefault(r["verdict"], []).append(r["voice"])
    out = {
        "language": fam,
        "kokoro": KOKORO.get(fam),
        "chatterbox_multilingual": fam in CHATTERBOX,
        "piper": {k: sorted(v) for k, v in by.items()},
        "whisper_transcription": "about 99 languages (faster-whisper, MIT; director_transcribe)",
    }
    default_ok = bool(out["kokoro"]) or bool(by.get("OK"))
    out["default_voice_available"] = default_ok
    if default_ok:
        out["advice"] = ""
    elif by.get("SHARE-ALIKE"):
        out["advice"] = ("Only a SHARE-ALIKE Piper voice exists (e.g. " + by["SHARE-ALIKE"][0] + "): commercial use is allowed with credit, but the dataset "
                         "licence is share-alike - read it, credit it in CREDITS.md, and decide whether it fits (the person decides; whether share-alike "
                         "reaches synthesised audio is a legal question). Otherwise: " + FALLBACK[FALLBACK.index("(1)"):])
    else:
        out["advice"] = FALLBACK
    return out


def render(c: dict) -> str:
    lines = [f"Language: {c['language']}"]
    lines.append(f"- Kokoro-82M (Apache-2.0): {'YES, voice prefix ' + c['kokoro'] if c['kokoro'] else 'no'}")
    lines.append(f"- Chatterbox Multilingual (MIT, retired research, consent-gated cloning): {'yes' if c['chatterbox_multilingual'] else 'no'}")
    p = c["piper"]
    if p:
        for k in ("OK", "SHARE-ALIKE", "UNVERIFIED", "EXCLUDE"):
            if p.get(k):
                sample = ", ".join(p[k][:4]) + (f", ... (+{len(p[k]) - 4})" if len(p[k]) > 4 else "")
                lines.append(f"- Piper {k}: {len(p[k])} voice(s): {sample}")
    else:
        lines.append("- Piper: no voice")
    lines.append(f"- Transcription (captions): {c['whisper_transcription']}")
    lines.append("=> " + ("a default voice exists." if c["default_voice_available"] else c["advice"]))
    return "\n".join(lines)


EXTRA_NAMES = {"ms": "Malay"}


def table_md() -> str:
    """Markdown coverage table (pasted into sections/models.md between the TABLE markers; a test keeps them in sync)."""
    rows = piper_rows()
    names = {r["lang"].split("_")[0]: r["language"] for r in rows}
    names.update({k: v for k, v in EXTRA_NAMES.items() if k not in names})
    fams = sorted(set(names) | set(KOKORO) | CHATTERBOX, key=lambda f: names.get(f, f))
    out = ["| Language | Kokoro (Apache-2.0) | Chatterbox Multilingual (MIT) | Piper voices: OK / share-alike / unverified / excluded | Default voice? |", "|---|---|---|---|---|"]
    for f in fams:
        c = coverage(f)
        p = c["piper"]
        n = [len(p.get(k, [])) for k in ("OK", "SHARE-ALIKE", "UNVERIFIED", "EXCLUDE")]
        d = ("yes" if c["default_voice_available"] else "share-alike only" if n[1]
             else "Chatterbox only (retired; cloning needs consent)" if c["chatterbox_multilingual"] else "**no open voice**")
        out.append(f"| {names.get(f, f)} (`{f}`) | {'yes' if c['kokoro'] else '-'} | {'yes' if c['chatterbox_multilingual'] else '-'} | {n[0]} / {n[1]} / {n[2]} / {n[3]} | {d} |")
    return "\n".join(out)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--table"]:
        print(table_md()); return 0
    if not argv:
        print(__doc__, file=sys.stderr); return 2
    print(render(coverage(argv[0]))); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
