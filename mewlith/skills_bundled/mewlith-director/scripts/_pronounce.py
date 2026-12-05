"""Pronunciation lexicon: names, brands and places are spoken correctly; captions keep the spelling.

Built-in defaults cover only the product's own words (Mewlith, AutoMoto, Mew). Each person keeps their
own list in the Mewlith data folder (~/.mewlith/director/pronunciations.json) and may add a per-project
list (script/pronunciations.json). A --pronounce FILE overrides both.

Kokoro (English) gets Misaki phoneme markup when IPA is given, e.g. [Mewlith](/ˈmjuːlɪθ/). Every other
engine, and Kokoro when only a respelling is given (NAY-oh), uses the plain respelling. Works in any
language the voices cover. Nothing here is voice cloning.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

BUNDLE = Path(__file__).resolve().parent.parent / "data" / "pronunciations.json"
MARKED = re.compile(r"\[[^\]]+\]\([^)]*\)")
IPA_MARK = re.compile(r"^/.+/")
IPA_CHARS = set("ːɪʊɑæəʃθðʒŋˈˌɔɚʌɒɛɐɨɵɣħʕʔʰʲʷ̩")

# Words we never offer as "likely names" when scanning a shot list.
STOP = frozenset("""
    a an the and or of to in on for with from by at as is was are were be been being
    this that these those it its i we you he she they my our your their me us him her them
    not no yes ok if then so but than too very just also only all any each
    hello hi hey thanks thank please well now today
    shot scene action voice music caption video audio image still clip
    director project script title intro outro end card brand
    january february march april may june july august september october november december
    monday tuesday wednesday thursday friday saturday sunday
""".split())

# Product / technical words that are not personal names (still may be in the built-in lexicon).
SKIP_SUGGEST = STOP | frozenset("""
    mewlith automoto mew lu fs lufs srt wav mp4 json gpu cpu tts kokoro piper canora
    parler whisper flux wan apache commercial licence license
""".split())


class Entry:
    __slots__ = ("word", "hint", "ipa", "kokoro", "respell", "spoken", "heard")

    def __init__(self, raw: dict):
        self.word = str(raw.get("word") or "").strip()
        if not self.word:
            raise ValueError("each pronunciation entry needs a word")
        self.hint = str(raw.get("hint") or "")
        self.ipa = str(raw.get("ipa") or "")
        self.kokoro = str(raw.get("kokoro") or "").strip()
        self.respell = str(raw.get("respell") or "").strip()
        # spoken=True: kokoro/respell already is the full replacement (a phrase or a marked string)
        self.spoken = bool(raw.get("spoken"))
        self.heard = [str(x).strip() for x in (raw.get("heard") or []) if str(x).strip()]

    def key(self) -> str:
        return self.word.casefold()

    def as_dict(self) -> dict:
        d = {"word": self.word}
        for k in ("hint", "ipa", "kokoro", "respell"):
            v = getattr(self, k)
            if v:
                d[k] = v
        if self.spoken:
            d["spoken"] = True
        if self.heard:
            d["heard"] = self.heard
        return d


def looks_like_ipa(text: str) -> bool:
    s = text.strip()
    if len(s) >= 3 and s.startswith("/") and s.endswith("/"):
        return True
    return any(c in IPA_CHARS for c in s)


def entry_from_say(word: str, say: str, *, ipa: str = "") -> Entry:
    """Build an entry from a respelling (NAY-oh) or IPA (/ˈneɪoʊ/), optional extra IPA."""
    word, say, ipa = word.strip(), (say or "").strip(), (ipa or "").strip()
    if not word:
        raise ValueError("word is required")
    raw: dict = {"word": word}
    if ipa or looks_like_ipa(say):
        form = ipa or say
        if not (form.startswith("/") and form.endswith("/")):
            form = "/" + form.strip("/") + "/"
        raw["ipa"] = raw["kokoro"] = form
        raw["hint"] = say if say and not looks_like_ipa(say) else form
        if say and not looks_like_ipa(say):
            raw["respell"] = say
    elif say:
        raw["respell"] = raw["hint"] = say
    else:
        raise ValueError("give a respelling (NAY-oh) or IPA (/ˈneɪoʊ/)")
    return Entry(raw)


def _read_entries(path: Path) -> list[Entry]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("entries", data) if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError(f"{path}: expected an object with an 'entries' list")
    return [Entry(raw) for raw in rows]


def _write_entries(path: Path, entries: list[Entry], *, note: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"note": note, "entries": [e.as_dict() for e in entries]}
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(*paths: Path | str | None) -> list[Entry]:
    """Bundled defaults, then each file in order (later files win by word, case-insensitive)."""
    files = [BUNDLE, *[Path(p) for p in paths if p]]
    by: dict[str, Entry] = {}
    for f in files:
        if not f.is_file():
            raise FileNotFoundError(str(f))
        for e in _read_entries(f):
            by[e.key()] = e
    return list(by.values())


def user_file() -> Path:
    """The person's global list, in the Mewlith data folder (never in the app repo)."""
    explicit = (os.environ.get("MEWLITH_DATA_DIR") or "").strip()
    if explicit:
        return Path(explicit).expanduser() / "director" / "pronunciations.json"
    try:
        from mewlith import home
        return home.home() / "director" / "pronunciations.json"
    except Exception:
        return Path.home() / ".mewlith" / "director" / "pronunciations.json"


