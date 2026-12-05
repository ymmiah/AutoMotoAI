# Languages and scripts (captions, fonts, voices)

Director works in any language the person writes. Three things depend on the language: how captions are drawn, which voice can speak it, and what the text must not be rewritten from memory.

## Captions: script, font, line breaks, direction
`director_burn_captions` finds the writing system(s) in the caption file, picks a font that **really covers** the characters (Noto first; any other installed covering font next) and stops with the Noto font to install when none does: never tofu boxes.

| Script (languages) | Noto family tried first | Line length | Notes |
|---|---|---|---|
| Latin (English, Spanish, French, Vietnamese, ...) | Noto Sans | ~32 | |
| Cyrillic (Russian, Ukrainian, Bulgarian, ...), Greek | Noto Sans | ~30 | |
| Arabic, Persian, Pashto (`ar`, `fa`) / **Urdu** (`ur`) | Noto Naskh Arabic / Noto Sans Arabic; Urdu: Noto Nastaliq Urdu first | ~28 / ~26 | right-to-left; pass `lang: ur` so Urdu uses Nastaliq |
| Hebrew (`he`) | Noto Sans Hebrew | ~30 | right-to-left |
| Devanagari (Hindi, Marathi, Nepali) | Noto Sans Devanagari | ~28 | conjuncts need harfbuzz |
| Bengali (Bangla, Assamese) | Noto Sans Bengali | ~28 | |
| Gurmukhi, Gujarati, Oriya | Noto Sans Gurmukhi / Gujarati / Oriya | ~28 | |
| Tamil, Telugu, Kannada, Malayalam, Sinhala | Noto Sans <name> | ~26-28 | |
| Thai, Lao, Khmer, Myanmar | Noto Sans <name> | ~26 | **no spaces between words**: breaks between characters |
| Chinese (`zh-Hans`, `zh-Hant`), Japanese (`ja`), Korean (`ko`) | Noto Sans SC / TC / JP / KR (the distro name "Noto Sans CJK ..." also works) | **~16 full-width characters** (Korean ~18) | no spaces; closing punctuation never starts a line |
| Ethiopic (Amharic, Tigrinya), Armenian, Georgian, Tibetan | Noto Sans <name> | ~24-30 | |

- **Han characters are shared** by Chinese, Japanese and Korean: always pass `lang` (`zh-Hans`, `zh-Hant`, `ja`, `ko`) unless kana or hangul is present.
- **Right-to-left:** libass applies the Unicode bidi algorithm; the tool adds a right-to-left mark so lines that start with a number or a Latin word keep the right direction. **Always look at the `grab` frame** for RTL and Indic scripts before delivering.
- **Mixed scripts** (e.g. Arabic with a Latin brand name): the tool checks a font for each script and hands libass all of them.
- The font install message names the free font and links its Google Fonts page (SIL Open Font License). On Linux the package is usually `fonts-noto-*`; `fonts-noto-cjk` for CJK.
- Wrapping is per cue and keeps every word (it squeezes overflow into line 2 instead of dropping text): split long CJK cues at sentence ends before burning.

## Voices (TTS) and transcription
Run `director_tts_voices` (or read the table in section `models`, "Voice coverage") for the language you need. Rules:
- A voice is only a default if its **licence** allows commercial use worldwide. Piper licences are **per voice**.
- **When no open voice exists** the director says so and offers: subtitles only, a voice-over the person records (their own, or with a consent record), or a hosted voice service of the person's choosing (section `providers`, with the plan's commercial terms). It never pretends a standard voice is a dialect, and never uses a non-commercial model.
- Transcription for captions: faster-whisper (MIT) covers about 99 languages; `director_transcribe` sizes cues per script. Narration: `director_voices` lists every language and accent with its local stock voices (Kokoro, Canora, Piper voices, Indic Parler-TTS) and an honest status; accents with no licensed local voice (Arabic dialects other than MSA, Canadian French ...) get copyable lines and free-first voice options (`director_voice_options`), never a voice from the wrong language or accent.
- Captions in your own words: `director_transcribe align_script=<script.txt>` writes the captions from the script (exact spelling of names and brands) timed by the speech; `hand_cues=true` makes each script line one caption with ` / ` as the line break. `glossary=<file>` (one brand word per line, or `heard => Right`) primes Whisper and fixes near-misses. `director_burn_captions` keeps the line breaks written in the .srt.

## Text that must not be generated from memory
Religious or sacred text of any faith (Qur'an, Hadith, Bible, Torah, Vedas, Gita, Guru Granth Sahib, Tripitaka, ...) must come verbatim from the person with its reference (`religious_text` in the shot list). The same goes for quotations, legal text and anything where a wrong word matters: ask for the source text.

## The app's own interface
The Mewlith app has no translation mechanism yet: tool names and labels are English. Reply to the person in their language; the files you produce follow the brief's languages.
