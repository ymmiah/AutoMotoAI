# Director prompt templates

> In Mewlith the `director_*` tools run these helpers for you (`scripts/X.py` = `director_X`: validate_shotlist, init_project, assemble, colour_match, make_luts, mix_audio, loudnorm (loudnorm_2pass), burn_captions, brand_mark, qc (qc_check), consent_* (consent_gate)). The command lines are the same helpers for use outside the app.

Fill the `<angle brackets>`. Output of each step is saved to the project so a later step (or a later session) can re-read it. Keep every artefact **short and concrete**: the shot list is the contract; everything downstream (generation, audio, edit, QC) reads it.

## 0. Brief card (settle in one pass, guess sensible defaults, log assumptions)
```
purpose: <promo | explainer | story | tutorial | ad | social clip>   audience: <who>   platform: <see section `delivery`: YouTube | TikTok/Douyin | Instagram | Facebook | X | LinkedIn | WhatsApp | Bilibili | Kuaishou | VK | broadcast | web>
length: <seconds>   aspect: <from the platform preset; 9:16 | 16:9 | 1:1 | 4:5>   fps: <30 default>   languages: <language codes, e.g. en, es, ar, hi, zh-Hans>
tone: <e.g. warm, urgent, playful>   music mood: <...>   CTA: <...>   brand: <Mewlith | none>   voice: <stock | user's own (consent) | recorded by user>
must include / must avoid: <...>   religious or quoted text on screen: <no | yes - user supplies exact text + reference>
brand mark / logo: <none | text | logo file>   AI label on screen: <start | always | none>
```
Project name -> `Project_Name` (letters/digits/_/- only).

## 1. Logline + treatment  (-> `brief/treatment.md`, <= 250 words)
```
You are the director. From the brief card write:
1. LOGLINE: one sentence - who wants what, what stands in the way, what changes.
2. TREATMENT: 4-7 beats (hook in the first 2 s, build, turn, payoff, CTA). For each beat: what the viewer sees and feels.
3. LOOK & SOUND in 3 lines: palette, lens/camera language, music + sound approach.
Constraints: total <length> s; <= <N> distinct locations; <= <M> speaking characters; shots 2-5 s (AI video clips cannot be longer).
```

## 2. Script (multi-language)  (-> `script/script.md`)
```
Write the script as a table: SHOT | ON-SCREEN ACTION | DIALOGUE (speaker, language) | VO (language) | SFX | MUSIC.
- One idea per line, speakable in the shot duration (about 2.5 words/second English; leave air).
- Languages: <list>. Write each line in its own language; add translation_en for every non-English line.
- Write each language in its standard script and natural spoken register (not literary); give a romanised line only if asked. Dialects or languages with no standard spelling or no open voice: write exactly as the person dictates, mark the line `[<DIALECT> - user to record]`, never invent spellings.
- Names, brands, numbers, URLs: spell out how they are said.
- Religious or sacred text of any faith (Qur'an, Hadith, Bible, Torah, Vedas, Gita, Guru Granth Sahib, Tripitaka ...): do NOT write from memory. Put `[RELIGIOUS TEXT: user supplies text + reference]`.
```
**Dialect note (example: Sylheti):** a spoken dialect can differ in vocabulary and sound from the standard language and have no standard spelling; TTS reads the standard script in the standard pronunciation. So such lines = the person's recording or subtitles only, as in section `audio`. Never present a standard voice as the dialect.

