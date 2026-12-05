"""Director mode tools: CPU-only finishing (phase 1) plus local narration and auto-captions (phase 2).

Discovered by the studio registry. Each tool calls ``mewlith.director``, which runs the skill's
bundled helper scripts on local files only (no network, no model downloads). Reading tools
(status, shot-list check, consent check and verify, presets, voice coverage and the prompt pack)
are approval-free; everything that writes a file is ``risky`` and asks first, including importing a
file the person made elsewhere (``director_import_asset``). Nothing here calls a provider or handles
an API key: the prompt pack only lists options and links. Registering a voice consent always asks (``policy.ALWAYS_ASK``).
The studio runs programs (ffmpeg), so it is off when local apps are off and never on hosted servers.

Phase 2: ``director_narrate`` (stock voices by language and accent: Kokoro-82M, Canora, Piper voices,
Indic Parler-TTS - see the skill's data/voices.json) and ``director_transcribe``
(faster-whisper, MIT) run locally from pinned model files and ask first because they write files.
``director_models_download`` is the only tool that uses the network: it asks first, fetches only the
pinned files (exact revision + SHA-256) and is hidden in offline mode. ``director_engines`` and
``director_voice_options`` and ``director_voices`` only read. Accents with no local voice get copyable lines and free-first
voice options, never a fake. No voice cloning in narration.
"""

from __future__ import annotations

import json

from mewlith import director
from mewlith.studio_registry import ARR, INT, S, StudioSpec, obj
from mewlith.tools import Tool, ToolContext, ToolFailed

B = {"type": "boolean"}
N = {"type": "number"}


def _call(fn, *args, **kwargs) -> str:
    try:
        return fn(*args, **kwargs)
    except director.DirectorError as exc:
        raise ToolFailed(str(exc)[:3000]) from None


def director_status(ctx: ToolContext) -> str:
    return json.dumps(director.status(), indent=1)


def director_validate_shotlist(ctx: ToolContext, shotlist: str, style_bible: str = "", max_seconds: float = 0) -> str:
    return _call(director.validate_shotlist, shotlist, style_bible, max_seconds)


def director_consent_check(ctx: ToolContext, project: str, speaker: str, reference_audio: str) -> str:
    return _call(director.consent_check, project, speaker, reference_audio)


def director_consent_verify(ctx: ToolContext, project: str) -> str:
    return _call(director.consent_verify, project)


def director_init_project(ctx: ToolContext, name: str, root: str = ".", mark_text: str = "", mark_logo: str = "",
                          mark_position: str = "", mark_opacity: float = -1) -> str:
    return _call(director.init_project, name, root, mark_text, mark_logo, mark_position,
                 None if mark_opacity is None or mark_opacity < 0 else mark_opacity)


def director_assemble(ctx: ToolContext, shotlist: str, clips_dir: str, out: str, audio: str = "",
                      crf: int = 18, timeout: int = 0) -> str:
    return _call(director.assemble, shotlist, clips_dir, out, audio, crf, timeout or None)


def director_colour_match(ctx: ToolContext, ref: str, clips: list, outdir: str, apply: bool = True,
                          strength: float = 0, keep_luma: bool = False, timeout: int = 0) -> str:
    return _call(director.colour_match, ref, clips, outdir, apply, strength, keep_luma, timeout or None)


def director_make_luts(ctx: ToolContext, outdir: str, look: str = "all", strength: float = 0) -> str:
    return _call(director.make_luts, outdir, look, strength)


def director_mix_audio(ctx: ToolContext, shotlist: str = "", timeline: str = "", audio_dir: str = "", out: str = "",
                       music: str = "", stems: str = "", timeout: int = 0, narration: str = "", narration_at: float = 0.5,
                       platform: str = "", preset: str = "", duck_db: float = 12.0, duck_mode: str = "envelope") -> str:
    return _call(director.mix_audio, shotlist, timeline, audio_dir, out, music, stems, timeout or None, narration,
                 narration_at, platform, preset, duck_db, duck_mode)


def director_loudnorm(ctx: ToolContext, src: str, dst: str, preset: str = "social", timeout: int = 0,
                      platform: str = "") -> str:
    return _call(director.loudnorm, src, dst, preset, timeout or None, platform)


