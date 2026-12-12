"""Voice recommendations for a picked language: which stock voice, why, and what was not used.

Stdlib only. Every licence, size, engine and voice string comes from the licence-checked catalogue
(data/voices.json, data/engines.json, data/engine_registry.json) through _voices, _langs and
_registry; the only other facts interpolated are the language name and machine facts (installed,
gated, offline, graphics card). No speed claims are made anywhere.

Ranking is deterministic and applied in exactly this order:
  1. Licence is a hard gate. Only commercial-safe licences are candidates: a non-commercial (or
     unrecognised) licence, or an engine the registry marks EXCLUDE or not wired in (MMS-TTS and
     Habibi-TTS are always refused), is never picked. There is no share-alike ranking tier: a
     share-alike voice ranks like any other. If the voice that ends up first is share-alike, the
     card's status is "choice" and requires_explicit_choice is true (it is used only if you pick it).
  2. Offline beats online; in offline mode a voice that needs the internet is removed.
  3. Already installed beats needs a download. Being gated is not a ranking factor; it is stated as a fact.
  4. Smaller download wins. Sizes are compared at the precision the card shows them (a whole MB under
     1 GB, a tenth of a GB above), so voices that both read "328 MB" are equal and a few bytes of
     difference between two files never decide a pick.
  5. The voice must fit the graphics card (the 8 GB VRAM rule), a separate step after size: a model
     larger than the card's graphics memory ranks below one that fits, and with no confirmed
     graphics card a model of 1 GB or more ranks lower.
  6. Catalogue order breaks any remaining tie.
A credit-required licence (CC BY) does not change the rank; it is stated as a fact.

Sizes use decimal units everywhere (1 GB = 1,000,000,000 bytes): the card label, the 1 GB "large"
line and the graphics-memory comparison.

Named defaults (NAMED_DEFAULTS, chosen by the project owner and shown on the card as such):
  Bangla (bn)     -> Indic Parler-TTS, voice Aditi; Piper bn_BD (smaller, share-alike) is an alternative.
  English UK (en-GB) -> Kokoro, voice bf_emma; the smaller Piper voices (alba, vctk, cori) are alternatives.
A named default only overrides steps 4-6 (size, fit, catalogue order). It applies when it passes
the licence gate (step 1) and is not beaten by steps 2-3: if the user already has another voice
installed for the language and the named default is not installed, step 3 wins and the installed
voice is recommended. Every other language follows the strict ranking above.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import _langs as L
import _registry as R
import _voices as V

CHECKED = L.CHECKED
NAGRI = "If your Sylheti text is in Syloti Nagri script, write it in Bangla script or record it yourself."
SYLHETI_EXPLANATION = "Sylheti has no open voice yet, so your lines are spoken in standard Bangla."
_GB = 1_000_000_000
_COMMERCIAL = ("permissive", "share_alike")
_STATUS_LABEL = {"recommended": "Recommended", "fallback": "Fallback", "choice": "Your choice", "none": "No voice"}

# The project's chosen defaults: picker language code -> catalogue voice id.
NAMED_DEFAULTS: dict[str, str] = {
    "bn": "parler:Aditi",
    "en-GB": "kokoro:bf_emma",
}


# -- sizes and licences ------------------------------------------------------------------------------
def size_label(size_bytes: int) -> str:
    """Human size from catalogue bytes, decimal units: GB from 1,000,000,000 (3,766,620,054 -> '3.8 GB'), else MB."""
    n = int(size_bytes)
    if n >= _GB:
        return f"{n / _GB:.1f} GB"
    mb = n / 1_000_000
    if mb >= 10:
        return f"{mb:.0f} MB"
    return f"{mb:.1f}".rstrip("0").rstrip(".") + " MB"


def size_step(size_bytes: int) -> int:
    """Size at the precision size_label shows, in bytes: voices whose labels read the same are equal."""
    n = int(size_bytes)
    if n >= _GB:
        return round(n / 100_000_000) * 100_000_000
    if n >= 10_000_000:
        return round(n / 1_000_000) * 1_000_000
    return round(n / 100_000) * 100_000


def classify_licence(licence: str, verdict: str = "") -> str:
    """'permissive', 'share_alike', 'non_commercial' or 'other' for a catalogue licence string.

    The registry's exact licence classes win first; catalogue voice licences are descriptive
    ('CC BY 4.0 (dataset, University of Edinburgh)'), so those are matched by their licence name.
    A per-voice SHARE-ALIKE verdict (Piper) is decisive. Non-commercial is checked before
    share-alike so CC BY-NC-SA is non-commercial, never merely share-alike."""
    if str(verdict).strip().upper() == "SHARE-ALIKE":
        return "share_alike"
    if str(verdict).strip().upper() not in ("", "OK"):
        return "other"
    exact = R.licence_class(licence)
    if exact != "other":
        return exact
    lic = str(licence).strip().lower()
    if any(x in lic for x in ("cc-by-nc", "cc by-nc", "cc by nc", "non-commercial", "noncommercial", "cpml")):
        return "non_commercial"
    if any(x in lic for x in ("cc-by-sa", "cc by-sa", "cc by sa", "share-alike", "share alike", "gpl", "openrail")):
        return "share_alike"
    if any(x in lic for x in ("apache", "mit", "bsd", "cc0", "cc by", "cc-by", "public domain", "unlicense")):
        return "permissive"
    return "other"


def _credit_required(licence: str) -> bool:
    lic = str(licence).strip().lower()
    return lic.startswith("cc by") or lic.startswith("cc-by")


# -- what a voice needs installed (words for the fact, commands for the Copy buttons) -----------------
_COMMAND_PREFIXES = (("python -m pip install ", "Install with pip", ""), ("Windows: ", "Windows", "Windows: "),
                     ("macOS: ", "macOS", "macOS: "))


def needs_parts(software_missing: str) -> tuple[str, list[dict[str, str]]]:
    """('the kokoro package', [{'label': 'Install with pip', 'command': 'python -m pip install ...'}]).

    Splits the catalogue's 'what to install' sentence into plain words and the copyable commands
    (pip, winget, brew). A part that is not a command (a licence note, 'your package manager') stays in the words."""
    text = str(software_missing or "").strip()
    if not text:
        return "", []
    m = re.match(r"^(.*?) \((.*)\)$", text)
    if not m:
        return text, []
    name, inner = m.group(1), m.group(2)
    commands: list[dict[str, str]] = []
    notes: list[str] = []
    for part in (p.strip() for p in inner.split(";")):
        for prefix, label, strip in _COMMAND_PREFIXES:
            if part.startswith(prefix):
                cmd = part[len(strip):] if strip else part
                if cmd.startswith(("winget ", "brew ", "python ")):
                    commands.append({"label": label, "command": cmd})
                    break
        else:
            if part:
                notes.append(part)
    words = name + (f" ({'; '.join(notes)})" if notes else "")
    return words, commands


# -- the machine --------------------------------------------------------------------------------------
def _normalise_machine(machine: dict[str, Any] | None) -> dict[str, Any]:
    m = dict(machine or {})
    offline = m.get("offline", False)
    if isinstance(offline, str):
        offline = offline.strip().lower() in ("1", "true", "yes", "on")
    gpu = m.get("gpu")
    if isinstance(gpu, dict):
        gpu = True if gpu else None
    elif gpu is not True and gpu is not False:
        gpu = None
    installed = m.get("installed") or []
    if isinstance(installed, str):
        installed = installed.split(",")
    vram = m.get("vram_gb", m.get("vram"))
    try:
        vram_gb = float(vram) if vram is not None else None
    except (TypeError, ValueError):
        vram_gb = None
    if vram_gb is not None and not 0 < vram_gb <= 1024:
        vram_gb = None
    return {"offline": bool(offline), "gpu": gpu, "vram_gb": vram_gb,
            "installed": {str(x).strip() for x in installed if str(x).strip()}}


def machine_block(machine: dict[str, Any] | None) -> dict[str, Any]:
    """The machine facts a ranking used, as the API reports them: {gpu, vram_gb, installed, offline}."""
    m = _normalise_machine(machine)
    return {"gpu": m["gpu"], "vram_gb": m["vram_gb"], "installed": sorted(m["installed"]), "offline": m["offline"]}


def _is_installed(cand: dict[str, Any], installed: set[str]) -> bool:
    vid = cand["voice_id"]
    if cand["engine"] in installed or vid in installed or vid.split("#", 1)[0] in installed:
        return True
    return any(x.startswith(vid.split("#", 1)[0] + "#") for x in installed)


# -- candidates ---------------------------------------------------------------------------------------
def build_candidate(engine: str, voice: str, licence: str, size_bytes: int, *, engine_name: str = "",
                    licence_class: str = "", offline: bool = True, gated: bool = False, gated_note: str = "",
                    credit: str | None = None, software_missing: str = "", catalogue_index: int = 0,
                    voice_id: str = "") -> dict[str, Any]:
    """One rankable voice. Catalogue candidates are built from the catalogue; tests build synthetic
    ones the same way. A missing or non-positive size raises ValueError/TypeError: the caller leaves that voice out."""
    size = int(size_bytes)
    if size <= 0:
        raise ValueError("a voice needs a positive download size")
    return {"engine": engine, "engine_name": engine_name or engine, "voice": voice,
            "voice_id": voice_id or f"{engine}:{voice}", "licence": str(licence),
            "licence_class": licence_class or classify_licence(licence), "size_bytes": size,
            "offline": bool(offline), "gated": bool(gated), "gated_note": gated_note, "credit": credit,
            "software_missing": software_missing, "catalogue_index": int(catalogue_index)}


def _eligible(cand: dict[str, Any], machine: dict[str, Any]) -> bool:
    if cand["licence_class"] not in _COMMERCIAL:  # non-commercial or unrecognised: never a candidate
        return False
    entry = R.entry(cand["engine"])
    if entry is not None and (entry.get("verdict") == "EXCLUDE" or entry.get("status") != "active"):
        return False
    if machine["offline"] and not cand["offline"]:
        return False
    return True


def _fit_tier(cand: dict[str, Any], machine: dict[str, Any]) -> int:
    """0 when the voice fits the graphics card (the 8 GB VRAM rule), 1 when it does not.

    Under 1 GB always fits. A larger model fits when its size is within the card's graphics memory;
    with a confirmed card of unknown memory it fits; with no confirmed card it does not."""
    size = cand["size_bytes"]
    if size < _GB:
        return 0
    vram_gb = machine.get("vram_gb")
    if vram_gb is not None:
        return 0 if size <= vram_gb * _GB else 1
    return 0 if machine["gpu"] is True else 1


def _tiers(cand: dict[str, Any], machine: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """The ranking key, one slot per rule: offline, installed, size, GPU fit, catalogue order."""
    installed = _is_installed(cand, machine["installed"])
    return (0 if cand["offline"] else 1, 0 if installed else 1, size_step(cand["size_bytes"]),
            _fit_tier(cand, machine), cand["catalogue_index"])


def _named_default(code: str, ranked: list[dict[str, Any]], machine: dict[str, Any]) -> dict[str, Any] | None:
    """The project's chosen default when it passes the licence gate and is not beaten by offline or installed."""
    wanted = NAMED_DEFAULTS.get(code)
    if not wanted or not ranked:
        return None
    named = next((c for c in ranked if c["voice_id"].split("#", 1)[0] == wanted), None)
    if named is None:
        return None
    best = min(_tiers(c, machine)[:2] for c in ranked)
    return named if _tiers(named, machine)[:2] == best else None