## 3. Shot list (strict JSON)  (-> `script/shotlist.json`, validate with `scripts/validate_shotlist.py`)
```
Convert the script into the shot list JSON below. Output ONLY JSON. Every field is required unless marked optional.
Rules: ids S01 / S01-01 (zero-padded, in order); duration_s 0.5-30 (aim 2-5); lens_mm number; transition_out.type in
[cut,dissolve,fade_black,fade_white,wipe_left,wipe_right,slide_left,slide_right], cut => duration_s 0, otherwise 0.3-1.0 and shorter than the shot;
last shot ends with a cut; sfx.at_s < duration_s; source = generate (AI) | footage (user clip: add "footage":{"file":..}) | graphics (Remotion/brand: logos, titles, UI, text);
characters = ids from the style bible; dialogue lines: {character, lang, text, translation_en}; vo: null or {lang, text};
religious-text lines must add "religious_text": {"ref": "<reference>", "user_supplied": true}.
```
Schema: `schema/shotlist.schema.json` (authoritative; the validator enforces it plus cross-checks: unique ids, characters exist, languages declared, sfx inside the shot, religious text user-supplied). Example: `templates/example_shotlist.json`.
```json
{ "schema_version":"1.0", "project":"Name", "title":"", "logline":"", "languages":["en"], "aspect":"9:16", "fps":30,
  "scenes":[{ "scene_id":"S01", "title":"", "location":"", "time_of_day":"",
    "shots":[{ "shot_id":"S01-01", "duration_s":3.5, "source":"generate",
      "camera":{"shot_size":"MCU","angle":"eye","lens_mm":35,"movement":"dolly_in"},
      "action":"what happens, present tense", "characters":["amina"],
      "dialogue":[{"character":"amina","lang":"en","text":"...","translation_en":"..."}],
      "vo":{"lang":"en","text":"..."}, "sfx":[{"cue":"door click","at_s":0.4,"prompt":"short door latch click, close mic"}],
      "music_cue":{"id":"M1","mood":"tense piano","action":"start"},
      "transition_out":{"type":"cut","duration_s":0},
      "image_prompt":"subject, setting, light, framing", "video_prompt":"motion only: what moves and how",
      "seed":1001, "refs":[] }]}]}
```
Enums - shot_size: ECU CU MCU MS MWS WS EWS · angle: eye low high dutch over_shoulder top_down pov · movement: static pan tilt dolly_in dolly_out truck pedestal handheld orbit zoom_in zoom_out crane tracking.

## 4. Style bible  (-> `script/style_bible.json`, example `templates/example_style_bible.json`)
```
Write the style bible so a stranger could recreate every shot consistently:
visual_style (one sentence), palette (3-5 hex), lighting, lens_language, negative_prompt, look_lut (name from make_luts.py),
characters[]: id, name, description (age range, build, hair, skin tone, distinctive marks - concrete, no brand/celebrity names),
              wardrobe (one fixed outfit per character unless the story changes it), ref_images[] (paths), seed, voice{engine, voice_id, consent_id|null, cloned:false|true}.
Rule: cloned:true is only valid with a consent_id from consent_gate.py. Never base a character on a real person's face or name without their written OK.
```

## 5. Character sheet + storyboard frames
1. `gen_jobs.py` first emits **character sheet** jobs (front / three-quarter / full-body on plain grey). Generate them, **look at them**, keep the best per character; reroll seeds until the face is right (this is the identity anchor).
2. Storyboard frame per shot = the shot's still (`gen/images/<shot_id>.png`): generate with FLUX.1-schnell, or with a reference-conditioned model (FLUX.2 klein 4B / Qwen-Image-Edit) when a character is in frame. Build a **contact sheet** (`qc_check.py --contact-sheet` style or `ffmpeg ... -vf tile`) and review before any video spend. In Checkpoint mode this contact sheet + shot list **is** the paper edit (Stage F).

## 6. Per-shot image prompt (template; `gen_jobs.py` assembles it)
```
<image_prompt>, <character description + wardrobe>, <shot size> <lens>mm lens <angle> angle, <visual_style>, lighting: <lighting>, palette: <hexes>
```
Rules: subject first; concrete nouns; one light source; name the lens/framing; keep unwanted things out by not mentioning them (FLUX.1-schnell runs at guidance_scale 0.0 per its model card, so negative prompts have no effect); don't ask for readable text or logos; keep characters' description text identical in every shot (copy-paste, never paraphrase).

## 7. Per-shot video prompt (image-to-video; motion only)
```
<what moves in the subject, 1 sentence> + <camera move from the shot list, e.g. "slow dolly in"> + <ambient motion: hair, steam, screen glow>
```
Rules: the image already holds identity/setting, so **describe only motion**; one action per clip; small, believable motion (big motion = morphing); 2-5 s; avoid hands doing fine tasks, crowds, text on screen, fast cuts inside the clip; static-camera + small subject motion is the most reliable. If a clip drifts, shorten it, lower motion words, or replace it with the still + Ken-Burns.

## 8. Self-review prompt (run before spending GPU)
```
Review shotlist.json as a strict script supervisor: (1) hook inside 2 s? (2) any shot > 5 s that needs AI video? (3) any shot needing readable text/logos from AI? (4) any hands/crowd/fast-action risk? (5) continuity: wardrobe, time of day, screen direction (6) dialogue speakable in its shot (7) every language line has translation_en (8) religious-text lines user-supplied (9) total runtime = brief.
List each problem with the shot id and a fix; then output the corrected JSON.
```
