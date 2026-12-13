"""Languages for a video: the picker's list, language detection (prompt, script, light offline ID) and honest voice coverage.

Stdlib only, offline, no model. Used by narrate.py (the Sylheti fallback), by the storyboard screen (the language
picker, "Detected: Bangla, English", per-line tags) and by the tests.

Honesty rules (the same as the rest of Director):
* A language is "local" only when the licence-checked voice catalogue (data/voices.json) lists a stock voice for it.
* Sylheti has no open, licensed voice model. It is offered as a clearly labelled fallback: the line is spoken in
  standard Bangla, from Bangla-script text. Syloti Nagri text is never sent to a Bangla voice (it cannot read it).
* The light language ID is a heuristic. Non-Latin scripts are reliable; Latin-script languages are guessed from common
  words and are marked "medium" or "low" confidence. Romanised Bangla ("ami tomake bhalobashi") is recognised and
  flagged: voices need Bangla script.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import _registry as R
import _scripts as S
import _voices as V

CHECKED = "2026-12-11"

# code -> (native name, extra English names / spellings people type). The English name comes from the voice catalogue.
_LANGS: dict[str, tuple[str, tuple[str, ...]]] = {
    "en-GB": ("English (UK)", ("english", "british english", "uk english", "english uk", "ইংরেজি", "ইংরাজি", "ইংলিশ")),
    "en-US": ("English (US)", ("american english", "us english", "english us")),
    "bn": ("বাংলা", ("bangla", "bengali", "bangala", "বাংলা", "বাঙলা")),
    "syl": ("ꠍꠤꠟꠐꠤ / সিলেটি", ("sylheti", "sileti", "silheti", "sylhetti", "সিলেটি", "ꠍꠤꠟꠐꠤ")),
    "hi": ("हिन्दी", ("hindi", "हिन्दी", "हिंदी", "হিন্দি")),
    "ar": ("العربية", ("arabic", "modern standard arabic", "العربية", "আরবি")),
    "ar-SA": ("العربية (السعودية)", ("saudi arabic", "gulf arabic", "khaleeji")),
    "ar-EG": ("العربية (مصر)", ("egyptian arabic", "masri")),
    "ar-LEV": ("العربية (الشام)", ("levantine arabic", "syrian arabic", "lebanese arabic", "jordanian arabic", "palestinian arabic")),
    "ar-MA": ("العربية (المغرب)", ("moroccan arabic", "darija")),
    "ar-IQ": ("العربية (العراق)", ("iraqi arabic",)),
    "fr-FR": ("Français", ("french", "francais", "français", "ফরাসি")),
    "fr-CA": ("Français (Canada)", ("canadian french",)),
    "de-DE": ("Deutsch", ("german", "deutsch")),
    "pl-PL": ("Polski", ("polish", "polski")),
    "ro-RO": ("Română", ("romanian", "română", "romana")),
    "uk-UA": ("Українська", ("ukrainian", "українська")),
    "es-ES": ("Español", ("spanish", "español", "espanol", "castilian")),
    "es-419": ("Español (Latinoamérica)", ("latin american spanish", "mexican spanish")),
    "it": ("Italiano", ("italian", "italiano")),
    "pt-BR": ("Português (Brasil)", ("brazilian portuguese", "portuguese", "português", "portugues")),
    "pt-PT": ("Português (Portugal)", ("european portuguese", "portugal portuguese")),
    "nl": ("Nederlands", ("dutch", "nederlands")),
    "ru": ("Русский", ("russian", "русский")),
    "tr": ("Türkçe", ("turkish", "türkçe", "turkce")),
    "no": ("Norsk", ("norwegian", "norsk")),
    "ko": ("한국어", ("korean", "한국어")),
    "ja": ("日本語", ("japanese", "日本語")),
    "zh": ("中文", ("chinese", "mandarin", "中文", "普通话")),
    # not in the voice catalogue: listed so a person can pick them; they get copy-ready lines, never a fake voice
    "ur": ("اردو", ("urdu", "اردو")),
    "ta": ("தமிழ்", ("tamil", "தமிழ்")),
    "te": ("తెలుగు", ("telugu", "తెలుగు")),
    "mr": ("मराठी", ("marathi", "मराठी")),
    "gu": ("ગુજરાતી", ("gujarati", "ગુજરાતી")),
    "pa": ("ਪੰਜਾਬੀ", ("punjabi", "ਪੰਜਾਬੀ")),
    "ml": ("മലയാളം", ("malayalam", "മലയാളം")),
    "kn": ("ಕನ್ನಡ", ("kannada", "ಕನ್ನಡ")),
    "ne": ("नेपाली", ("nepali", "नेपाली")),
    "si": ("සිංහල", ("sinhala", "sinhalese", "සිංහල")),
    "th": ("ไทย", ("thai", "ไทย")),
    "vi": ("Tiếng Việt", ("vietnamese", "tiếng việt")),
    "id": ("Bahasa Indonesia", ("indonesian", "bahasa indonesia")),
    "fa": ("فارسی", ("persian", "farsi", "فارسی")),
    "he": ("עברית", ("hebrew", "עברית")),
    "sv": ("Svenska", ("swedish", "svenska")),
    "el": ("Ελληνικά", ("greek", "ελληνικά")),
    "cs": ("Čeština", ("czech", "čeština")),
}
_EXTRA_NAMES = {"syl": "Sylheti", "ur": "Urdu", "ta": "Tamil", "te": "Telugu", "mr": "Marathi", "gu": "Gujarati", "pa": "Punjabi",
                "ml": "Malayalam", "kn": "Kannada", "ne": "Nepali", "si": "Sinhala", "th": "Thai", "vi": "Vietnamese",
                "id": "Indonesian", "fa": "Persian", "he": "Hebrew", "sv": "Swedish", "el": "Greek", "cs": "Czech"}
# language code (base) -> the script its text is written in (for the picker and the caption font)
_SCRIPT_OF = {"bn": "bengali", "syl": "sylheti", "hi": "devanagari", "mr": "devanagari", "ne": "devanagari", "ar": "arabic",
              "ur": "urdu", "fa": "arabic", "ru": "cyrillic", "uk": "cyrillic", "el": "greek", "he": "hebrew", "th": "thai",
              "ta": "tamil", "te": "telugu", "gu": "gujarati", "pa": "gurmukhi", "ml": "malayalam", "kn": "kannada",
              "si": "sinhala", "ko": "hangul", "ja": "kana", "zh": "han"}
# script -> the language a text in it is most likely in
_LANG_OF_SCRIPT = {"bengali": "bn", "sylheti": "syl", "devanagari": "hi", "arabic": "ar", "urdu": "ur", "cyrillic": "ru",
                   "greek": "el", "hebrew": "he", "thai": "th", "tamil": "ta", "telugu": "te", "gujarati": "gu",
                   "gurmukhi": "pa", "malayalam": "ml", "kannada": "kn", "sinhala": "si", "hangul": "ko", "kana": "ja", "han": "zh"}
# the catalogue entry a bare language resolves to when nothing more specific was selected
_DEFAULT_LOCALE = {"en": "en-GB", "ar": "ar", "fr": "fr-FR", "de": "de-DE", "pl": "pl-PL", "ro": "ro-RO", "uk": "uk-UA",
                   "es": "es-ES", "pt": "pt-BR", "it": "it", "nl": "nl", "ru": "ru", "tr": "tr", "no": "no", "zh": "zh"}

_STOP: dict[str, str] = {
    "en": "the and is are was were to of in that it for with as this you your be on at by from have has not but they we can will our "
          "what when which about into more out their there one all would make just",
    "fr": "le la les des est une un et en que qui pour dans ce il elle nous vous sont pas plus avec sur au aux du ne se mais ou où "
          "très bonjour merci",
    "de": "der die das und ist nicht ein eine zu den dem mit auf für von sich auch es wir sie ich du wie aber noch nach bei oder "
          "wird sind sehr",
    "es": "el la los las de que y en un una es por con para no se su al lo como más pero sus le ya o este sí porque muy hola gracias",
    "it": "il lo la gli le di che e un una è per con non si su da come più ma sono questo anche ciao grazie molto della",
    "pt": "o a os as de que e um uma é para com não se em por mais mas como foi são muito obrigado olá você também da do",
    "nl": "de het een en van is dat op te in met voor niet zijn ook maar als dit aan er bij door naar wij jij hallo bedankt",
    "tr": "bir ve bu için ile de da çok ne ben sen biz var yok değil gibi daha en mi mı merhaba teşekkür",
    "pl": "i w nie na to się z do że jest jak co ale po tak za od czy przez dla witaj dziękuję",
    "ro": "și în de la un o este pe cu nu să care mai se din pentru sunt dar ce foarte mulțumesc salut",
    "no": "og i er det som en av på for med til ikke den har et vi du jeg om men også fra så hei takk",
    # romanised Bangla ("Banglish"): common words in Latin letters
    "bn-latn": "ami tumi apni amra tomra kemon kemone achho acho achen ache nei ki keno kothay kothaye ekta ekti hobe korbo korechi "
               "bhalo valo dhonnobad dhanyabad shobai sobai ei oi eta ota amar tomar apnar jonno theke shathe sathe khub onek",
}
_STOPSETS = {k: set(v.split()) for k, v in _STOP.items()}
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*", re.UNICODE)
_SENT = re.compile(r"(?<=[.!?\u0964\u06d4\u3002\uff01\uff1f])\s+|\n+")
_URDU_ONLY = set("ٹڈڑںےھ")
_PERSIAN_HINT = set("پچژگ")
_ARABIC_ONLY = set("يكةى")
_UK_ONLY = set("іїєґІЇЄҐ")


def sentences(text: str) -> list[str]:
    return [p.strip() for p in _SENT.split(str(text or "").strip()) if p and p.strip()]


# -- the catalogue ---------------------------------------------------------------------------------
def _names() -> dict[str, str]:
    loc = V.catalogue()["locales"]
    return {code: (loc[code]["name"] if code in loc else _EXTRA_NAMES.get(code, code)) for code in _LANGS}


def catalogue_locales() -> dict[str, Any]:
    return V.catalogue()["locales"]


def known(code: str) -> str | None:
    """The picker code for a typed code or alias ('bn-BD' -> 'bn', 'en' -> 'en-GB'), or None."""
    raw = str(code or "").strip().replace("_", "-")
    if not raw:
        return None
    for c in _LANGS:
        if c.lower() == raw.lower():
            return c
    if raw.lower() in _DEFAULT_LOCALE:  # a bare "en" is British English here, as in the rest of Director
        return _DEFAULT_LOCALE[raw.lower()]
    hit = V.locale(raw)
    if hit and hit[0] in _LANGS:
        return hit[0]
    b = raw.split("-")[0].lower()
    if b in _DEFAULT_LOCALE:
        return _DEFAULT_LOCALE[b]
    return b if b in _LANGS else None


def base(code: str) -> str:
    return str(code or "").replace("_", "-").split("-")[0].lower()


def resolve(code: str, selected: list[str] | None = None) -> str:
    """A bare detected language ('en', 'ar') -> the selected locale with the same base, else the default locale."""
    code = known(code) or code
    for s in selected or []:
        if base(s) == base(code):
            return s
    return _DEFAULT_LOCALE.get(base(code), code) if code not in _LANGS else code


# -- coverage, honestly ------------------------------------------------------------------------------
def engine_info(engine: str) -> dict[str, Any]:
    e = R.entry(engine) or {}
    return {"id": engine, "name": e.get("name", engine), "licence": e.get("licence", ""), "verdict": e.get("verdict", "")}


def fallback_for(lang: str, text: str = "") -> dict[str, Any] | None:
    """The documented fallback for a language that has no voice of its own (today: Sylheti -> standard Bangla)."""
    if base(lang) != "syl":
        return None
    scripts = S.detect(text or "")
    if scripts.get("sylheti", 0) > 0 and scripts.get("bengali", 0) == 0:
        return {"blocked": "This Sylheti line is written in Syloti Nagri (ꠍꠤꠟꠐꠤ). No open voice reads that script, and a Bangla "
                           "voice cannot read it. Write the line in Bangla script (সিলেটি টান) to hear it in standard Bangla, or "
                           "record it yourself."}
    return {"to": "bn", "note": "Sylheti has no open voice model, so this line is spoken in standard Bangla. The words are yours; the "
                                "accent is not Sylheti."}


def _voice_ids(entry: Any) -> list[str]:
    """The voice ids of a catalogue locale entry; anything malformed (no list, a non-text id) is skipped, never raised on."""
    voices = entry.get("voices") if isinstance(entry, dict) else None
    return [v for v in voices if isinstance(v, str)] if isinstance(voices, list) else []


def coverage(code: str) -> dict[str, Any]:
    """What can voice this language, from the catalogue only: nothing is guessed."""
    loc = catalogue_locales()
    code = known(code) or code
    fb = None
    if base(code) == "syl":
        fb = {"to": "bn", "label": "Standard Bangla",
              "note": "No open, licensed Sylheti voice is known (checked " + CHECKED + "). Lines are spoken in standard Bangla from "
                      "Bangla-script text and are labelled as a fallback."}
    entry = loc.get(code)
    engines: dict[str, int] = {}
    for vid in _voice_ids(entry):
        eid = vid.split(":", 1)[0]
        engines[eid] = engines.get(eid, 0) + 1
    status = entry["status"] if entry else ("fallback" if fb else "none")
    row: dict[str, Any] = {"code": code, "status": status, "engines": [{**engine_info(e), "voices": n} for e, n in engines.items()],
                           "fallback": fb}
    if entry:
        note = " ".join(x for x in (entry.get("accents", ""), entry.get("setup", ""), entry.get("note", "")) if x)
        row["note"] = note
    elif fb:
        row["note"] = fb["note"]
    else:
        row["note"] = "No licensed local voice for this language: Director gives copy-ready lines and free options. Nothing is faked."
    row["verified"] = bool(entry)
    return row


def language_list() -> list[dict[str, Any]]:
    names = _names()
    out = []
    for code, (native, aliases) in _LANGS.items():
        cov = coverage(code)
        out.append({"code": code, "name": names[code], "native": native, "script": _SCRIPT_OF.get(base(code), "latin"),
                    "aliases": list(aliases), "status": cov["status"], "engines": cov["engines"], "fallback": cov["fallback"],
                    "note": cov["note"], "verified": cov["verified"]})
    return out


def engine_table() -> dict[str, Any]:
    """Which language each voice engine speaks (from the catalogue), and the engines Mewlith does not use, with the reason."""
    loc = catalogue_locales()
    per: dict[str, list[str]] = {}
    for code, e in loc.items():
        for eid in {v.split(":", 1)[0] for v in _voice_ids(e)}:
            per.setdefault(eid, []).append(code)
    engines = [{**engine_info(eid), "languages": per.get(eid, [])} for eid in V.ENGINES if per.get(eid)]
    reg = R.registry()["engines"]
    refused = [{"id": eid, "name": e.get("name", eid), "licence": e.get("licence", ""),
                "why": "Not used: " + str(e.get("why") or e.get("note") or "its licence does not allow commercial use.")}
               for eid, e in reg.items() if e.get("kind") == "tts" and e.get("verdict") == "EXCLUDE"]
    unverified = [
        {"id": "xtts-v2", "name": "Coqui XTTS-v2", "why": "Not wired in. Its licence (CPML) is non-commercial and the model needs a gated download; Bangla is not in "
                                                       "its documented language list. Unverified here."},
        {"id": "edge-tts", "name": "Edge-TTS", "why": "Not wired in. It is an online service (not an open model) with no licence for reuse, "
                                                      "so it is not offered. Language list unverified here."},
        {"id": "cloud-tts", "name": "Cloud TTS (Google, Azure, ElevenLabs...)", "why": "Not wired in. They need your own key and send your text "
                                                                                       "online; their language lists change, so none is claimed here."},
    ]
    return {"checked": V.catalogue().get("checked"), "engines": engines, "refused": refused, "unverified": unverified}


# -- detection ----------------------------------------------------------------------------------------
_ALIASES: list[tuple[str, str]] | None = None


def _alias_table() -> list[tuple[str, str]]:
    global _ALIASES
    if _ALIASES is None:
        rows = []
        for code, (native, aliases) in _LANGS.items():
            for a in aliases:
                rows.append((a.casefold(), code))
        rows.sort(key=lambda r: -len(r[0]))
        _ALIASES = rows
    return _ALIASES


_SEP = re.compile(r"^\s*(?:,|/|&|\+|ও|এবং|और|\band\b|\bthen\b|\bplus\b|\bor\b|\balong with\b|\bfollowed by\b|\band then\b|\band in\b|\bthen in\b|,\s*and|,\s*then)?\s*(?:\bin\b\s*)?$", re.I)
_CUE = re.compile(r"(?:\b(?:in|into|using|speaking|speak|narrat\w*|voice\w*|languages?|bilingual|trilingual|both|mix(?:ed)?\s+of|"
                  r"switch(?:ing)?\s+between|between)\b\s*[:\-]?\s*(?:the\s+|a\s+|an\s+|both\s+|simple\s+|native\s+)?)$", re.I)
_SUBS = re.compile(r"(?:subtitl\w*|captions?|sub-?titled|transcript\w*|translat\w*)\W*(?:\w+\W+){0,3}$", re.I)
_AFTER = re.compile(r"^\W*(?:[^\W\d_]+\W+){0,2}?(?:video|videos|narration|narrator|voice[\s-]?over|voice|audio|version|script|speech|dialogue|commentary|reel|clip|ভিডিও|ভিডিয়ো|ভয়েস)(?![^\W\d_])", re.I)


def _find(text: str) -> list[dict[str, Any]]:
    low = text.casefold()
    taken = [False] * len(low)
    hits = []
    for alias, code in _alias_table():
        if alias.isascii():
            pat = re.compile(r"(?<![a-z\u00c0-\u024f])" + re.escape(alias) + r"(?![a-z\u00c0-\u024f])")
        else:  # other scripts: not inside a longer word (বাংলা must not match বাংলাদেশ)
            pat = re.compile(r"(?<![\w\u0900-\u0dff])" + re.escape(alias) + r"(?![\w\u0900-\u0dff])")
        for m in pat.finditer(low):
            if any(taken[m.start():m.end()]):
                continue
            for i in range(m.start(), m.end()):
                taken[i] = True
            hits.append({"code": code, "start": m.start(), "end": m.end(), "text": text[m.start():m.end()]})
    hits.sort(key=lambda h: h["start"])
    return hits


def from_prompt(prompt: str) -> dict[str, Any]:
    """Languages a person asked for in words: 'in Bangla and English', 'Bangla / English video', 'narrated in Hindi, then Arabic'.

    Subtitle or caption languages are kept apart (the voice is not in them). A language is only counted when it is cued
    ('in', 'using', 'bilingual'...), chained to a cued one, or listed with another language right before 'video / narration /
    voice-over': so 'a tour of Bangladesh' or 'a Bengali tiger' pick nothing."""
    text = str(prompt or "")
    hits = _find(text)
    keep: set[int] = set()
    subs: set[int] = set()
    for i, h in enumerate(hits):
        before = text[max(0, h["start"] - 60):h["start"]]
        if _SUBS.search(before):
            subs.add(i)
            continue
        if _CUE.search(before):
            keep.add(i)
    changed = True
    while changed:  # a chain "A, B and C" is kept when any link is cued
        changed = False
        for i in range(len(hits) - 1):
            gap = text[hits[i]["end"]:hits[i + 1]["start"]]
            if i in subs or i + 1 in subs or len(gap) > 24 or not _SEP.match(gap):
                continue
            if (i in keep) != (i + 1 in keep):
                keep |= {i, i + 1}
                changed = True
    for i in range(len(hits) - 1):  # "Bangla and English video": two or more listed right before the thing they describe
        if i in keep or i in subs:
            continue
        j = i
        while j + 1 < len(hits) and j + 1 not in subs and len(text[hits[j]["end"]:hits[j + 1]["start"]]) <= 24 and _SEP.match(text[hits[j]["end"]:hits[j + 1]["start"]]):
            j += 1
        alone = not text[:hits[i]["start"]].strip(" .:,-") and not text[hits[j]["end"]:].strip(" .:,-!")  # the whole prompt is the list
        if j > i and (alone or _AFTER.match(text[hits[j]["end"]:hits[j]["end"] + 24])):
            keep |= set(range(i, j + 1))
    voice: list[str] = []
    subtitles: list[str] = []
    for i, h in enumerate(hits):
        if i in keep and h["code"] not in voice:
            voice.append(h["code"])
        elif i in subs and h["code"] not in subtitles:
            subtitles.append(h["code"])
    return {"voice": voice, "subtitles": subtitles, "mentions": [{"lang": h["code"], "text": h["text"]} for h in hits]}