def director_burn_captions(ctx: ToolContext, video: str, captions: str, out: str, lang: str = "",
                           font_family: str = "", grab: float = -1, timeout: int = 0, rewrap: bool = False) -> str:
    return _call(director.burn_captions, video, captions, out, lang, font_family, grab, timeout or None, rewrap)


def director_brand_mark(ctx: ToolContext, src: str, dst: str, text: str = "", corner: str = "", logo: str = "",
                        config: str = "", opacity: float = -1, scale: float = -1, lang: str = "") -> str:
    return _call(director.brand_mark, src, dst, text, corner, logo, config,
                 None if opacity is None or opacity < 0 else opacity, None if scale is None or scale < 0 else scale, lang)


def director_ai_label(ctx: ToolContext, src: str, dst: str, visible: str = "none", seconds: float = 3.0,
                      text: str = "", lang: str = "", position: str = "", detail: str = "", credits: str = "") -> str:
    return _call(director.ai_label, src, dst, visible, seconds, text, lang, position, detail, credits)


def director_presets(ctx: ToolContext, platform: str = "") -> str:
    return _call(director.presets, platform)


def director_tts_voices(ctx: ToolContext, lang: str) -> str:
    return _call(director.tts_voices, lang)


def director_prompt_pack(ctx: ToolContext, shotlist: str, shot: str, kind: str = "video", style_bible: str = "",
                         project_dir: str = "") -> str:
    return _call(director.prompt_pack, shotlist, shot, kind, style_bible, project_dir)


def director_import_asset(ctx: ToolContext, project: str, shot: str, file: str, kind: str, provider: str = "unknown",
                          plan: str = "other", ai_generated: bool = True, shotlist: str = "script/shotlist.json",
                          sfx_index: int = 1, music_id: str = "M1", dry_run: bool = False, timeout: int = 0) -> str:
    return _call(director.import_asset, project, shot, file, kind, provider, plan, ai_generated, shotlist,
                 sfx_index, music_id, dry_run, timeout or None)


def director_qc(ctx: ToolContext, video: str, shotlist: str = "", contact_sheet: bool = True, timeout: int = 0,
                timeline: str = "", captions: str = "", platform: str = "") -> str:
    return _call(director.qc, video, shotlist, contact_sheet, timeout or None, timeline, captions, platform)


def director_engines(ctx: ToolContext) -> str:
    return _call(director.engines)


def director_models_download(ctx: ToolContext, engine: str, size: str = "", voices: list | None = None) -> str:
    return _call(director.models_download, engine, size, voices)


def director_visuals(ctx: ToolContext, shotlist: str = "") -> str:
    return _call(director.visuals, shotlist)


def director_make_visuals(ctx: ToolContext, shotlist: str, stage: str = "all", shots: list | None = None,
                          method: str = "auto", max_frames: int = 0, draft: bool = False) -> str:
    return _call(director.make_visuals, shotlist, stage, shots, method, max_frames, draft)


def director_regenerate_clip(ctx: ToolContext, shotlist: str, shot: str, part: str = "clip", seed: int | None = None,
                             prompt: str = "", method: str = "auto", use_version: int = 0) -> str:
    return _call(director.regenerate_clip, shotlist, shot, part, seed, prompt, method, use_version)


def director_visuals_cancel(ctx: ToolContext) -> str:
    return _call(director.visuals_cancel)


def director_voice_options(ctx: ToolContext, lang: str = "", text: str = "", shotlist: str = "", shot: str = "") -> str:
    return _call(director.voice_options, lang, text, shotlist, shot)


def director_pronunciations(ctx: ToolContext, shotlist: str = "") -> str:
    return _call(director.pronunciations, shotlist)


def director_pronounce(ctx: ToolContext, action: str = "add", word: str = "", say: str = "", ipa: str = "",
                       shotlist: str = "", scope: str = "user", voice: str = "", lang: str = "en-GB",
                       out: str = "") -> str:
    return _call(director.pronounce, action, word, say, ipa, shotlist, scope, voice, lang, out)