def rank_candidates(candidates: list[dict[str, Any]], machine: dict[str, Any] | None = None,
                    code: str = "") -> list[dict[str, Any]]:
    """The eligible candidates, best first, by the ranking in the module docstring."""
    m = _normalise_machine(machine)
    ranked = sorted((c for c in candidates if _eligible(c, m)), key=lambda c: _tiers(c, m))
    named = _named_default(code, ranked, m)
    if named is not None:
        ranked = [named] + [c for c in ranked if c is not named]
    return ranked


def _public(cand: dict[str, Any], machine: dict[str, Any]) -> dict[str, Any]:
    _words, commands = needs_parts(cand["software_missing"])
    return {"engine": cand["engine"], "engine_name": cand["engine_name"], "voice": cand["voice"],
            "voice_id": cand["voice_id"], "licence": cand["licence"], "licence_class": cand["licence_class"],
            "size_bytes": cand["size_bytes"], "size_label": size_label(cand["size_bytes"]),
            "offline": cand["offline"], "installed": _is_installed(cand, machine["installed"]),
            "gated": cand["gated"], "credit": cand["credit"], "software_missing": cand["software_missing"],
            "install_commands": commands}


def _share_alike_clause(alt: dict[str, Any]) -> str:
    if alt["licence_class"] != "share_alike":
        return ""
    licence = re.sub(r"\s*-\s*share-alike\s*$", "", alt["licence"])
    return f" Its licence ({licence}) is share-alike, so it is used only if you choose it."