def _latin_scores(words: list[str]) -> dict[str, int]:
    low = [w.casefold() for w in words]
    return {k: sum(1 for w in low if w in v) for k, v in _STOPSETS.items()}


def _script_lang(counts: dict[str, int], text: str) -> str:
    main = max(counts, key=counts.get)
    chars = set(text)
    if main == "arabic":
        if chars & _URDU_ONLY:
            return "ur"
        if chars & _ARABIC_ONLY:
            return "ar"
        if chars & _PERSIAN_HINT:
            return "fa"
        return "ar"
    if main == "cyrillic":
        return "uk" if chars & _UK_ONLY else "ru"
    if main == "kana":
        return "ja"
    if main == "han":
        return "ja" if counts.get("kana") else "zh"
    return _LANG_OF_SCRIPT.get(main, "")


def _main_script(text: str) -> tuple[str, dict[str, int]]:
    counts = S.detect(text)
    return (max(counts, key=counts.get) if counts else "latin"), counts


def detect_segment(text: str, selected: list[str] | None = None, default: str = "en-GB") -> dict[str, Any]:
    """One sentence -> {lang, script, confidence, how}. Script decides for every non-Latin writing system."""
    sel = [known(s) or s for s in (selected or [])]
    counts = S.detect(text)
    if not counts:
        return {"text": text, "lang": resolve(default, sel), "script": "latin", "confidence": "low", "how": "default"}
    main = max(counts, key=counts.get)
    if main != "latin":
        guess = _script_lang(counts, text)
        pick = guess
        if guess in ("hi", "mr", "ne"):  # Devanagari: the one you selected wins
            pick = next((s for s in sel if base(s) in ("hi", "mr", "ne")), "hi")
        elif guess in ("ar", "ur", "fa"):
            pick = next((s for s in sel if base(s) in ("ar", "ur", "fa") and base(s) == guess), guess)
            if base(pick) == "ar":
                pick = next((s for s in sel if base(s) == "ar"), "ar")
        elif guess == "bn" and any(base(c) == "syl" for c in sel) and not any(base(c) == "bn" for c in sel):
            pick = next(c for c in sel if base(c) == "syl")  # Sylheti written in Bangla script, and only Sylheti was picked
        return {"text": text, "lang": pick, "script": main, "confidence": "high", "how": "script"}
    words = _WORD.findall(text)
    scores = _latin_scores(words)
    best = max(scores, key=scores.get)
    n = scores[best]
    if sel:  # prefer a language the person selected when it is a close call
        in_sel = {k: v for k, v in scores.items() if k.split("-")[0] in {base(s) for s in sel} or (k == "bn-latn" and "bn" in {base(s) for s in sel})}
        if in_sel:
            sb = max(in_sel, key=in_sel.get)
            if in_sel[sb] >= 1 and in_sel[sb] >= n - 1:
                best, n = sb, in_sel[sb]
    if n >= 2 or (n >= 1 and len(words) <= 4):
        if best == "bn-latn":
            return {"text": text, "lang": resolve("bn", sel), "script": "latin", "confidence": "medium", "how": "words", "romanised": True}
        return {"text": text, "lang": resolve(best, sel), "script": "latin", "confidence": "high" if n >= 3 else "medium", "how": "words"}
    latin_sel = next((s for s in sel if base(s) in ("en", "fr", "de", "es", "it", "pt", "nl", "tr", "pl", "ro", "no", "id", "vi", "sv", "cs")), "")
    return {"text": text, "lang": latin_sel or resolve(default, sel), "script": "latin", "confidence": "low", "how": "selected" if latin_sel else "default"}