def project_path(shotlist: Path | str | None) -> Path | None:
    """script/pronunciations.json next to the shot list (may not exist yet)."""
    if not shotlist:
        return None
    return Path(shotlist).expanduser().resolve().parent / "pronunciations.json"


def project_file(shotlist: Path | str | None) -> Path | None:
    p = project_path(shotlist)
    return p if p and p.is_file() else None


def store_path(scope: str, shotlist: Path | str | None = None) -> Path:
    if scope == "project":
        p = project_path(shotlist)
        if p is None:
            raise ValueError("scope=project needs a shot list (script/shotlist.json)")
        return p
    if scope != "user":
        raise ValueError("scope: user or project")
    return user_file()


def lexicon(shotlist: Path | str | None = None, pronounce: Path | str | None = None) -> list[Entry]:
    extra = [p for p in (user_file(), project_file(shotlist), Path(pronounce) if pronounce else None) if p and Path(p).is_file()]
    return load(*extra)


def add(word: str, say: str, *, ipa: str = "", scope: str = "user", shotlist: Path | str | None = None) -> Entry:
    path = store_path(scope, shotlist)
    entry = entry_from_say(word, say, ipa=ipa)
    rows = [e for e in _read_entries(path) if e.key() != entry.key()]
    rows.append(entry)
    note = ("Your pronunciations (names, brands, places). Captions keep the original spelling. "
            "Built-in product words live in the app; this file is yours.")
    _write_entries(path, rows, note=note)
    return entry


def remove(word: str, *, scope: str = "user", shotlist: Path | str | None = None) -> bool:
    path = store_path(scope, shotlist)
    rows = _read_entries(path)
    keep = [e for e in rows if e.key() != word.casefold()]
    if len(keep) == len(rows):
        return False
    note = "Your pronunciations (names, brands, places). Captions keep the original spelling."
    _write_entries(path, keep, note=note)
    return True


def bundled_keys() -> set[str]:
    return {e.key() for e in _read_entries(BUNDLE)}