def _short_name(name: str) -> str:
    """'English - British' -> 'English (British)'; 'Bangla (Bengali)' -> 'Bangla'."""
    m = re.match(r"^(.*?)\s+-\s+(.*)$", name)
    return f"{m.group(1)} ({m.group(2)})" if m else name.split(" (")[0]


def _reason(alt: dict[str, Any], pick: dict[str, Any], machine: dict[str, Any], name: str, named: bool) -> str:
    """One factual reason this alternative ranks below the pick: the first ranking factor that
    differs (offline, installed, size, GPU fit, catalogue order), then a credit requirement."""
    a, p = _tiers(alt, machine), _tiers(pick, machine)
    sa = _share_alike_clause(alt)
    if a[0] != p[0]:
        return "It needs an internet connection, so a voice that runs on this computer ranks above it." + sa
    if a[1] != p[1]:
        return (f"It is not installed yet ({size_label(alt['size_bytes'])} to download), while the "
                "recommended voice is already on this computer." + sa)
    if named and a[2:] < p[2:]:
        return (f"It is a smaller download ({size_label(alt['size_bytes'])}), but {pick['voice']} is this "
                f"project's chosen default for {_short_name(name)}." + sa)
    if a[2] != p[2]:
        return (f"It is a larger download ({size_label(alt['size_bytes'])} against "
                f"{size_label(pick['size_bytes'])})." + sa)
    if a[3] != p[3]:
        if machine.get("vram_gb") is not None:
            return (f"It is a large model ({size_label(alt['size_bytes'])}) and does not fit this "
                    f"computer's graphics memory ({machine['vram_gb']:g} GB), so a model that fits ranks above it." + sa)
        found = "no graphics card was found" if machine["gpu"] is False else "no graphics card was confirmed"
        return f"It is a large model ({size_label(alt['size_bytes'])}) and {found}, so a smaller model ranks above it." + sa
    if alt["credit"] and not pick["credit"]:
        return f"Its licence ({alt['licence']}) requires a credit line." + sa
    return f"It is listed after {pick['voice']} in the voice catalogue for {name}." + sa


