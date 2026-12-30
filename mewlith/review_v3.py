"""Mewlith Review v3 — own code, stdlib only, model-optional.

Adds on top of review_core (v2 deterministic verdict):
- Whole-codebase context: symbol/import/reference index from supplied
  file texts (never executes them), impact/blast-radius for changed
  files, related-test mapping.
- Change stack: a big diff split into ordered review layers with
  dependencies, size and risk per layer.
- Triage queue: rank many reviews by risk/value, flag duplicates by
  file+fingerprint overlap, assign a lane.
- Sandbox proof: a proof plan per finding and an injected-runner
  executor with timeout. This module never runs diff code itself;
  the app supplies a disposable-sandbox runner. No proof = unproven.
- Learning rules: accept / false-positive feedback adjusts rule
  state with counts and an audit trail; a rule is only snoozed after
  repeated false positives, and never silently.
- Fix loop: a gated state machine. Merge is owner-only, always.

No third-party names, code or branding. Any LLM stays adviser-only
through review_core; v3 context only enriches its budgeted prompt.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import asdict, dataclass, field

try:  # package-relative first (in-app), plain module second (standalone)
    from .review_core import Finding, group_of, review as _review_v2
except ImportError:  # pragma: no cover - exercised by standalone tests
    from review_core import Finding, group_of, review as _review_v2

CONTRACT_VERSION = "mewlith-review/3"
MAX_INDEX_FILES = 5_000
MAX_INDEX_CHARS = 20_000_000
MAX_FILE_CHARS = 400_000

_SYMBOL = re.compile(
    r"^\s*(?:async\s+def|def|class|function|const|let|var)\s+([A-Za-z_][\w]*)", re.M)
_PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M)
_JS_IMPORT = re.compile(r"""(?:from\s+|require\(\s*)['"]([^'"]+)['"]""")
_WORD = re.compile(r"[A-Za-z_][\w]{2,}")


def _module_names(path: str) -> set[str]:
    """Importable names a file may be known by (path-derived, generic)."""
    p = path.replace("\\", "/")
    stem = p.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    dotted = p.rsplit(".", 1)[0].replace("/", ".")
    names = {stem, dotted}
    if stem == "__init__":
        names.add(p.rsplit("/", 2)[-2])
    return {n for n in names if n}


@dataclass
class CodebaseIndex:
    files: dict = field(default_factory=dict)      # path -> {group, symbols, imports, lines}
    symbols: dict = field(default_factory=dict)    # symbol -> [paths]
    imported_by: dict = field(default_factory=dict)  # path -> [paths importing it]
    tests_for: dict = field(default_factory=dict)  # path -> [test paths]
    truncated: bool = False
    total_chars: int = 0


def build_index(file_texts: dict[str, str]) -> CodebaseIndex:
    """Index supplied texts. Pure text analysis; nothing is executed."""
    idx = CodebaseIndex()
    items = list((file_texts or {}).items())
    if len(items) > MAX_INDEX_FILES:
        idx.truncated = True
        items = items[:MAX_INDEX_FILES]
    module_owner: dict[str, str] = {}
    for path, text in items:
        text = text or ""
        idx.total_chars += len(text)
        if idx.total_chars > MAX_INDEX_CHARS:
            idx.truncated = True
            break
        body = text[:MAX_FILE_CHARS]
        symbols = sorted(set(_SYMBOL.findall(body)))[:200]
        imports = sorted({a or b for a, b in _PY_IMPORT.findall(body)}
                         | set(_JS_IMPORT.findall(body)))[:100]
        idx.files[path] = {"group": group_of(path), "symbols": symbols,
                           "imports": imports, "lines": body.count("\n") + 1}
        for s in symbols:
            idx.symbols.setdefault(s, []).append(path)
        for name in _module_names(path):
            module_owner.setdefault(name, path)
    for path, meta in idx.files.items():
        for imp in meta["imports"]:
            owner = (module_owner.get(imp) or module_owner.get(imp.rsplit(".", 1)[-1])
                     or module_owner.get(imp.rsplit("/", 1)[-1].rsplit(".", 1)[0]))
            if owner and owner != path:
                idx.imported_by.setdefault(owner, []).append(path)
    for path in idx.files:
        if group_of(path) == "tests":
            stem = path.rsplit("/", 1)[-1].replace("test_", "").rsplit(".", 1)[0]
            for other in idx.files:
                if other != path and stem and stem == other.rsplit("/", 1)[-1].rsplit(".", 1)[0]:
                    idx.tests_for.setdefault(other, []).append(path)
    return idx


def impact(changed: list[str], idx: CodebaseIndex) -> dict:
    """Blast radius: direct dependents, transitive (2 hops), related tests."""
    direct, seen = set(), set(changed)
    frontier = list(changed)
    for _hop in range(2):
        nxt = []
        for path in frontier:
            for dep in idx.imported_by.get(path, []):
                if dep not in seen:
                    seen.add(dep); direct.add(dep); nxt.append(dep)
        frontier = nxt
    tests = sorted({t for c in changed for t in idx.tests_for.get(c, [])})
    sensitive = [c for c in changed if group_of(c) == "security"]
    return {
        "changed": list(changed),
        "dependents": sorted(direct),
        "related_tests": tests,
        "sensitive_areas": sensitive,
        "blast_radius": len(direct),
        "untested_changed": [c for c in changed
                             if group_of(c) in ("backend", "ui", "security")
                             and c not in idx.tests_for],
        "known_to_index": [c for c in changed if c in idx.files],
        "unknown_to_index": [c for c in changed if c not in idx.files],
    }


# --- change stack ------------------------------------------------------------
_LAYER_ORDER = ["packaging", "security", "backend", "ui", "tests", "docs", "other"]
_LAYER_WHY = {
    "packaging": "Build/deps first: everything else sits on it.",
    "security": "Trust boundaries before features that use them.",
    "backend": "Core logic before the screens that call it.",
    "ui": "Screens after the logic they display.",
    "tests": "Proof for the layers above.",
    "docs": "Words last, once behaviour is settled.",
    "other": "Leftovers, checked explicitly.",
}


def change_stack(files: list[dict], findings: list[dict]) -> list[dict]:
    """Ordered review layers for a big diff. Review top to bottom."""
    by_group: dict[str, list[dict]] = {}
    for f in files:
        by_group.setdefault(f["group"], []).append(f)
    sev_w = {"critical": 40, "high": 25, "medium": 10, "low": 3, "info": 0}
    stack, prev = [], None
    for group in _LAYER_ORDER:
        layer_files = by_group.get(group)
        if not layer_files:
            continue
        paths = {f["path"] for f in layer_files}
        layer_findings = [f for f in findings if f["file"] in paths
                          and f.get("source") == "deterministic"]
        stack.append({
            "layer": group,
            "why": _LAYER_WHY[group],
            "depends_on": prev,
            "files": sorted(paths),
            "lines": sum(f["added"] + f["removed"] for f in layer_files),
            "findings": len(layer_findings),
            "risk": min(100, sum(sev_w[f["severity"]] for f in layer_findings)),
            "review_first": group in ("packaging", "security"),
        })
        prev = group
    return stack


# --- triage queue ------------------------------------------------------------
def _fingerprint(report: dict) -> set[str]:
    keys = {f["path"] for f in report.get("files", [])}
    keys |= {f"{f['rule']}:{f['file']}" for f in report.get("findings", [])
              if f.get("source") == "deterministic"}
    return keys


def triage_queue(reports: list[dict]) -> list[dict]:
    """Rank reviews: risk first, duplicates flagged, lane per item."""
    fps = [_fingerprint(r) for r in reports]
    out = []
    for i, r in enumerate(reports):
        dup_of = None
        for j in range(i):
            union = fps[i] | fps[j]
            if union and len(fps[i] & fps[j]) / len(union) >= 0.6:
                dup_of = j
                break
        risk = r.get("triage", {}).get("risk_score", 0)
        out.append({
            "index": i,
            "title": r.get("title", f"review-{i}"),
            "verdict": r.get("verdict"),
            "risk_score": risk,
            "lane": "duplicate-check" if dup_of is not None else
                    ("urgent" if risk >= 50 else "normal" if risk >= 20 else "quick"),
            "duplicate_of": dup_of,
            "value": "high" if r.get("verdict") == "changes-requested" else "normal",
        })
    out.sort(key=lambda x: (x["duplicate_of"] is not None, -x["risk_score"]))
    return out


# --- sandbox proof -----------------------------------------------------------
_PROOF_PLANS = {
    "secret-in-code": "Scan the tree + history for the value; proof = found outside the diff.",
    "unsafe-eval": "Run the entry point in a disposable sandbox with a marker payload; proof = marker executes.",
    "shell-injection": "Disposable sandbox, metacharacter input; proof = marker file created.",
    "innerhtml-xss": "Headless render with a script payload; proof = payload runs, not shown as text.",
    "sql-string-build": "Disposable DB, injection payload; proof = rows returned that should not be.",
    "tls-verify-off": "Bad-certificate endpoint; proof = connection accepted.",
    "missing-tests": "Break the changed behaviour; proof = suite stays green (gap confirmed).",
    "test-removed": "Reintroduce the old bug; proof = suite stays green.",
    "guard-removed": "Hostile input against the route; proof = request allowed.",
}


def proof_plan(finding: dict) -> dict:
    return {
        "rule": finding["rule"], "file": finding["file"], "line": finding["line"],
        "plan": _PROOF_PLANS.get(finding["rule"],
                                 "Reproduce in a disposable sandbox; record marker evidence."),
        "status": "unproven",
        "retest": finding.get("retest", ""),
    }


def run_proof(plan: dict, runner, timeout_s: float = 30.0) -> dict:
    """runner(plan)->bool|dict, supplied by the app (disposable sandbox).

    Never executes anything itself. Timeout/error/no runner = unproven,
    never proven. Only an explicit True / {'proven': True} proves."""
    if runner is None:
        return {**plan, "status": "unproven", "reason": "no-sandbox-runner"}
    box: dict = {}

    def call():
        try:
            box["result"] = runner(plan)
        except Exception as exc:
            box["error"] = type(exc).__name__

    t = threading.Thread(target=call, daemon=True)
    started = time.monotonic()
    t.start(); t.join(timeout_s)
    if t.is_alive():
        return {**plan, "status": "unproven", "reason": "proof-timeout"}
    if "error" in box:
        return {**plan, "status": "unproven", "reason": f"proof-error:{box['error']}"}
    result = box.get("result")
    proven = result is True or (isinstance(result, dict) and result.get("proven") is True)
    refuted = result is False or (isinstance(result, dict) and result.get("proven") is False)
    return {**plan,
            "status": "proven" if proven else "refuted" if refuted else "unproven",
            "ms": int((time.monotonic() - started) * 1000),
            "evidence": (result.get("evidence", "")[:300]
                         if isinstance(result, dict) else "")}


# --- learning rules ----------------------------------------------------------
def learn(rules: dict | None, feedback: list[dict], *, snooze_after: int = 3) -> dict:
    """Apply accept/false-positive feedback. Auditable, never silent.

    A rule is snoozed (disabled) only after `snooze_after` false
    positives and zero accepts since; any accept re-enables it.
    Critical security rules can never be snoozed by feedback."""
    rules = dict(rules or {})
    stats = dict(rules.get("stats", {}))
    audit = list(rules.get("audit", []))
    never_snooze = {"secret-in-code", "tls-verify-off", "workflow-write-all"}
    for ev in feedback or []:
        rule, kind = ev.get("rule"), ev.get("kind")
        if not isinstance(rule, str) or kind not in ("accept", "false-positive"):
            continue
        s = stats.setdefault(rule, {"accept": 0, "false_positive": 0})
        s["accept" if kind == "accept" else "false_positive"] += 1
        audit.append({"rule": rule, "kind": kind, "at": ev.get("at", "")})
    disabled = set(rules.get("disabled", []))
    for rule, s in stats.items():
        if rule in never_snooze:
            disabled.discard(rule)
        elif s["false_positive"] >= snooze_after and s["accept"] == 0:
            disabled.add(rule)
        elif s["accept"] > 0:
            disabled.discard(rule)
    return {**rules, "disabled": sorted(disabled), "stats": stats,
            "audit": audit[-200:]}


# --- fix loop state machine --------------------------------------------------
class FixLoop:
    """fix -> retest -> re-review -> (owner) merge. Gates cannot skip."""

    STATES = ("open", "fixing", "retesting", "re-review", "ready", "merged", "closed")

    def __init__(self):
        self.state = "open"
        self.history: list[dict] = []

    def _go(self, to: str, evidence: str) -> dict:
        self.history.append({"from": self.state, "to": to, "evidence": evidence[:300]})
        self.state = to
        return {"state": self.state, "history": list(self.history)}

    def start_fix(self, *, approved: bool) -> dict:
        if self.state != "open" or not approved:
            return {"state": self.state, "refused": "needs open state + push approval"}
        return self._go("fixing", "fix approved")

    def submit_retest(self, *, tests_green: bool, evidence: str = "") -> dict:
        if self.state != "fixing":
            return {"state": self.state, "refused": "not fixing"}
        if not tests_green:
            return self._go("fixing", f"retest red: {evidence}")
        return self._go("re-review", evidence or "tests green")

    def submit_re_review(self, *, verdict: str) -> dict:
        if self.state != "re-review":
            return {"state": self.state, "refused": "not in re-review"}
        if verdict == "changes-requested":
            return self._go("fixing", "re-review still changes-requested")
        return self._go("ready", f"re-review verdict {verdict}")

    def merge(self, *, owner_approved: bool) -> dict:
        if self.state != "ready" or not owner_approved:
            return {"state": self.state,
                    "refused": "merge is owner-only and needs ready state"}
        return self._go("merged", "owner approved merge")


# --- full v3 review ----------------------------------------------------------
def review_v3(diff: str, *, codebase: dict[str, str] | None = None,
              adviser=None, rules: dict | None = None,
              proof_runner=None, adviser_timeout_s: float = 20.0) -> dict:
    """v2 verdict + v3 context/stack/proof. Model stays adviser-only."""
    report = _review_v2(diff, adviser=adviser, rules=rules,
                        adviser_timeout_s=adviser_timeout_s)
    changed = [f["path"] for f in report["files"]]
    idx = build_index(codebase or {})
    imp = impact(changed, idx) if codebase else {
        "changed": changed, "dependents": [], "related_tests": [],
        "sensitive_areas": [c for c in changed if group_of(c) == "security"],
        "blast_radius": 0, "untested_changed": [],
        "known_to_index": [], "unknown_to_index": changed}
    det = [f for f in report["findings"] if f["source"] == "deterministic"]
    plans = [proof_plan(f) for f in det if f["severity"] in ("critical", "high")]
    proofs = [run_proof(p, proof_runner) for p in plans] if proof_runner else plans
    # Context can raise triage attention, never the verdict by itself:
    # untested changed code with dependents is named, verdict stays v2's.
    context_notes = []
    if imp["untested_changed"] and imp["dependents"]:
        context_notes.append(
            f"{len(imp['untested_changed'])} changed file(s) have dependents "
            f"but no mapped test: {imp['untested_changed'][:5]}")
    if imp["sensitive_areas"]:
        context_notes.append(f"sensitive area touched: {imp['sensitive_areas'][:5]}")
    digest = hashlib.sha256((diff or "").encode("utf-8", "replace")).hexdigest()[:16]
    return {
        **report,
        "contract": CONTRACT_VERSION,
        "diff_digest": digest,
        "context": {"indexed_files": len(idx.files), "symbols": len(idx.symbols),
                    "truncated": idx.truncated, "impact": imp,
                    "notes": context_notes},
        "change_stack": change_stack(report["files"], report["findings"]),
        "proofs": proofs,
        "proof_summary": {
            "planned": len(proofs),
            "proven": sum(1 for p in proofs if p["status"] == "proven"),
            "refuted": sum(1 for p in proofs if p["status"] == "refuted"),
            "unproven": sum(1 for p in proofs if p["status"] == "unproven")},
        "fix_loop": {"states": list(FixLoop.STATES),
                     "gates": report["fix_loop"]},
    }