def _pattern(word: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)(" + re.escape(word) + r")((?:['’]s)?)(?!\w)", re.IGNORECASE | re.UNICODE)


def _kokoro_repl(entry: Entry, word: str, tail: str) -> str:
    if entry.spoken:
        return (entry.kokoro or entry.respell) + tail
    if entry.kokoro.startswith("/") and entry.kokoro.endswith("/") and not entry.kokoro.startswith("/["):
        return f"[{word}]({entry.kokoro}){tail}"
    if entry.kokoro.startswith("["):
        return entry.kokoro + tail
    if entry.kokoro:
        return f"[{word}](/{entry.kokoro.strip('/')}/){tail}"
    if entry.respell:
        return entry.respell + tail
    return word + tail


def _respell_repl(entry: Entry, word: str, tail: str) -> str:
    return (entry.respell or entry.word) + tail


def apply(text: str, entries: list[Entry], *, engine: str = "kokoro") -> str:
    """Rewrite spoken text. Captions should keep the original: pass the un-rewritten line to the glossary."""
    if not text or not entries:
        return text
    ordered = sorted(entries, key=lambda e: len(e.word), reverse=True)
    use_kokoro = engine == "kokoro"

    def sub_one(chunk: str, e: Entry) -> str:
        if (use_kokoro and not (e.kokoro or e.respell)) or (not use_kokoro and not e.respell):
            return chunk

        def sub(m: re.Match[str], e=e) -> str:
            if use_kokoro:
                return _kokoro_repl(e, m.group(1), m.group(2))
            return _respell_repl(e, m.group(1), m.group(2))

        return _pattern(e.word).sub(sub, chunk)

    out = text
    for e in ordered:
        parts: list[str] = []
        i = 0
        for m in MARKED.finditer(out):
            parts.append(sub_one(out[i:m.start()], e))
            parts.append(m.group(0))
            i = m.end()
        parts.append(sub_one(out[i:], e))
        out = "".join(parts)
    return out


def glossary_text(entries: list[Entry]) -> str:
    """A transcribe.py --glossary file: preferred spellings plus 'heard => Right' fix-ups."""
    lines = ["# From the pronunciation lexicon: captions keep these spellings."]
    seen: set[str] = set()
    for e in entries:
        for term in (e.word, *e.heard):
            if term.casefold() == e.word.casefold():
                if e.word not in seen:
                    lines.append(e.word)
                    seen.add(e.word)
            else:
                line = f"{term} => {e.word}"
                if line not in seen:
                    lines.append(line)
                    seen.add(line)
    return "\n".join(lines) + "\n"


# -- suggestions from a shot list -----------------------------------------------------------------
_LATIN_NAME = re.compile(r"\b[A-Z][a-z]+(?:[’'-][A-Z]?[a-z]+)*(?:\s+[A-Z][a-z]+(?:[’'-][A-Z]?[a-z]+)*)*\b")
_SCRIPT_CHAR = re.compile(r"[\u0400-\u04FF\u0600-\u06FF\u0900-\u097F\u0980-\u09FF\u0A80-\u0AFF"
                          r"\u0B00-\u0B7F\u0C00-\u0C7F\u0C80-\u0CFF\u0D00-\u0D7F\u0E00-\u0E7F"
                          r"\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]")


_SPLIT_PUNCT = re.compile(r"[\s,.;:!?؟।、。'\"()\[\]{}]+")


def _lines_of_shotlist(sl: dict) -> list[str]:
    out: list[str] = []
    for sc in sl.get("scenes") or []:
        for sh in sc.get("shots") or []:
            vo = sh.get("vo") or {}
            if isinstance(vo, dict) and vo.get("text"):
                out.append(str(vo["text"]))
            for d in sh.get("dialogue") or []:
                if isinstance(d, dict) and d.get("text"):
                    out.append(str(d["text"]))
            for key in ("action", "image_prompt"):
                if sh.get(key):
                    out.append(str(sh[key]))
    return out


def suggest(texts: list[str], entries: list[Entry] | None = None) -> list[dict]:
    """Likely names or brands in the given lines (capitalised phrases, or words in another script)."""
    known = {e.key() for e in (entries or [])} | SKIP_SUGGEST
    counts: dict[str, dict] = {}
    for text in texts:
        def sentence_start(idx: int) -> bool:
            i = idx
            while i > 0 and text[i - 1].isspace():
                i -= 1
            return i == 0 or text[i - 1] in ".!?؟।\n"

        for m in _LATIN_NAME.finditer(text or ""):
            phrase = re.sub(r"\s+", " ", m.group(0)).strip()
            # Drop a leading article that was capitalised at the start of a sentence: "The shop"
            words = phrase.split()
            if words and words[0].casefold() in STOP:
                words = words[1:]
                phrase = " ".join(words)
            if not phrase or phrase.casefold() in known or all(w.casefold() in STOP for w in words):
                continue
            if len(phrase) < 3:
                continue
            if len(words) == 1 and sentence_start(m.start()):
                continue
            rec = counts.setdefault(phrase.casefold(), {"word": phrase, "why": "capitalised", "count": 0})
            rec["count"] += 1
            # Prefer the typography first seen if it's not ALL CAPS
            if rec["word"].isupper() and not phrase.isupper():
                rec["word"] = phrase
        # Split on whitespace and punctuation only, so combining marks (Bangla/Hindi/Arabic)
        # stay attached to the word. A "word character" regex would split them apart.
        for tok in _SPLIT_PUNCT.split(text or ""):
            w = tok.strip("-–—")
            if len(w) < 2 or w.casefold() in known:
                continue
            if not _SCRIPT_CHAR.search(w) or re.search(r"[A-Za-z]", w):
                continue
            rec = counts.setdefault(w.casefold(), {"word": w, "why": "name in another script", "count": 0})
            rec["count"] += 1
    return sorted(counts.values(), key=lambda r: (-r["count"], r["word"].casefold()))


def suggest_shotlist(shotlist: Path | str, entries: list[Entry] | None = None) -> list[dict]:
    sl = json.loads(Path(shotlist).read_text(encoding="utf-8"))
    return suggest(_lines_of_shotlist(sl), entries if entries is not None else lexicon(shotlist))


def format_list(entries: list[Entry], *, bundled: set[str] | None = None) -> str:
    bundled = bundled if bundled is not None else bundled_keys()
    if not entries:
        return "No pronunciations yet. Add one with director_pronounce (a respelling such as NAY-oh, or IPA)."
    lines = ["# Pronunciations", ""]
    own = [e for e in entries if e.key() not in bundled]
    product = [e for e in entries if e.key() in bundled]
    if product:
        lines.append("## Product words (built in)")
        for e in product:
            how = e.hint or e.respell or e.ipa or e.kokoro
            lines.append(f"- {e.word} — {how}")
        lines.append("")
    if own:
        lines.append("## Your words")
        for e in own:
            how = e.hint or e.respell or e.ipa or e.kokoro
            lines.append(f"- {e.word} — {how}")
        lines.append("")
    else:
        lines.append("Your list is empty. Add a name, brand or place with director_pronounce "
                     "(saved in your Mewlith data folder, not in the app).")
    return "\n".join(lines).rstrip() + "\n"