def _gated_fact(pick: dict[str, Any]) -> str:
    """The catalogue's gated-download note, without its pointer to 'copyable steps' the card does not show."""
    note = str(pick["gated_note"] or "").strip()
    note = re.sub(r":? ?the copyable steps[^.]*\.?$", "", note).rstrip(" .,:")
    return (note + ".") if note else "The download is gated: you sign in and accept the terms once."


def _justification(pick: dict[str, Any], machine: dict[str, Any], name: str, *, ranked: list[dict[str, Any]],
                   named: bool, named_skipped: dict[str, Any] | None) -> list[str]:
    facts = []
    if pick["licence_class"] == "share_alike":
        facts.append(f"Licence: {pick['licence']}. It is share-alike, so it is used only if you choose it.")
    else:
        facts.append(f"Licence: {pick['licence']}. It allows commercial use.")
    facts.append("It runs offline on this computer." if pick["offline"]
                 else "It needs an internet connection; it does not run on this computer.")
    if _is_installed(pick, machine["installed"]):
        facts.append(f"Already installed on this computer ({size_label(pick['size_bytes'])}).")
    else:
        facts.append(f"Download size: {size_label(pick['size_bytes'])}.")
        if pick["gated"]:
            facts.append(_gated_fact(pick))
    if pick["credit"]:
        facts.append(f"Credit required: {pick['credit']}")
    if pick["software_missing"]:
        words, commands = needs_parts(pick["software_missing"])
        facts.append(f"Also needs {words}." + (" Install command below." if commands else ""))
    if named:
        text = (f"This is the project's chosen default for {_short_name(name)}"
                + (f": the catalogue lists it first for {_short_name(name)}" if pick["catalogue_index"] == 0 else "")
                + f", and its licence is {pick['licence']}.")
        smaller = [c for c in ranked if c is not pick and _tiers(c, machine)[2:] < _tiers(pick, machine)[2:]]
        if smaller:
            s = smaller[0]
            text += f" A smaller voice exists ({_short_name(s['engine_name'])} {s['voice']}, {size_label(s['size_bytes'])}); it is under Other options."
            text += _share_alike_clause(s)
        facts.append(text)
    elif named_skipped is not None:
        facts.append(f"{named_skipped['voice']} is this project's chosen default for {_short_name(name)}, but it is "
                     f"not installed and {pick['voice']} is, so the installed voice is recommended.")
    if pick["size_bytes"] >= _GB and machine.get("vram_gb") is not None:
        if pick["size_bytes"] <= machine["vram_gb"] * _GB:
            facts.append(f"It fits this computer's graphics memory ({machine['vram_gb']:g} GB).")
        else:
            facts.append("It does not fit this computer's graphics memory "
                         f"({machine['vram_gb']:g} GB), and this is a large model; it is still "
                         f"the recommended voice for {name} under the ranking rules.")
    elif pick["size_bytes"] >= _GB and machine["gpu"] is False:
        facts.append("No graphics card was found on this computer, and this is a large model; it is still "
                     f"the recommended voice for {name} under the ranking rules.")
    if machine["offline"]:
        facts.append("Offline mode is on, so only voices that run on this computer are offered.")
    return facts


