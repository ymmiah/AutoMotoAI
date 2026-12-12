"""Voice recommendations for a picked language: which stock voice, why, and what was not used.

Stdlib only. Every licence, size, engine and voice string comes from the licence-checked catalogue
(data/voices.json, data/engines.json, data/engine_registry.json) through _voices, _langs and
_registry; the only other facts interpolated are the language name and machine facts (installed,
gated, offline, graphics card). No speed claims are made anywhere.

Ranking is deterministic, in this order: (1) licence is a hard gate -- only commercial-safe
licences are candidates, so a non-commercial (or unrecognised) licence, or an engine the
registry marks EXCLUDE or not wired in (MMS-TTS and Habibi-TTS are always refused), is never
picked; share-alike voices rank below permissive ones and are never picked silently (if only
share-alike voices remain, the status is "choice" and requires_explicit_choice is true).
(2) Offline beats online; in offline mode a voice that needs the internet is removed.
(3) Already installed beats needs a download, and a ready download beats a gated one.
(4) Smaller download wins: a model of 1 GiB or more counts as large and ranks below smaller
ones, while smaller models are close enough that catalogue order decides between them.
(5) The voice must fit the graphics card (the 8 GB VRAM rule): a model larger than the card's
graphics memory ranks below one that fits, and with no confirmed graphics card a large model
ranks lower. (6) Catalogue order breaks any remaining tie. A credit-required licence (CC BY)
does not change the rank; it is stated as a fact.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import _langs as L
import _registry as R
import _voices as V

CHECKED = L.CHECKED
NAGRI = "If your Sylheti text is in Syloti Nagri script, write it in Bangla script or record it yourself."
SYLHETI_EXPLANATION = "Sylheti has no open voice yet, so your lines are spoken in standard Bangla."
_GIB = 1024 ** 3
_LICENCE_TIER = {"permissive": 0, "share_alike": 1}
_STATUS_LABEL = {"recommended": "Recommended", "fallback": "Fallback", "choice": "Your choice", "none": "No voice"}


# -- sizes and licences ------------------------------------------------------------------------------
def size_label(size_bytes: int) -> str:
    """Human size from catalogue bytes: MB under 1 GiB, GB above (3,766,620,054 -> '3.8 GB')."""
    n = int(size_bytes)
    if n >= _GIB:
        return f"{n / 1_000_000_000:.1f} GB"
    mb = n / 1_000_000
    if mb >= 10:
        return f"{mb:.0f} MB"
    return f"{mb:.1f}".rstrip("0").rstrip(".") + " MB"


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
    ones the same way to exercise the gates (online, share-alike-only, non-commercial)."""
    return {"engine": engine, "engine_name": engine_name or engine, "voice": voice,
            "voice_id": voice_id or f"{engine}:{voice}", "licence": licence,
            "licence_class": licence_class or classify_licence(licence), "size_bytes": int(size_bytes),
            "offline": bool(offline), "gated": bool(gated), "gated_note": gated_note, "credit": credit,
            "software_missing": software_missing, "catalogue_index": int(catalogue_index)}


def _eligible(cand: dict[str, Any], machine: dict[str, Any]) -> bool:
    if cand["licence_class"] not in _LICENCE_TIER:  # non-commercial or unrecognised: never a candidate
        return False
    entry = R.entry(cand["engine"])
    if entry is not None and (entry.get("verdict") == "EXCLUDE" or entry.get("status") != "active"):
        return False
    if machine["offline"] and not cand["offline"]:
        return False
    return True


def _fit_tier(cand: dict[str, Any], machine: dict[str, Any]) -> int:
    """Smaller download wins, and the voice must fit the graphics card (the 8 GB VRAM rule).

    A model of 1 GiB or more is large: it ranks below smaller models unless it fits the card.
    With known graphics memory, fit is size against VRAM; with a confirmed card but unknown
    memory, every catalogue voice fits an 8 GB card; with no confirmed card, large ranks lower."""
    size = cand["size_bytes"]
    if size < _GIB:
        return 0
    vram_gb = machine.get("vram_gb")
    if vram_gb is not None:
        return 0 if size <= vram_gb * _GIB else 1
    return 0 if machine["gpu"] is True else 1