def director_narrate(ctx: ToolContext, out: str = "", text: str = "", lang: str = "", voice: str = "", shotlist: str = "",
                     audio_dir: str = "", style_bible: str = "", shots: list | None = None, speed: float = 1.0,
                     credits: str = "", pronounce: str = "", timeout: int = 0) -> str:
    return _call(director.narrate, out, text, lang, voice, shotlist, audio_dir, style_bible, shots, speed, credits,
                 pronounce, timeout or None)


def director_transcribe(ctx: ToolContext, media: str, out_dir: str = "captions", name: str = "", lang: str = "auto",
                        model: str = "", compare: str = "", shotlist: str = "", timeout: int = 0, align_script: str = "",
                        hand_cues: bool = False, glossary: str = "") -> str:
    return _call(director.transcribe, media, out_dir, name, lang, model, compare, shotlist, timeout or None,
                 align_script, hand_cues, glossary)


def director_voices(ctx: ToolContext, lang: str = "") -> str:
    return _call(director.voices, lang)


def director_consent_register(ctx: ToolContext, project: str, speaker: str, relationship: str,
                              statement_audio: str, reference_audio: str, scope: str, expires: str = "",
                              statement_text: str = "") -> str:
    return _call(director.consent_register, project, speaker, relationship, statement_audio, reference_audio,
                 scope, expires, statement_text)


def director_consent_log_output(ctx: ToolContext, project: str, speaker: str, output: str, engine: str,
                                watermarked: bool) -> str:
    return _call(director.consent_log_output, project, speaker, output, engine, watermarked)


_LOOK = {"type": "string", "enum": ["all", *director.LOOKS]}
_HOW = ("Follow load_skill('mewlith-director') (sections: stages, safety, qc ...). Call director_status first: "
        "it says whether ffmpeg/numpy are installed; if not, tell the person the one install line and keep going "
        "with what works. Order: director_init_project, write script/shotlist.json + style_bible.json, "
        "director_validate_shotlist until VALID, director_visuals (with the shotlist) then director_make_visuals (pictures and clips into gen/video; director_regenerate_clip for one shot), director_assemble (clips_dir gen/video), director_colour_match / director_make_luts, "
        "director_mix_audio, director_loudnorm (pass platform), director_burn_captions (any script; pass lang), "
        "director_brand_mark (only the person's own mark; nothing is added unless configured), director_ai_label, "
        "director_qc. Use director_presets for platform aspect and loudness and director_tts_voices for which voice "
        "covers a language. Outputs are new files; never overwrite inputs. Narration and captions: director_engines "
        "(what is installed, the pick for this computer, copyable setup), director_models_download (asks; pinned files), "
        "director_voices (the accent picker: languages, accents, stock voices, honest status), director_narrate (a voice per "
        "line as engine:voice; accents with no licensed local voice come back as copyable lines + options, never faked; "
        "director_voice_options shows that without writing), director_mix_audio (narration or per-shot VO, music ducked "
        "by duck_db, platform loudness), director_transcribe (timed .srt/.vtt; align_script for the script's exact words, "
        "glossary for brand names; compare with the script) -> director_burn_captions (keeps your line breaks) "
        "-> director_qc with captions and platform. Local AI image/video generation is "
        "not in this version: use the person's footage, stills or graphics, or when a shot cannot be made locally call "
        "director_prompt_pack (copyable prompts + free-first options), let the person choose, then director_import_asset "
        "with the file they made. Never send their files or keys to a provider. Voice cloning: only the person's own voice or "
        "someone with a recorded consent statement; director_consent_check must say ALLOWED, a REFUSED is final.")