def _copy_text(name: str, rec: dict[str, Any]) -> str:
    lines = [f"{name} voice recommendation", f"Status: {_STATUS_LABEL[rec['status']]}"]
    pick = rec["pick"]
    if pick:
        where = "Offline" if pick["offline"] else "Online"
        lines.append(f"Pick: {pick['engine_name']} · {pick['voice']} · {pick['licence']} · "
                     f"{pick['size_label']} · {where}")
    else:
        lines.append("Pick: no voice available yet.")
    lines.append(rec["explanation"])
    if rec.get("nagri"):
        lines.append(rec["nagri"])
    lines += [f"- {fact}" for fact in rec["justification"]]
    if pick and pick.get("install_commands"):
        lines.append("Install:")
        lines += [f"  {c['command']}" for c in pick["install_commands"]]
    if rec["alternatives"]:
        lines.append("Other options:")
        for alt in rec["alternatives"]:
            where = "Offline" if alt["offline"] else "Online"
            lines.append(f"- {alt['engine_name']} · {alt['voice']} · {alt['licence']} · "
                         f"{alt['size_label']} · {where} — {alt['reason']}")
    not_used = [(r["name"], r["why"]) for r in rec["refused"]] + [(u["name"], u["why"]) for u in rec["unverified"]]
    if not_used:
        lines.append("Not used:")
        for engine_name, why in not_used:
            lines.append(f"- {engine_name} — {why.removeprefix('Not used: ')}")
    lines.append(f"Checked: {rec['checked']}")
    return "\n".join(lines)


