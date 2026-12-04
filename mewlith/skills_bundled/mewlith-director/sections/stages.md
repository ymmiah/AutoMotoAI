# Stages A to N

**Modes.** Auto (default): decide, write each assumption in `PROJECT_LOG.md`, deliver. Checkpoint (when asked): pause after Stage D (shot list + storyboard = the paper edit) and before Stage M (final render). Never more pauses.

**Project.** `director_init_project(name, root)` creates `brief/ script/ storyboard/ assets/{characters,music,sfx,footage}/ consent/ gen/{images,video}/ audio/{music,stems}/ match/ luts/ edit/ captions/ exports/` plus `PROJECT_LOG.md` and `CREDITS.md`, and copies `script/shotlist.example.json` + `script/style_bible.example.json`. The root is any workspace folder (or an allowed folder in Settings > Files). Never edit originals: copy footage into `assets/footage`.

## A. Brief
One pass, sensible defaults, no interrogation: purpose, audience, platform, length, languages, aspect (from the platform preset in section `delivery`: 9:16 for vertical platforms, 16:9 for YouTube/broadcast; ask when the platform is unknown), tone, music mood, CTA, voice (stock, the person's own recording, or the person's cloned voice with consent), brand. Note the hardware (section `hardware`).

## B. Director: treatment -> script -> shot list -> style bible
Templates in section `prompts`. Hook in the first 2 s; 4-7 beats. Script in every requested language, each in its own script, with an English translation line (or the person's language) for review; dialects and languages with no open voice come from the person's own recording, never faked. Shot list = strict JSON (scene, shot id, duration, camera, action, dialogue, VO, SFX, music cue, transition, prompts, seed) following the example. Style bible: palette, lighting, lenses, look LUT, characters with fixed descriptions. Then `director_validate_shotlist(shotlist, style_bible)` until VALID.

## C. Gather
For each shot take the first that fits: the person's footage/photos; titles and graphics from the brand kit; free libraries (CC0 or CC-BY only: Openverse, Wikimedia Commons, Freesound CC0, NASA, Internet Archive PD; Pexels/Pixabay under their own licences). Log every outside asset in `CREDITS.md` (title, author, URL, licence). Name each shot's file `<shot_id>.mp4` (or `.png`/`.jpg` for a still - it gets a slow push-in) in one clips folder, e.g. `gen/video/`.

## D. Storyboard (checkpoint 1)
A still per shot plus the shot list is the paper edit. Fix identity, hands and text problems here, before anything is rendered. AI generation of stills and clips locally comes in later phases (section `models`); until then use real images or graphics, or the prompt-pack route in Stage E, and say so.

## E. Generate - or hand over
Local generation is a later phase. Until then, and whenever a shot cannot be made locally (no GPU, model missing, unsupported language, quality not good enough, or the person prefers another tool): `director_prompt_pack(shot_id, kind)` -> the person picks a provider from the free-first list (section `providers`) and makes the file there -> `director_import_asset(shot_id, file, kind, provider, plan)` validates it, conforms it, updates the shot list and `CREDITS.md`, and the pipeline carries on. Graphics shots (titles, UI, logos, end card, anything with text) are always made with the brand kit, never AI.

## F. Sound
Section `audio`. Per-shot files in `audio/`: `<shot_id>_vo.wav` (voice-over), `<shot_id>_sfx1.wav` (SFX), music in `audio/music/`. Voice: the person's recording or a stock voice. `director_engines` shows what this computer can run and the setup commands; `director_models_download` fetches the pinned models once (asks; then everything works offline). `director_narrate(shotlist="script/shotlist.json")` voices every spoken line Kokoro covers into `audio/<shot_id>_vo.wav` and returns the rest (for example Bangla) as copy blocks with free-first voice options; `director_voice_options(lang, text)` checks first without writing. Cloned voice only after `director_consent_check` says ALLOWED; narration itself never clones.

## G. Assemble
`director_assemble(shotlist, clips_dir="gen/video", out="edit/rough.mp4")`: conforms each shot to size/fps, trims or holds the last frame to the planned length, joins cuts losslessly and renders dissolves/fades/wipes/slides; writes `edit/rough.mp4.timeline.json` for the mixer and QC.

## H. Colour: match first, then one look
`director_colour_match(ref=<hero clip>, clips=[...], outdir="match", apply=true)` per scene (`keep_luma` for deliberate day/night), re-assemble from the matched clips, then one look for the film: `director_make_luts(outdir="luts", look=<style bible look_lut>)`. Apply a look with ffmpeg `lut3d=file=luts/<look>.cube:interp=tetrahedral` before captions and the mark. Faces must still look natural (section `colour`).

## I. Mix and loudness
`director_mix_audio(shotlist, timeline="edit/rough.mp4.timeline.json", audio_dir="audio", music="audio/music/M1.wav", out="audio/mix.wav", stems="audio/stems")`, then `director_assemble(..., audio="audio/mix.wav", out="edit/final.mp4")`, then `director_loudnorm(src="edit/final.mp4", dst="edit/final_ln.mp4", preset="social")` (-14 LUFS / -1 dBTP; podcast -16; broadcast -23). One narration file over music: `director_mix_audio(narration="audio/narration.wav", music=..., out="audio/mix.wav", platform="tiktok")` ducks the music under the voice and lands the platform loudness in one step. Captions: `director_transcribe(media="edit/final_ln.mp4", name=<Project>, shotlist=...)` writes `captions/<Project>.srt/.vtt` and checks the VO against the script; then `director_burn_captions`, then `director_qc(..., captions="captions/<Project>.srt", platform=...)`.

## J. Captions
Captions from the script (preferred) or a transcript, timed to the voice: `captions/<Project>.srt`. `director_burn_captions(video, captions, out, grab=2)` and look at the grab image. Rules per script (Indic, Arabic-script, Hebrew, Thai, CJK): sections `languages` and `qc`. Deliver the `.srt` too.

## K. Brand and versions
`director_brand_mark(src, dst)` adds **the person's own** mark (text or logo from `brand.json`; off unless configured; nothing is invented). End card with CTA from the brand kit. Versions from the same edit: 16:9 master, 9:16, 1:1 (re-frame, never stretch). Thumbnail 1280x720.

## L. QC (checkpoint 2)
`director_qc(video, shotlist)` -> `<video>.qc.md` and a contact sheet. Fix every FAIL and run again. Then the manual checks in section `qc` (identity drift, hands, text artefacts, flicker, lip-sync, consent).

## M. Render and deliver
H.264 yuv420p, CRF 18, AAC 48 kHz, fast start (the tools already do this). Names: `Project_Name_Final.mp4`, `Project_Name_9x16_Final.mp4` in `exports/`. Tell the person where the files are in plain words. Post only on request.

## N. Wrap up
`PROJECT_LOG.md`: brief, assumptions, tools and versions, settings, QC result, open issues. Keep `script/`, `audio/`, `luts/`, `edit/` so a change is a re-render, not a rebuild. Reply: what was made, where, one next step.

## Changing a finished video
Replace only the changed shot's file, re-run `director_assemble` (cuts stay lossless), re-mix and re-normalise if the sound changed, and burn captions/mark again from the pre-caption master (`edit/final_ln.mp4`).

## When something fails
Read the tool's message (they say what to change); fix the input, never bypass a check. A REFUSED consent and "no font covers these characters" are stop signs. Missing ffmpeg: give the install line and stop that step only.
