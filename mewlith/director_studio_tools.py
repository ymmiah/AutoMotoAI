"""Director mode tools (phase 1): CPU-only finishing for the ``mewlith-director`` skill.

Discovered by the studio registry. Each tool calls ``mewlith.director``, which runs the skill's
bundled helper scripts on local files only (no network, no model downloads). Reading tools
(status, shot-list check, consent check and verify) are approval-free; everything that writes a
file is ``risky`` and asks first. Registering a voice consent always asks (``policy.ALWAYS_ASK``).
The studio runs programs (ffmpeg), so it is off when local apps are off and never on hosted servers.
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


def director_init_project(ctx: ToolContext, name: str, root: str = ".") -> str:
    return _call(director.init_project, name, root)


def director_assemble(ctx: ToolContext, shotlist: str, clips_dir: str, out: str, audio: str = "",
                      crf: int = 18, timeout: int = 0) -> str:
    return _call(director.assemble, shotlist, clips_dir, out, audio, crf, timeout or None)


def director_colour_match(ctx: ToolContext, ref: str, clips: list, outdir: str, apply: bool = True,
                          strength: float = 0, keep_luma: bool = False, timeout: int = 0) -> str:
    return _call(director.colour_match, ref, clips, outdir, apply, strength, keep_luma, timeout or None)


def director_make_luts(ctx: ToolContext, outdir: str, look: str = "all", strength: float = 0) -> str:
    return _call(director.make_luts, outdir, look, strength)


def director_mix_audio(ctx: ToolContext, shotlist: str, timeline: str, audio_dir: str, out: str,
                       music: str = "", stems: str = "", timeout: int = 0) -> str:
    return _call(director.mix_audio, shotlist, timeline, audio_dir, out, music, stems, timeout or None)


def director_loudnorm(ctx: ToolContext, src: str, dst: str, preset: str = "social", timeout: int = 0) -> str:
    return _call(director.loudnorm, src, dst, preset, timeout or None)


def director_burn_captions(ctx: ToolContext, video: str, captions: str, out: str, lang: str = "",
                           font_family: str = "", grab: float = -1, timeout: int = 0) -> str:
    return _call(director.burn_captions, video, captions, out, lang, font_family, grab, timeout or None)


def director_brand_mark(ctx: ToolContext, src: str, dst: str, text: str = "Y.M.M.", corner: str = "") -> str:
    return _call(director.brand_mark, src, dst, text, corner)


def director_qc(ctx: ToolContext, video: str, shotlist: str = "", contact_sheet: bool = True, timeout: int = 0,
                timeline: str = "") -> str:
    return _call(director.qc, video, shotlist, contact_sheet, timeout or None, timeline)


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
        "director_validate_shotlist until VALID, director_assemble, director_colour_match / director_make_luts, "
        "director_mix_audio, director_loudnorm, director_burn_captions, director_brand_mark, director_qc. "
        "Outputs are new files; never overwrite inputs. AI image/video/voice generation is not in this version: "
        "use the person's footage, stills or graphics and say so. Voice cloning: only the person's own voice or "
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
          r"music|wedding|documentary) (?:video|film|reel)s?|"
          r"(?:make|produce|direct|create)(?= (?:me )?(?:an? |the )?(?:[\w-]+ ){0,3}(?:video|film|reel|clip)s?\b))\b",
    skills=(director.SKILL,),
    fuzzy=("storyboard", "director"),
    how=_HOW,
    reads_only=(),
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
        "director_qc": "Checking the finished video",
        "director_consent_register": "Registering voice consent",
        "director_consent_log_output": "Logging a cloned voice clip",
    },
    tools=(
        Tool("director_status", "What Director mode can do on this computer: ffmpeg, ffprobe and numpy found or "
             "missing, the skill sections, the colour looks. Reads only.", obj({}), "safe", director_status),
        Tool("director_validate_shotlist", "Strictly check a shot list JSON (and optional style bible): schema, ids, "
             "characters, languages, SFX timing, transitions, scripture and consent fields. Returns VALID or every "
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
             "audio, luts, edit, captions, exports) with PROJECT_LOG.md and CREDITS.md. Creates files.",
             obj({"name": S, "root": S}, ["name"]), "risky", director_init_project),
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
             "into one WAV, with optional stems. Creates files.",
             obj({"shotlist": S, "timeline": S, "audio_dir": S, "out": S, "music": S, "stems": S, "timeout": INT},
                 ["shotlist", "timeline", "audio_dir", "out"]), "risky", director_mix_audio),
        Tool("director_loudnorm", "Two-pass loudness normalisation with a verified result: social -14 LUFS, "
             "podcast -16, broadcast -23 (true peak -1 dBTP). Creates a new file.",
             obj({"src": S, "dst": S, "preset": {"type": "string", "enum": list(director.PRESETS)}, "timeout": INT},
                 ["src", "dst"]), "risky", director_loudnorm),
        Tool("director_burn_captions", "Burn .srt/.vtt captions into a video in the platform safe zone, with font "
             "coverage checks for Bangla, Arabic and Urdu (refuses rather than showing boxes). grab >= 0 also "
             "saves a frame PNG to look at. Creates a new file.",
             obj({"video": S, "captions": S, "out": S, "lang": {"type": "string", "enum": list(director.CAPTION_LANGS)},
                  "font_family": S, "grab": N, "timeout": INT}, ["video", "captions", "out"]), "risky",
             director_burn_captions),
        Tool("director_brand_mark", "Add the small brand mark (default 'Y.M.M.') inside the safe area. Creates a "
             "new file.",
             obj({"src": S, "dst": S, "text": S, "corner": {"type": "string", "enum": list(director.CORNERS)}},
                 ["src", "dst"]), "risky", director_brand_mark),
        Tool("director_qc", "Automated QC of a finished video: format, size, duration vs plan, black or frozen "
             "frames, dead air, loudness, flicker; writes <video>.qc.json/.qc.md with the manual AI checklist and "
             "a contact sheet. Uses <video>.timeline.json (kept by the finishing tools) or timeline. Creates report files.",
             obj({"video": S, "shotlist": S, "contact_sheet": B, "timeout": INT, "timeline": S}, ["video"]), "risky", director_qc),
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
    ),
)
