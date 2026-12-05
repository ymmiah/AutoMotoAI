# Audio: voice, consented cloning, music, SFX, mix, loudness

> In Mewlith the `director_*` tools run these helpers for you (`scripts/X.py` = `director_X`: validate_shotlist, init_project, assemble, colour_match, make_luts, mix_audio, loudnorm (loudnorm_2pass), burn_captions, brand_mark, qc (qc_check), consent_* (consent_gate)). The command lines are the same helpers for use outside the app.

Licences and URLs for every model named here are in section `models`. Output goes to `audio/` as WAV 48 kHz.

## 1. Voice-over / dialogue (TTS) - default, no cloning
| Language | Engine | How |
|---|---|---|
| Any language/accent marked **local** in `director_voices` (British and American English, Bangla, Hindi, Arabic MSA, French, German, Polish, Romanian, Ukrainian, Spain and Latin American Spanish, Italian, Portuguese, Dutch, Russian, Turkish, Norwegian, Korean, Japanese, Mandarin) | **Kokoro-82M**, **Canora**, **Piper voices**, **Indic Parler-TTS** - stock voices only, each licensed for commercial use (section `models`) | `director_voices` (the accent picker) -> `director_engines` (setup commands) -> `director_models_download engine=kokoro|canora|piper voices=[...]` (asks; pinned SHA-256; Indic Parler: copyable sign-in steps) -> `director_narrate` with `lang` = language or accent (en-GB, es-419, ar ...) and a voice per line as `engine:voice` (`kokoro:bm_george`, `piper:en_GB-alba-medium`, `piper:en_GB-vctk-medium#12`, `canora:zofia`, `parler:Aditi`) in the shot list (`vo.voice`, dialogue `voice`, or the style bible's character voice). A British voice on an en-US line keeps its British pronunciation. Outside: `python3 scripts/narrate.py --voices` lists them; `--models-dir <dir> --shotlist ... --audio-dir audio` voices them. Runs offline once downloaded. |
| Bengali (example of a share-alike-only language) | **Piper `bn_BD-google-medium`** (16 speakers) - voice licence caveat in section `models` (OpenSLR-37 CC-BY-SA-4.0 + CMU) | `piper -m bn_BD-google-medium.onnx -f audio/S01-02_vo.wav < text.txt` (Piper >= 1.5 required by the voice card; run as an external CLI, engine is GPL-3.0). Credit the dataset in CREDITS.md. |
| Accents with no licensed local voice (Egyptian, Levantine, Maghrebi, Iraqi and Gulf Arabic, Canadian French, Urdu, Thai ...) | `director_narrate` does **not** voice these lines: it returns them as copy blocks with free-first options (record it yourself, Azure / Google cloud voices with free tiers, Piper per voice); `director_voice_options(lang, text)` shows the same without writing. Also check `director_tts_voices(lang)` / the "Voice coverage" table in section `models`: it lists, per language, Kokoro, Chatterbox Multilingual and every Piper voice with its **own licence verdict** (OK / share-alike / unverified / excluded) | Same Piper CLI. Arabic: unvocalised text is ambiguous: ask the user for diacritised text for religious text and names. **No open voice** (Urdu, Thai, Georgian, ...): subtitles only, the person records it, or a hosted voice they choose (section `providers`) - say so; never pretend. |
| Dialects without a model (example: Sylheti) | **No open TTS exists** (not verified in any model card). Write the dialogue in the standard script as the person dictates; either they **record it** (their own voice = best result) or use the standard language's TTS and say it is the standard language. Never present it as the dialect. |
| 23 languages | Chatterbox Multilingual (see section `models`; retired research, MIT) | stock voice only unless the consent gate allows cloning; no Bengali or Urdu. |

Per-line tips: write numbers/abbreviations out in the language; split at sentence ends; 1-2 retakes then pick; always listen to the join between lines (clicks, breath, pitch jumps). Leave 0.15-0.3 s of air before/after each VO.
Transcribe the finished VO and diff it against the script: `director_transcribe media=audio/S01-01_vo.wav compare=script/vo.txt` (or `shotlist=`) reports the match and the words not heard; it catches dropped/garbled words in TTS (the cheapest QC).

## 2. Voice cloning - HARD SAFEGUARDS (non-negotiable, not user-overridable)
**What is allowed:** (a) the **user's own voice**, or (b) a person who gave a **recorded consent statement** that is saved in the project. Nothing else. Never clone a public figure, celebrity, politician, a voice from a video/podcast/call someone sent, or "someone who would not mind". If asked: refuse, say why in one line, offer a stock voice (Kokoro/Piper) or a voice actor.

**Procedure (all steps, in order):**
1. **Consent recording** (10-20 s, by the speaker, in their own voice). Template: `templates/consent_statement.md`. It must name the speaker, the purpose/scope, say the AI-voice is allowed, and give the date. Transcribe it with faster-whisper and check the name/scope/date match; if the audio is unclear, do not proceed.
2. **Reference recording** (6-30 s clean speech of the *same* person, no music/background; separate file).
3. Register: `python3 scripts/consent_gate.py register --project <ProjectDir> --speaker "<Name>" --relationship self|consenting-person --statement-audio <consent.wav> --reference-audio <ref.wav> --scope "<what it may be used for>" [--expires YYYY-MM-DD] --statement-text "<transcript>"`. This copies both files into `consent/<speaker>/`, pins their SHA-256 and writes a hash-chained `consent/CONSENT_LOG.jsonl`.
4. **Before every clone render:** `consent_gate.py check --project <ProjectDir> --speaker "<Name>" --reference-audio consent/<speaker>/reference_voice.<ext>`. **Exit code 3 = REFUSED -> do not run the cloner.** Refusal reasons: no record, revoked, expired, reference file changed, statement file changed, log tampered.
5. Clone with **Chatterbox** (built-in Perth watermark on every output) or **OpenVoice V2** (then **apply AudioSeal**; OpenVoice has no built-in watermark). Chatterbox example (README API):
   ```python
   import torchaudio as ta
   from chatterbox.tts_turbo import ChatterboxTurboTTS      # English, 350M. Multilingual: from chatterbox.mtl_tts import ChatterboxMultilingualTTS; .generate(text, language_id="fr", audio_prompt_path=...)
   m = ChatterboxTurboTTS.from_pretrained(device="cuda")   # Nano (110M, CPU ok): from_pretrained(device="cpu", nano=True)
   wav = m.generate("Text to say.", audio_prompt_path="consent/<speaker>/reference_voice.wav")
   ta.save("audio/S01-01_vo.wav", wav, m.sr)
   ```
6. **Log each output:** `consent_gate.py log-output --project <ProjectDir> --speaker "<Name>" --output audio/S01-01_vo.wav --engine chatterbox --watermarked yes`. (It refuses `--watermarked no`.) Verify the watermark is really there (Perth: `perth.PerthImplicitWatermarker().get_watermark(audio, sample_rate=sr)` -> 1.0 = present, per the Chatterbox README) before saying "yes".
7. **Disclose:** CREDITS.md + video description: "AI-generated voice of <name>, used with their consent." If the speaker is not the user, never put words in their mouth they did not approve: show them the script.
8. Revocation: `consent_gate.py revoke ...`; delete clone outputs on request.

**Limits to say out loud:** `consent_gate.py` proves a consent file exists and was not altered; it cannot hear whose voice is on a recording, so step 1's listen/transcribe check is the assistant's job. **Chatterbox does not support Bengali or Urdu**; Bangla clone = Piper Bangla base voice -> OpenVoice V2 tone-colour conversion (README claims cross-lingual zero-shot; **untested here**: do a short sample and let the speaker approve it before the full film).
Also never use clone output for deception (fake calls, endorsements, impersonation, scams).

## 3. Music
- **ACE-Step** (v1 Apache-2.0 / v1.5 MIT): text prompt (+ lyrics) -> track. Prompt as tags: genre, mood, tempo (BPM), instruments, "instrumental" if no vocals. Generate 3 seeds, pick one (outputs are seed-sensitive). Keep it **instrumental under dialogue** (card: vocals are coarse). Length: make 20-30 s loops that end cleanly, or one full-length bed; avoid >5 min (card: coherence drops).
- Library fallback (no GPU): CC0 music (openfilm `music-search`, Freesound CC0, Internet Archive PD). Log in CREDITS.md. Never use copyrighted tracks.
- Music cues come from the shot list `music_cue` (start / continue / stop / duck). Files: `audio/music/<cue id>.wav`.

## 4. SFX
Order: (1) CC0 library; (2) FFmpeg-synthesised foley; (3) Stable Audio Open only under its conditions (section `models`). FFmpeg foley recipes:
```bash
# whoosh (0.6 s): filtered noise swell
ffmpeg -f lavfi -i "anoisesrc=d=0.6:c=pink:a=0.6" -af "highpass=f=300,lowpass=f=6000,afade=t=in:d=0.25,afade=t=out:st=0.25:d=0.35" whoosh.wav
# soft UI chime
ffmpeg -f lavfi -i "sine=f=880:d=0.5" -af "afade=t=out:st=0.05:d=0.45,volume=0.4" chime.wav
# riser (2 s): sweep + noise
ffmpeg -f lavfi -i "sine=f=200:d=2" -f lavfi -i "anoisesrc=d=2:c=white:a=0.2" -filter_complex "[0]vibrato=f=6:d=0.5,afade=t=in:d=2[a];[1]highpass=f=2000,afade=t=in:d=2[b];[a][b]amix=inputs=2:normalize=0" riser.wav
```
Name files `<shot_id>_sfx<N>.wav` in shot-list order so `mix_audio.py` places them at `start + at_s`.

## 5. Mix chain (`scripts/mix_audio.py`, `director_mix_audio`)
One narration file instead of per-shot files: `narration=audio/narration.wav narration_at=0.5` (no shot list needed). Add `platform=tiktok` (or `preset=social`) to land the mix on that loudness in the same step (two-pass, verified).

```bash
python3 scripts/mix_audio.py --shotlist shotlist.json --timeline edit/rough.mp4.timeline.json \
        --audio-dir audio --music audio/music/M1.wav --out audio/mix.wav --stems audio/stems
```
VO: high-pass 80 Hz -> `afftdn` light denoise -> compressor 2.5:1. Music: fade, -16 dB bed, **ducked by exactly `--duck-db` under speech** (default 12; `duck_db` in `director_mix_audio`): the speech spans are found in the voice files and a smooth envelope (attack `--duck-attack` 0.12 s, release `--duck-release` 0.45 s) is multiplied into the music, so the depth does not depend on how loud the voice is. The spans and depth are written to `<mix>.ducking.json`. `--duck-mode sidechain` keeps the older compressor (`--duck-ratio`). SFX at exact times. Sum with `amix normalize=0`, `alimiter`. Dirty room recordings: run Demucs first (`demucs --two-stems=vocals file.wav`) and use the vocals stem. De-ess harsh TTS with `deesser` if "s" sounds hiss.
Duck depth: measured exactly as asked on a synthetic test (12 dB asked -> 12.0 dB). Sidechain mode still depends on the VO level (about 7-13 dB). Still listen: very quiet speech under a busy track may want 15-18 dB.

## 6. Loudness (`scripts/loudnorm_2pass.py`)
Two-pass EBU R128 with `linear=true`, then re-measure: **-14 LUFS / -1 dBTP** social (default), -16 podcast, -23 broadcast. If peaks leave no headroom for a linear gain, the script compresses/limits first rather than letting ffmpeg silently fall back to dynamic mode. Run it on the **final mixed video** (video stream is copied). QC re-measures it again (`qc_check.py`).

## 7. Pronunciation lexicon

Stock voices read the product's own words from `data/pronunciations.json` (Mewlith = MEW-lith, /ˈmjuːlɪθ/; AutoMoto; Mew). **People's names, and any other brand or place, are not shipped:** each person keeps their own list.

- Global list: `~/.mewlith/director/pronunciations.json` (in the Mewlith data folder)
- Per project: `script/pronunciations.json` (overrides the global list for that project)
- `director_pronounce` adds, removes or tests a word (`say` = a respelling such as `NAY-oh`, or IPA). `director_pronunciations` lists the list and can suggest names found in a shot list.
- Captions keep the original spelling: the same words are merged into the caption glossary.

Kokoro English uses Misaki phoneme markup when IPA is given (`[Mewlith](/ˈmjuːlɪθ/)`); every other engine, and Kokoro when only a respelling is given, uses the plain respelling. Works in any language the voices cover (including Bangla, Hindi and Arabic). This is not voice cloning.