def recommend_from_candidates(code: str, name: str, candidates: list[dict[str, Any]],
                              machine: dict[str, Any] | None = None, *, note: str = "",
                              refused: list[dict[str, Any]] | None = None,
                              unverified: list[dict[str, Any]] | None = None,
                              left_out: int = 0) -> dict[str, Any]:
    """A recommendation card from a candidate list (the catalogue path and synthetic tests share this).
    left_out is how many catalogue voices for this language could not be read and were skipped."""
    m = _normalise_machine(machine)
    if refused is None or unverified is None:
        try:
            table = L.engine_table()
        except Exception:  # noqa: BLE001 - the refused list is context; never fail the card for it
            table = {"refused": [], "unverified": []}
        refused = table["refused"] if refused is None else refused
        unverified = table["unverified"] if unverified is None else unverified
    ranked = rank_candidates(candidates, m, code)
    rec: dict[str, Any] = {"status": "none", "pick": None, "explanation": "", "justification": [],
                           "alternatives": [], "refused": refused, "unverified": unverified,
                           "fallback": None, "nagri": None, "requires_explicit_choice": False,
                           "named_default": False, "copy_text": "", "checked": CHECKED}
    if not ranked:
        rec["explanation"] = f"No voice available yet for {name}."
        facts = [note] if note else ["You get copy-ready lines to record yourself; nothing is faked."]
        if m["offline"]:
            facts.append("Offline mode is on, so only voices that run on this computer are offered.")
        rec["justification"] = facts
    else:
        pick = ranked[0]
        wanted = NAMED_DEFAULTS.get(code)
        is_named = bool(wanted) and pick["voice_id"].split("#", 1)[0] == wanted
        skipped = None
        if wanted and not is_named:
            skipped = next((c for c in candidates if c["voice_id"].split("#", 1)[0] == wanted and _eligible(c, m)), None)
        rec["pick"] = _public(pick, m)
        rec["named_default"] = is_named
        rec["alternatives"] = [{**_public(alt, m), "reason": _reason(alt, pick, m, name, is_named)} for alt in ranked[1:]]
        rec["justification"] = _justification(pick, m, name, ranked=ranked, named=is_named, named_skipped=skipped)
        if pick["licence_class"] == "share_alike":
            rec["status"] = "choice"
            rec["requires_explicit_choice"] = True
            where = "runs offline" if pick["offline"] else "needs an internet connection"
            rec["explanation"] = (f"The first voice on our list for {name} is {pick['engine_name']} voice "
                                  f"{pick['voice']}: {size_label(pick['size_bytes'])} download, {where}, "
                                  f"{pick['licence']} licence. Its licence is share-alike, so it is used "
                                  "only if you choose it.")
        else:
            rec["status"] = "recommended"
            # What it is (engine, size, offline or online, licence), then what it does in one plain line.
            short = _short_name(name)
            where = "runs offline" if pick["offline"] else "needs an internet connection"
            does = (f"Reads your {short} lines aloud on this computer." if pick["offline"]
                    else f"Reads your {short} lines aloud using an internet connection.")
            rec["explanation"] = (f"{pick['engine_name']} voice {pick['voice']}: "
                                  f"{size_label(pick['size_bytes'])} download, {where}, "
                                  f"{pick['licence']} licence. {does}")
    if left_out:
        rec["justification"].append(f"{left_out} catalogue {'entry' if left_out == 1 else 'entries'} for this language "
                                    "could not be read and "
                                    f"{'was' if left_out == 1 else 'were'} left out.")
    rec["copy_text"] = _copy_text(name, rec)
    return rec