def _token_script(tok: str) -> str:
    for ch in tok:
        s = S._script_of(ord(ch))
        if s:
            return s
    return ""


def split_runs(sentence: str, min_words: int = 2) -> list[str]:
    """Split one sentence that mixes writing systems (Bangla and English) at the script change, keeping short runs attached."""
    toks = sentence.split()
    kinds = [_token_script(t) for t in toks]
    if len({k for k in kinds if k}) < 2:
        return [sentence]
    runs: list[list[Any]] = []
    cur = ""
    for t, k in zip(toks, kinds, strict=True):
        k = k or cur
        if runs and k == cur:
            runs[-1][1].append(t)
        else:
            runs.append([k, [t]])
            cur = k
    merged: list[list[Any]] = []
    for kind, ws in runs:
        if merged and len(ws) < min_words:
            merged[-1][1] += ws
        else:
            merged.append([kind, list(ws)])
    if len(merged) > 1 and len(merged[0][1]) < min_words:
        merged[1][1] = merged[0][1] + merged[1][1]
        merged.pop(0)
    out: list[list[Any]] = []
    for kind, ws in merged:
        if out and out[-1][0] == kind:
            out[-1][1] += ws
        else:
            out.append([kind, ws])
    return [" ".join(ws) for _, ws in out] if len(out) > 1 else [sentence]