STUDIO = StudioSpec(
    id="director",
    name="Director mode",
    hosted_ok=False,
    needs_local_apps=True,
    approval="risky",
    # The verb is a look-ahead so "make a promo video" also counts "promo": a production request
    # outranks the plain Audio and video capability, which still matches "video" for trims and converts.
    words=r"\b(shot ?list|storyboard\w*|colou?r ?grad\w*|colou?r match\w*|luts?|director mode|voice clon\w*|"
          r"clone (?:my|a|the|his|her) voice|trailer|short film|(?:promo|advert|explainer|product|brand|launch|"
          r"music|wedding|documentary) (?:video|film|reel)s?|prompt pack|ai[- ]generated label|voice[- ]?overs?|"
          r"narrat(?:e|es|ed|ing|ion|or)|auto[- ]?captions?|"
          r"(?:make|produce|direct|create)(?= (?:me )?(?:an? |the )?(?:[\w-]+ ){0,3}(?:video|film|reel|clip)s?\b))\b",
    skills=(director.SKILL,),
    fuzzy=("storyboard", "director"),
    how=_HOW,
    reads_only=(),
    online_only=("director_models_download",),
    labels={
        "director_status": "Checking Director mode tools",
        "director_validate_shotlist": "Checking the shot list",
        "director_consent_check": "Checking voice consent",
        "director_consent_verify": "Verifying the consent log",
        "director_init_project": "Creating the video project",
        "director_assemble": "Assembling the video",
        "director_colour_match": "Matching shot colours",
        "director_make_luts": "Building colour looks",
        "director_mix_audio": "Mixing the sound",
        "director_loudnorm": "Setting the loudness",
        "director_burn_captions": "Adding captions",
        "director_brand_mark": "Adding the brand mark",
        "director_ai_label": "Labelling the video as AI-generated",
        "director_presets": "Looking up platform presets",
        "director_tts_voices": "Checking voice coverage for the language",
        "director_prompt_pack": "Preparing a prompt pack and options",
        "director_import_asset": "Importing the file you made elsewhere",
        "director_qc": "Checking the finished video",
        "director_consent_register": "Registering voice consent",
        "director_consent_log_output": "Logging a cloned voice clip",
        "director_engines": "Checking the narration and caption engines",
        "director_models_download": "Downloading a pinned voice or caption model",
        "director_voice_options": "Checking voice options for the language",
        "director_voices": "Listing voices and accents",
        "director_visuals": "Checking pictures and motion",
        "director_make_visuals": "Making pictures and clips",
        "director_regenerate_clip": "Regenerating a clip",
        "director_visuals_cancel": "Stopping the clip job",
        "director_pronunciations": "Checking pronunciations",
        "director_pronounce": "Updating a pronunciation",
        "director_narrate": "Recording the narration",
        "director_transcribe": "Writing captions from the speech",
    },
    tools=(
        Tool("director_status", "What Director mode can do on this computer: ffmpeg, ffprobe and numpy found or "
             "missing, the skill sections, the colour looks. Reads only.", obj({}), "safe", director_status),
        Tool("director_validate_shotlist", "Strictly check a shot list JSON (and optional style bible): schema, ids, "
             "characters, languages, SFX timing, transitions, religious-text and consent fields. Returns VALID or every "
             "error. Reads only.",
             obj({"shotlist": S, "style_bible": S, "max_seconds": N}, ["shotlist"]), "safe",
             director_validate_shotlist),
        Tool("director_consent_check", "Is cloning this speaker's voice from this reference recording allowed? "
             "ALLOWED only with a registered, unexpired, unchanged recorded consent; otherwise REFUSED (final). "
             "Reads only.",
             obj({"project": S, "speaker": S, "reference_audio": S}, ["project", "speaker", "reference_audio"]),
             "safe", director_consent_check),
        Tool("director_consent_verify", "Check the project's consent log hash chain for edits. Reads only.",
             obj({"project": S}, ["project"]), "safe", director_consent_verify),
        Tool("director_init_project", "Create the video project folders (brief, script, assets, consent, gen, "
             "audio, luts, edit, captions, exports) with PROJECT_LOG.md and CREDITS.md. The person's own brand mark is "
             "off unless mark_text and/or mark_logo is given (saved in brand.json). Creates files.",
             obj({"name": S, "root": S, "mark_text": S, "mark_logo": S,
                  "mark_position": {"type": "string", "enum": list(director.CORNERS)}, "mark_opacity": N}, ["name"]),
             "risky", director_init_project),
        Tool("director_assemble", "Assemble shot clips named <shot_id>.mp4/.png in clips_dir into one video "
             "following the shot list (size, fps, trims, cuts and transitions); writes <out> and "
             "<out>.timeline.json. Optional audio = final mix to put under the picture. Creates files.",
             obj({"shotlist": S, "clips_dir": S, "out": S, "audio": S, "crf": INT, "timeout": INT},
                 ["shotlist", "clips_dir", "out"]), "risky", director_assemble),
        Tool("director_colour_match", "Match each clip's colour to a hero reference clip: one .cube per clip in "
             "outdir, plus graded copies when apply is true, and report.json (before/after distance). Skin is "
             "protected. Creates files.",
             obj({"ref": S, "clips": ARR, "outdir": S, "apply": B, "strength": N, "keep_luma": B, "timeout": INT},
                 ["ref", "clips", "outdir"]), "risky", director_colour_match),
        Tool("director_make_luts", "Write named colour looks as .cube LUTs (teal-orange, warm-documentary, "
             "cool-tech, mewlith-brand, clean-commercial, neutral-s-curve, identity) with skin protection. "
             "Creates files.",
             obj({"outdir": S, "look": _LOOK, "strength": N}, ["outdir"]), "risky", director_make_luts),
        Tool("director_mix_audio", "Mix voice-over, SFX (placed from the timeline) and music ducked under speech "
             "into one WAV, with optional stems. Per-shot voice files (shotlist + timeline + audio_dir) or one narration "
             "file (narration, starting at narration_at seconds). platform (tiktok, youtube ...) or preset (social, "
             "podcast, ebu_r128 ...) also normalises the mix to that loudness in two verified passes. duck_db (default 12) is "
             "exactly how far the music dips under speech (0-30 dB; the speech spans are found in the voice files). Creates files.",
             obj({"out": S, "shotlist": S, "timeline": S, "audio_dir": S, "music": S, "stems": S, "timeout": INT,
                  "narration": S, "narration_at": N,
                  "platform": {"type": "string", "enum": list(director.platforms())},
                  "preset": {"type": "string", "enum": list(director.loudness_presets())},
                  "duck_db": N, "duck_mode": {"type": "string", "enum": ["envelope", "sidechain"]}},
                 ["out"]), "risky", director_mix_audio),
        Tool("director_loudnorm", "Two-pass loudness normalisation with a verified result. preset: social -14 LUFS "
             "(default), podcast -16, ebu_r128 -23 (alias broadcast), atsc_a85 -24, arib_tr_b32 -24; or platform "
             "(youtube, tiktok, instagram, bilibili, broadcast_eu, broadcast_us ...) to use that platform's preset. "
             "See director_presets. Creates a new file.",
             obj({"src": S, "dst": S, "preset": {"type": "string", "enum": list(director.loudness_presets())},
                  "platform": {"type": "string", "enum": list(director.platforms())}, "timeout": INT},
                 ["src", "dst"]), "risky", director_loudnorm),
        Tool("director_burn_captions", "Burn .srt/.vtt captions into a video in the platform safe zone, for any writing "
             "system (Latin, Cyrillic, Greek, Arabic/Persian/Urdu and Hebrew right-to-left, Indic, Thai, CJK and more): "
             "picks a font that covers the characters, wraps by script (CJK about 16 characters a line) and refuses "
             "rather than showing boxes, naming the free Noto font to install. lang is a language code (ur, zh-Hans, "
             "zh-Hant, ja, ko ...) and matters for Urdu and Han text. grab >= 0 also saves a frame PNG to look at. "
             "Line breaks written in the captions file are kept when they fit (rewrap=true wraps every cue). "
             "Creates a new file.",
             obj({"video": S, "captions": S, "out": S, "lang": S, "font_family": S, "grab": N, "timeout": INT, "rewrap": B},
                 ["video", "captions", "out"]), "risky", director_burn_captions),
        Tool("director_brand_mark", "Add the person's OWN mark (text in any script and/or a PNG logo) inside the safe "
             "area. There is no default mark: it uses text/logo given here or the project's brand.json (config) and "
             "does nothing when none is configured. Creates a new file.",
             obj({"src": S, "dst": S, "text": S, "logo": S, "config": S, "lang": S,
                  "corner": {"type": "string", "enum": list(director.CORNERS)}, "opacity": N, "scale": N},
                 ["src", "dst"]), "risky", director_brand_mark),
        Tool("director_ai_label", "Label a finished video as AI-generated: metadata (ai_generated, comment) and, with "
             "visible=start|always, an on-screen label at least 5% of the short side and 2 s long (what China's rules "
             "ask for; sensible for realistic people, synthetic voices, EU and China audiences). text in the viewer's "
             "language. Optionally appends to CREDITS.md. Creates a new file.",
             obj({"src": S, "dst": S, "visible": {"type": "string", "enum": ["none", "start", "always"]}, "seconds": N,
                  "text": S, "lang": S, "position": {"type": "string", "enum": ["bl", "tl", "br", "tr", "bc", "tc"]},
                  "detail": S, "credits": S}, ["src", "dst"]), "risky", director_ai_label),
        Tool("director_presets", "Worldwide delivery presets: aspect and loudness per platform (YouTube, TikTok, Douyin, "
             "Instagram, Facebook, X, LinkedIn, WhatsApp, Bilibili, Kuaishou, VK) and broadcast standards (EBU R128, "
             "ATSC A/85, ARIB), each tagged official / reported / assumed. Reads only.",
             obj({"platform": S}), "safe", director_presets),
        Tool("director_tts_voices", "Which commercially usable open voice covers a language (Kokoro, Chatterbox "
             "Multilingual, Piper per-voice licence verdicts) or the honest 'no open voice' answer with the fallbacks. "
             "Reads only.", obj({"lang": S}, ["lang"]), "safe", director_tts_voices),
        Tool("director_prompt_pack", "Never lock the person in: for ONE shot, a ready-to-copy prompt pack (positive and "
             "negative prompt, aspect, duration, fps, seed, reference images; a Midjourney-style variant for images) "
             "plus provider options, free first, each with cost type, limits, commercial terms and link, with the date "
             "checked. kind = video, image, voice, music or sfx. Output is Markdown with fenced code blocks the chat "
             "gives copy buttons. Reads only, no network, no keys.",
             obj({"shotlist": S, "shot": S, "kind": {"type": "string", "enum": list(director.KINDS)}, "style_bible": S,
                  "project_dir": S}, ["shotlist", "shot"]), "safe", director_prompt_pack),
        Tool("director_import_asset", "Bring back a file the person made with another tool: checks it (resolution, fps, "
             "duration, audio rate), conforms it to the project, saves it where the next stage looks, records provider, "
             "plan, licence note and the AI-generated label in the shot list and CREDITS.md, and keeps the original. "
             "dry_run only reports. kind = video, image, voice, music or sfx; plan = free, paid, local or other. "
             "Warns when the plan is not cleared for commercial use. Creates and updates project files; asks first.",
             obj({"project": S, "shot": S, "file": S, "kind": {"type": "string", "enum": list(director.KINDS)},
                  "provider": S, "plan": {"type": "string", "enum": list(director.PLANS)}, "ai_generated": B,
                  "shotlist": S, "sfx_index": INT, "music_id": S, "dry_run": B, "timeout": INT},
                 ["project", "shot", "file", "kind"]), "risky", director_import_asset),
        Tool("director_qc", "Automated QC of a finished video: format, size, duration vs plan, black or frozen "
             "frames, dead air, loudness, flicker; writes <video>.qc.json/.qc.md with the manual AI checklist and "
             "a contact sheet. Uses <video>.timeline.json (kept by the finishing tools) or timeline. captions (.srt/.vtt) "
             "also checks cue timing, overlaps and reading speed; platform sets the loudness target. Creates report files.",
             obj({"video": S, "shotlist": S, "contact_sheet": B, "timeout": INT, "timeline": S, "captions": S,
                  "platform": {"type": "string", "enum": list(director.platforms())}}, ["video"]), "risky", director_qc),
        Tool("director_consent_register", "Register recorded voice consent for a speaker: the person's own voice "
             "(self) or a consenting person, with a separate consent-statement recording, the reference voice "
             "recording, the allowed scope and an optional expiry. Public figures are refused. Copies both "
             "recordings into <project>/consent and appends to the hash-chained log. Always asks.",
             obj({"project": S, "speaker": S, "relationship": {"type": "string", "enum": ["self", "consenting-person"]},
                  "statement_audio": S, "reference_audio": S, "scope": S, "expires": S, "statement_text": S},
                 ["project", "speaker", "relationship", "statement_audio", "reference_audio", "scope"]),
             "risky", director_consent_register),
        Tool("director_consent_log_output", "Log a clip made with a consented cloned voice (engine, watermark). "
             "Refused without active consent or without a watermark. Appends to the consent log.",
             obj({"project": S, "speaker": S, "output": S, "engine": {"type": "string", "enum": ["chatterbox", "openvoice"]},
                  "watermarked": B}, ["project", "speaker", "output", "engine", "watermarked"]),
             "risky", director_consent_log_output),
        Tool("director_engines", "Narration and auto-captions on this computer: whether the Kokoro (Apache-2.0) and "
             "faster-whisper (MIT) engines and their pinned models are installed, which Whisper size suits this "
             "computer (small models on CPU-only machines), download progress, and copyable setup and manual-download "
             "commands with checksums. Reads only.", obj({}), "safe", director_engines),
        Tool("director_models_download", "Download pinned voice or caption files from huggingface.co at a fixed revision; "
             "each file must match its SHA-256 or it is discarded. engine=kokoro (Kokoro-82M + stock voices, default one "
             "per language), canora / piper (give voices, e.g. [\"zofia\"], [\"ro_RO-mihai-medium\"]; director_voices "
             "lists them), parler (Indic Parler-TTS for Bangla/Hindi: gated, so this returns copyable sign-in steps), "
             "whisper (size tiny|base|small|medium|large-v3; default = the pick for this computer), wan (Wan2.2 TI2V-5B image-to-video, size Q4_K_M|Q8_0) or flux (FLUX.1-schnell stills, size Q4_K_S|Q8_0; its base files are gated, so they come as copyable sign-in steps); default size = the pick for this computer. Runs in the "
             "background; check with director_engines. Uses the network; asks first.",
             obj({"engine": {"type": "string", "enum": ["kokoro", "whisper", "canora", "piper", "parler", "wan", "flux"]},
                  "size": {"type": "string", "enum": ["tiny", "base", "small", "medium", "large-v3", "Q4_K_M", "Q4_K_S", "Q8_0"]},
                  "voices": ARR}, ["engine"]), "risky", director_models_download),
        Tool("director_visuals", "Pictures and motion on this computer: the hardware tier (cpu / gpu8 / gpu12 / gpu24 "
             "from the NVIDIA GPU), the pinned models (FLUX.1-schnell stills, Wan2.2 TI2V-5B image-to-video, both "
             "Apache-2.0) and what is downloaded, the running job's progress, and - with shotlist - the method each "
             "shot gets (image-to-video, Ken Burns, or picture needed: copy-ready prompts) and why. Reads only.",
             obj({"shotlist": S}), "safe", director_visuals),
        Tool("director_make_visuals", "Make pictures and clips locally for a shot list, in the background: stage=stills "
             "(gen/images/<shot>.png with FLUX.1-schnell on an NVIDIA GPU), clips (gen/video/<shot>.mp4: Wan2.2 "
             "image-to-video on the GPU, else Ken Burns/parallax from the picture; any computer), or all. Shots already "
             "done are skipped. method=kenburns forces the fast fallback. Each take gets a <shot>.json sidecar (model, "
             "seed, prompt, timing) for credits. Shots with no picture get copy-ready prompts (free and paid). "
             "draft=true makes smaller, faster clips (832x480). Progress: director_visuals. Creates files.",
             obj({"shotlist": S, "stage": {"type": "string", "enum": ["stills", "clips", "all"]}, "shots": ARR,
                  "method": {"type": "string", "enum": ["auto", "i2v", "kenburns"]}, "max_frames": INT,
                  "draft": {"type": "boolean"}}, ["shotlist"]),
             "risky", director_make_visuals),
        Tool("director_regenerate_clip", "Regenerate ONE shot: a new take of its clip (part=clip), its picture (still) "
             "or both, with a new seed (or the seed you give) and optionally a new prompt or method; the previous take "
             "is kept in versions/. use_version=N puts take N back. Runs in the background. Creates files.",
             obj({"shotlist": S, "shot": S, "part": {"type": "string", "enum": ["clip", "still", "both"]}, "seed": INT,
                  "prompt": S, "method": {"type": "string", "enum": ["auto", "i2v", "kenburns"]}, "use_version": INT},
                 ["shotlist", "shot"]), "risky", director_regenerate_clip),
        Tool("director_visuals_cancel", "Stop the running picture/clip job (finished takes are kept).", obj({}), "safe",
             director_visuals_cancel),
        Tool("director_voices", "The accent picker: every language and accent (British, American, Bangla, Hindi, Arabic "
             "MSA plus Gulf, Egyptian, Levantine, Maghrebi and Iraqi, French FR/CA, German, Polish, Romanian, Ukrainian, "
             "Spanish Spain/Latin America and more), each with its stock voices as engine:voice ids, the licence, and an "
             "honest status: local (spoken on this computer) or fallback (copy-ready lines; nothing faked). lang narrows "
             "it to one language. Reads only.", obj({"lang": S}), "safe", director_voices),
        Tool("director_voice_options", "Before narrating: which local voice would say each line (engine and voice, by "
             "language and accent), and for lines with no local voice the lines as copy blocks plus free-first options "
             "(record it yourself, cloud voices with free tiers, terms and links). Give lang + text, or a shotlist (and "
             "optional shot). Reads only.",
             obj({"lang": S, "text": S, "shotlist": S, "shot": S}), "safe", director_voice_options),
        Tool("director_pronunciations", "List pronunciations: built-in product words (Mewlith, AutoMoto, Mew) plus "
             "the person's own names, brands and places. With a shot list, also suggests capitalised names and words "
             "in other scripts that are not in the list yet. Reads only. Add or change a word with director_pronounce.",
             obj({"shotlist": S}), "safe", director_pronunciations),
        Tool("director_pronounce", "Add, remove or test a pronunciation for a name, brand or place (any language). "
             "action=add needs word + say (a respelling such as NAY-oh, or IPA). action=remove, action=test "
             "(writes a short wav). scope=user (the person's Mewlith data folder, default) or project "
             "(script/pronunciations.json). Built-in product words can be overridden, not deleted. Captions keep the "
             "original spelling. Not voice cloning. Creates or edits files.",
             obj({"action": {"type": "string", "enum": ["add", "remove", "test"]}, "word": S, "say": S, "ipa": S,
                  "shotlist": S, "scope": {"type": "string", "enum": ["user", "project"]}, "voice": S, "lang": S,
                  "out": S}), "risky", director_pronounce),
        Tool("director_narrate", "Voice-over with local stock voices, offline once downloaded, in the language AND accent "
             "you pick: text + lang (en-GB, en-US, bn, hi, ar, fr-FR, de, pl, ro, uk, es-ES, es-419 ...) + out (one .wav), or "
             "shotlist (each shot's vo/dialogue -> audio/<shot_id>_vo.wav; a voice per line from vo.voice or the style "
             "bible's character voice). voice = engine:voice (kokoro:bf_emma, piper:en_GB-alba-medium, canora:zofia, "
             "parler:Aditi; director_voices lists them). Text is used exactly as written. Lines with no local voice are "
             "NOT voiced: you get copyable lines and options instead. No voice cloning. Creates files.",
             obj({"out": S, "text": S, "lang": S, "voice": S, "shotlist": S, "audio_dir": S, "style_bible": S,
                  "shots": ARR, "speed": N, "credits": S, "pronounce": S, "timeout": INT}), "risky", director_narrate),
        Tool("director_transcribe", "Auto-captions with faster-whisper, offline once downloaded: speech in an audio or "
             "video file -> <out_dir>/<name>.srt + .vtt + .words.json, cues sized for the writing system (about 99 "
             "languages incl. Bangla, Urdu, Arabic, CJK, Thai; lang=auto detects). model defaults to the pick for this "
             "computer (GPU falls back to CPU by itself). compare (script file) or shotlist checks the speech against the "
             "script. align_script = captions in YOUR script's exact words, timed by the speech (hand_cues: one caption "
             "per script line, ' / ' = line break). glossary = file of brand words (one per line, 'heard => Right' "
             "fix-ups) to get names right. Creates files.",
             obj({"media": S, "out_dir": S, "name": S, "lang": S,
                  "model": {"type": "string", "enum": ["tiny", "base", "small", "medium", "large-v3"]},
                  "compare": S, "shotlist": S, "timeout": INT, "align_script": S, "hand_cues": B, "glossary": S},
                 ["media"]), "risky", director_transcribe),
    ),
)