def _tiers(cand: dict[str, Any], machine: dict[str, Any]) -> tuple[int, int, int, int]:
    installed = _is_installed(cand, machine["installed"])
    install_tier = 0 if installed else (2 if cand["gated"] else 1)
    return (_LICENCE_TIER[cand["licence_class"]], 0 if cand["offline"] else 1, install_tier,
            _fit_tier(cand, machine))


def rank_candidates(candidates: list[dict[str, Any]], machine: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The eligible candidates, best first, by the ranking in the module docstring."""
    m = _normalise_machine(machine)
    eligible = [c for c in candidates if _eligible(c, m)]
    return sorted(eligible, key=lambda c: (*_tiers(c, m), c["catalogue_index"]))


def _public(cand: dict[str, Any], machine: dict[str, Any]) -> dict[str, Any]:
    return {"engine": cand["engine"], "engine_name": cand["engine_name"], "voice": cand["voice"],
            "voice_id": cand["voice_id"], "licence": cand["licence"], "licence_class": cand["licence_class"],
            "size_bytes": cand["size_bytes"], "size_label": size_label(cand["size_bytes"]),
            "offline": cand["offline"], "installed": _is_installed(cand, machine["installed"]),
            "gated": cand["gated"], "credit": cand["credit"], "software_missing": cand["software_missing"]}


def _reason(alt: dict[str, Any], pick: dict[str, Any], machine: dict[str, Any], name: str) -> str:
    """One factual reason this alternative ranks below the pick: the first ranking factor that
    differs, then a credit requirement, then catalogue order."""
    a, p = _tiers(alt, machine), _tiers(pick, machine)
    if a[0] != p[0]:
        return (f"Share-alike licence ({alt['licence']}): it is offered only if you choose it, "
                "so it is never picked for you.")
    if a[1] != p[1]:
        return "It needs an internet connection, so a voice that runs on this computer ranks above it."
    if a[2] != p[2]:
        if a[2] == 2 and p[2] == 0:
            return ("Its download is gated and it is not installed yet, while the recommended voice "
                    "is already on this computer.")
        if a[2] == 2:
            return ("Its download is gated (you sign in and accept the terms once), so a voice that "
                    "can be fetched straight away ranks above it.")
        return (f"It is not installed yet ({size_label(alt['size_bytes'])} to download), while the "
                "recommended voice is already on this computer.")
    if a[3] != p[3]:
        if machine.get("vram_gb") is not None:
            return (f"It is a large model ({size_label(alt['size_bytes'])}) and does not fit this "
                    f"computer's graphics memory ({machine['vram_gb']:g} GB), so smaller models rank above it.")
        found = "no graphics card was found" if machine["gpu"] is False else "no graphics card was confirmed"
        return f"It is a large model ({size_label(alt['size_bytes'])}) and {found}, so smaller models rank above it."
    if alt["credit"] and not pick["credit"]:
        return f"Its licence ({alt['licence']}) requires a credit line."
    return f"It is listed after {pick['voice']} in the voice catalogue for {name}."


def _justification(pick: dict[str, Any], machine: dict[str, Any], name: str) -> list[str]:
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
            facts.append(pick["gated_note"] or "The download is gated: you sign in and accept the terms once.")
    if pick["credit"]:
        facts.append(f"Credit required: {pick['credit']}")
    if pick["software_missing"]:
        facts.append(f"Also needs {pick['software_missing']}.")
    if pick["size_bytes"] >= _GIB and machine.get("vram_gb") is not None:
        if pick["size_bytes"] <= machine["vram_gb"] * _GIB:
            facts.append(f"It fits this computer's graphics memory ({machine['vram_gb']:g} GB).")
        else:
            facts.append("It does not fit this computer's graphics memory "
                         f"({machine['vram_gb']:g} GB), and this is a large model; it is still "
                         f"the recommended voice for {name} under the licence rules.")
    elif pick["size_bytes"] >= _GIB and machine["gpu"] is False:
        facts.append("No graphics card was found on this computer, and this is a large model; it is still "
                     f"the recommended voice for {name} under the licence rules.")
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
                              unverified: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """A recommendation card from a candidate list (the catalogue path and synthetic tests share this)."""
    m = _normalise_machine(machine)
    if refused is None or unverified is None:
        table = L.engine_table()
        refused = table["refused"] if refused is None else refused
        unverified = table["unverified"] if unverified is None else unverified
    ranked = rank_candidates(candidates, m)
    rec: dict[str, Any] = {"status": "none", "pick": None, "explanation": "", "justification": [],
                           "alternatives": [], "refused": refused, "unverified": unverified,
                           "fallback": None, "nagri": None, "requires_explicit_choice": False,
                           "copy_text": "", "checked": CHECKED}
    if not ranked:
        rec["explanation"] = f"No voice available yet for {name}."
        facts = [note] if note else ["You get copy-ready lines to record yourself; nothing is faked."]
        if m["offline"]:
            facts.append("Offline mode is on, so only voices that run on this computer are offered.")
        rec["justification"] = facts
    else:
        pick = ranked[0]
        rec["pick"] = _public(pick, m)
        rec["alternatives"] = [{**_public(alt, m), "reason": _reason(alt, pick, m, name)} for alt in ranked[1:]]
        rec["justification"] = _justification(pick, m, name)
        if pick["licence_class"] == "share_alike":
            rec["status"] = "choice"
            rec["requires_explicit_choice"] = True
            where = "runs offline" if pick["offline"] else "needs an internet connection"
            rec["explanation"] = (f"The only voice on our list for {name} is {pick['engine_name']} voice "
                                  f"{pick['voice']}: {size_label(pick['size_bytes'])} download, {where}, "
                                  f"{pick['licence']} licence. Its licence is share-alike, so it is used "
                                  "only if you choose it.")
        else:
            rec["status"] = "recommended"
            # What it is (engine, size, offline or online, licence), then what it does in one plain line.
            short = name.split(" - ")[0].split(" (")[0]
            where = "runs offline" if pick["offline"] else "needs an internet connection"
            does = (f"Reads your {short} lines aloud on this computer." if pick["offline"]
                    else f"Reads your {short} lines aloud using an internet connection.")
            rec["explanation"] = (f"{pick['engine_name']} voice {pick['voice']}: "
                                  f"{size_label(pick['size_bytes'])} download, {where}, "
                                  f"{pick['licence']} licence. {does}")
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

    def candidates(self, code: str) -> list[dict[str, Any]]:
        entry = self.locales.get(code) or {}
        engines = self.catalogue["engines"]
        out = []
        for index, vid in enumerate(entry.get("voices", [])):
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
            gated_note = str(engines.get(engine, {}).get("gated") or "")
            out.append(build_candidate(
                engine, voice, licence, self.size(engine, voice),
                engine_name=(R.entry(engine) or {}).get("name", engine),
                licence_class=classify_licence(licence, verdict), offline=True,
                gated=bool(gated_note), gated_note=gated_note,
                credit=self.credit(engine, voice) if _credit_required(licence) else None,
                software_missing=self.software(engine), catalogue_index=index, voice_id=vid))
        return out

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
                   "copy_text": "", "checked": CHECKED}
            rec["copy_text"] = _copy_text(name, rec)
            return rec
        return recommend_from_candidates(code, name, self.candidates(code), machine,
                                         note=row.get("note", ""), refused=self.refused,
                                         unverified=self.unverified)


def recommend(code: str, machine: dict[str, Any] | None = None) -> dict[str, Any]:
    """The recommendation card for one picker language code ('bn', 'en-GB', 'syl', 'ta', ...)."""
    code = L.known(code) or str(code or "")
    return _Context().recommend(code, _normalise_machine(machine))


def recommend_all(machine: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Recommendation cards for every picker language, keyed by code, in picker order."""
    ctx = _Context()
    m = _normalise_machine(machine)
    return {code: ctx.recommend(code, m) for code in ctx.rows}


def installed_voice_ids(models_root: Path) -> list[str]:
    """Catalogue voice_ids whose pinned files are all present at the right size under models_root."""
    root = Path(models_root)
    if not root.is_dir():
        return []
    out: list[str] = []
    seen: set[str] = set()
    for entry in V.catalogue()["locales"].values():
        for vid in entry.get("voices", []):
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