def tag_segments(text: str, selected: list[str] | None = None, default: str = "en-GB", split_mixed: bool = True) -> list[dict[str, Any]]:
    """Every sentence (or script run of a mixed sentence) of a script with its language: [{text, lang, script, confidence, how}]."""
    out: list[dict[str, Any]] = []
    for sent in sentences(text):
        for part in (split_runs(sent) if split_mixed else [sent]):
            out.append(detect_segment(part, selected, default))
    return out


def detect(text: str, selected: list[str] | None = None, default: str = "en-GB") -> dict[str, Any]:
    """Everything the screen needs for 'Detected: Bangla, English (change)': the prompt's asked-for languages first, then
    the languages the text itself is written in."""
    asked = from_prompt(text)
    segs = tag_segments(text, selected or asked["voice"] or None, default)
    langs: list[str] = list(asked["voice"])
    source = {c: "prompt" for c in langs}
    written: list[str] = []
    for s in segs:
        c = s["lang"]
        asked_or_picked = any(base(c) == base(x) for x in [*asked["voice"], *(selected or [])])
        if s["how"] == "script" or (s["how"] == "words" and (s["confidence"] == "high" or asked_or_picked)):
            if not any(base(c) == base(x) for x in langs):
                langs.append(c)
                source[c] = "script" if s["how"] == "script" else "words"
            if c not in written:
                written.append(c)
    return {"languages": langs, "source": source, "asked": asked["voice"], "subtitles": asked["subtitles"], "written": written,
            "segments": segs, "romanised": any(s.get("romanised") for s in segs)}


def voice_ok_for(voice: str, lang: str) -> bool:
    """True when a stock voice id belongs to the language (so a whole-video voice is only set on lines it can speak)."""
    try:
        e, n, _ = V.parse(voice)
    except V.VoiceError:
        return False
    return base(lang) in {base(h) for h in V.locales_of(e, n)}


if __name__ == "__main__":  # python scripts/_langs.py "Make a video in Bangla and English"
    import json
    import sys

    print(json.dumps(detect(" ".join(sys.argv[1:])), ensure_ascii=False, indent=1))