# -- from the catalogue ---------------------------------------------------------------------------------
class _Context:
    """Catalogue data loaded once for a batch of recommendations."""

    def __init__(self) -> None:
        self.catalogue = V.catalogue()
        self.locales: dict[str, Any] = self.catalogue["locales"]
        self.rows = {row["code"]: row for row in L.language_list()}
        table = L.engine_table()
        self.refused, self.unverified = table["refused"], table["unverified"]
        self._sizes: dict[str, int] = {}
        self._credits: dict[str, str] = {}
        self._software: dict[str, str] = {}

    def size(self, engine: str, voice: str) -> int:
        key = f"{engine}:{voice}"
        if key not in self._sizes:
            self._sizes[key] = sum(int(meta["size"]) for _folder, files in V.folders(engine, voice)
                                   for meta in files.values())
        return self._sizes[key]

    def credit(self, engine: str, voice: str) -> str:
        key = f"{engine}:{voice}"
        if key not in self._credits:
            self._credits[key] = V.credit(engine, voice)
        return self._credits[key]

    def software(self, engine: str) -> str:
        if engine not in self._software:
            self._software[engine] = V.missing_software(engine)
        return self._software[engine]

    def _candidate(self, index: int, vid: str) -> dict[str, Any]:
        engines = self.catalogue["engines"]
        engine, _, rest = vid.partition(":")
        voice = rest.split("#", 1)[0]
        verdict = ""
        if engine == "kokoro":
            licence = V.kokoro_pins()["licence"]
        elif engine == "piper":
            per_voice = engines["piper"]["voices"][voice]
            licence, verdict = per_voice["licence"], per_voice.get("verdict", "")
        else:
            licence = engines[engine]["licence"]
        if not str(licence or "").strip():
            raise ValueError(f"no licence recorded for {vid}")
        gated_note = str(engines.get(engine, {}).get("gated") or "")
        return build_candidate(
            engine, voice, licence, self.size(engine, voice),
            engine_name=(R.entry(engine) or {}).get("name", engine),
            licence_class=classify_licence(licence, verdict), offline=True,
            gated=bool(gated_note), gated_note=gated_note,
            credit=self.credit(engine, voice) if _credit_required(licence) else None,
            software_missing=self.software(engine), catalogue_index=index, voice_id=vid)

    def candidates(self, code: str) -> tuple[list[dict[str, Any]], int]:
        """Rankable voices for a language, and how many catalogue entries could not be read (left out)."""
        entry = self.locales.get(code) or {}
        out: list[dict[str, Any]] = []
        left_out = 0
        voices = entry.get("voices") if isinstance(entry, dict) else None
        for index, vid in enumerate(voices if isinstance(voices, list) else []):
            try:
                if not isinstance(vid, str):
                    raise ValueError("a voice id must be text")
                out.append(self._candidate(index, vid))
            except Exception:  # noqa: BLE001 - a missing voice, licence, engine or size drops that voice only
                left_out += 1
        return out, left_out

    def recommend(self, code: str, machine: dict[str, Any]) -> dict[str, Any]:
        row = self.rows.get(code, {})
        name = row.get("name", code)
        if L.base(code) == "syl":
            bn = self.recommend("bn", machine)
            fallback = row.get("fallback") or {"to": "bn", "label": "Standard Bangla",
                                               "note": L.coverage("syl")["fallback"]["note"]}
            rec = {"status": "fallback", "pick": bn["pick"], "explanation": SYLHETI_EXPLANATION,
                   "justification": [fallback["note"], *bn["justification"]],
                   "alternatives": bn["alternatives"], "refused": self.refused,
                   "unverified": self.unverified, "fallback": fallback, "nagri": NAGRI,
                   "requires_explicit_choice": bn["requires_explicit_choice"],
                   "named_default": bn["named_default"], "copy_text": "", "checked": CHECKED}
            rec["copy_text"] = _copy_text(name, rec)
            return rec
        candidates, left_out = self.candidates(code)
        return recommend_from_candidates(code, name, candidates, machine,
                                         note=row.get("note", ""), refused=self.refused,
                                         unverified=self.unverified, left_out=left_out)

    def safe_recommend(self, code: str, machine: dict[str, Any]) -> dict[str, Any] | None:
        """recommend(), but a language whose entry is malformed gets a 'No voice available yet' card, never an error."""
        try:
            return self.recommend(code, machine)
        except Exception:  # noqa: BLE001
            try:
                name = self.rows.get(code, {}).get("name", code)
                return recommend_from_candidates(
                    code, name, [], machine, refused=self.refused, unverified=self.unverified,
                    note="The voice list for this language could not be read, so no voice is recommended.")
            except Exception:  # noqa: BLE001
                return None


def recommend(code: str, machine: dict[str, Any] | None = None) -> dict[str, Any]:
    """The recommendation card for one picker language code ('bn', 'en-GB', 'syl', 'ta', ...)."""
    code = L.known(code) or str(code or "")
    card = _Context().safe_recommend(code, _normalise_machine(machine))
    if card is None:
        raise RuntimeError("the voice catalogue could not be read")
    return card


def recommend_all(machine: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Recommendation cards for every picker language, keyed by code, in picker order.

    A language whose entry cannot be read is left out of the result (the screen then shows its plain
    coverage line); if the whole catalogue cannot be read the result is empty. It never raises."""
    try:
        ctx = _Context()
    except Exception:  # noqa: BLE001
        return {}
    m = _normalise_machine(machine)
    out: dict[str, dict[str, Any]] = {}
    for code in ctx.rows:
        card = ctx.safe_recommend(code, m)
        if card is not None:
            out[code] = card
    return out


def installed_voice_ids(models_root: Path) -> list[str]:
    """Catalogue voice_ids whose pinned files are all present at the right size under models_root."""
    root = Path(models_root)
    if not root.is_dir():
        return []
    out: list[str] = []
    seen: set[str] = set()
    for entry in V.catalogue()["locales"].values():
        voices = entry.get("voices") if isinstance(entry, dict) else None
        for vid in (v for v in (voices if isinstance(voices, list) else []) if isinstance(v, str)):
            if vid in seen:
                continue
            seen.add(vid)
            engine, _, rest = vid.partition(":")
            try:
                if not V.missing_files(root, engine, rest.split("#", 1)[0]):
                    out.append(vid)
            except Exception:  # noqa: BLE001 - a probe failure must not break the route
                continue
    return out
