"""Agents: AutoMoto is the default and always on; specialists such as Mew can be added beside it.

An agent is a *persona over the same engine*: one loop, one tool registry, one safety model. A spec adds a
name, a role, a short system-prompt persona, its core skill(s), the tools it should be offered, and the
planner capabilities it specialises in.

* ``AutoMoto`` (``brand.AGENT_NAME``) is the default agent. It is always active and answers everything
  no active specialist owns.
* ``Mew`` (``brand.PIPELINE_AGENT_NAME``) is the GitHub and pipeline specialist: CI and red checks, pull
  requests, releases, deploys, security and claims audits on any project. Its core skill is the bundled
  ``mew-pipeline``. All further GitHub / pipeline work belongs to Mew.

Several agents can be active at once (``active``; remembered per project / workspace with
:func:`save_selection`). Each request is routed by :func:`route`:

1. ``@Mew`` / ``@AutoMoto`` in the message forces that agent for this request (an explicit choice).
2. Otherwise the planner's capabilities pick the best *active* agent: a specialist that owns one leads;
   other active agents whose capabilities are also needed join as helpers (their skills are included and
   the plan shows who does what). With nothing specialised, AutoMoto leads.
3. If a specialist would fit but isn't active, AutoMoto still answers and a suggestion is offered
   ("Mew specialises in this: Add Mew") - at most once per topic per session, dismissible, with a
   "don't suggest again" opt-out. An agent is never turned on without the user's consent.

Adding an agent later: ``register(AgentSpec(...))`` - no edit to the loop, planner or server. Specialists
never get extra permissions: every tool still goes through the normal approval gate, and review-only,
hosted and bounded-coding registries stay exactly as narrow as before.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Iterable

from mewlith import brand

DEFAULT_ID = "automoto"
_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,30}$")


@dataclass(frozen=True)
class AgentSpec:
    id: str  # stable, lower-case: used in APIs, settings and @mentions
    name: str  # display name (also accepted as an @mention)
    role: str  # one line shown in pickers and suggestions
    persona: str = ""  # added to the system prompt when this agent leads (empty = the default prompt)
    core_skills: tuple[str, ...] = ()  # always injected when this agent leads or helps
    tools: tuple[str, ...] = ()  # offered when this agent leads (only if the registry already has them)
    capabilities: tuple[str, ...] = ()  # planner capability ids this agent specialises in
    studios: tuple[str, ...] = ()  # where pickers list it ("chat" = the main chat)
    default: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "role": self.role, "default": self.default,
                "core_skills": list(self.core_skills), "capabilities": list(self.capabilities),
                "studios": list(self.studios)}


def _builtin() -> list[AgentSpec]:
    mew = brand.PIPELINE_AGENT_NAME
    return [
        AgentSpec(DEFAULT_ID, brand.agent(), "The default agent. Always on.", default=True,
                  studios=("chat", "documents", "research", "spreadsheets", "visual", "developer")),
        AgentSpec(
            "mew", mew, "GitHub and pipeline specialist: CI, pull requests, releases, deploys and security.",
            persona=(f"You are {mew}, the GitHub and pipeline specialist in {brand.name()}, working beside the default "
                     f"agent {brand.AGENT_NAME}. Follow the {brand.PIPELINE_SKILL} skill: detect the project's CI and "
                     "stack from its files first, read the real logs, fix on a branch with a regression test, and "
                     "verify before you say green. Never merge, force-push, tag, publish, submit to a store, deploy, "
                     "or change secrets or repository settings without the user's clear yes."),
            core_skills=(brand.PIPELINE_SKILL,),
            tools=("project_inspect", "run_shell", "service_api", "list_apps", "run_app"),
            capabilities=("pipeline",),
            studios=("developer", "chat"),
        ),
    ]


_REGISTRY: dict[str, AgentSpec] = {}
_LOCK = threading.Lock()


def _ensure() -> None:
    if not _REGISTRY:
        for spec in _builtin():
            _REGISTRY[spec.id] = spec


def register(spec: AgentSpec) -> None:
    """Add or replace an agent. The built-in AutoMoto stays the only default."""
    _ensure()
    if not _ID_RE.match(spec.id or ""):
        raise ValueError("agent id must be lower-case letters, digits and '-' (2-31 chars)")
    if spec.default and spec.id != DEFAULT_ID:
        raise ValueError(f"{DEFAULT_ID} is the default agent")
    _REGISTRY[spec.id] = spec


def unregister(agent_id: str) -> None:
    if agent_id != DEFAULT_ID:
        _REGISTRY.pop(agent_id, None)


def all_agents() -> list[AgentSpec]:
    _ensure()
    return list(_REGISTRY.values())


def default() -> AgentSpec:
    _ensure()
    return _REGISTRY[DEFAULT_ID]


def get(agent_id: str | None) -> AgentSpec | None:
    """The agent with this id or display name (case-insensitive); ``None``/"" means the default."""
    _ensure()
    if not agent_id:
        return default()
    key = str(agent_id).strip().lstrip("@").lower()
    return _REGISTRY.get(key) or next((a for a in _REGISTRY.values() if a.name.lower() == key), None)


def for_studio(studio: str) -> list[AgentSpec]:
    return [a for a in all_agents() if studio in a.studios]


def normalise(ids: Iterable[str] | None) -> list[str]:
    """Known agent ids, de-duplicated, with AutoMoto always first (it can't be turned off)."""
    out = [DEFAULT_ID]
    for x in ids or ():
        spec = get(x)
        if spec is not None and spec.id not in out:
            out.append(spec.id)
    return out


# -- @mentions ----------------------------------------------------------------------
_MENTION = re.compile(r"(?<![\w@])@([A-Za-z][\w-]{1,30})\b")


def mentioned(text: str) -> AgentSpec | None:
    """The first @agent in the text (by id or name), e.g. ``@Mew why is CI red``."""
    for m in _MENTION.finditer(text or ""):
        spec = get(m.group(1))
        if spec is not None:
            return spec
    return None


# -- routing --------------------------------------------------------------------------
@dataclass
class Route:
    lead: AgentSpec
    helpers: list[AgentSpec] = field(default_factory=list)
    suggest: AgentSpec | None = None  # a fitting specialist that isn't active
    topic: str = ""  # the capability that made the suggestion
    forced: bool = False  # @mention or an explicit single pick

    def team(self) -> list[dict[str, Any]]:
        return ([{"id": self.lead.id, "name": self.lead.name, "role": "lead"}] +
                [{"id": h.id, "name": h.name, "role": "helper"} for h in self.helpers])


def route(capabilities: Iterable[str], *, active: Iterable[str] | None = None, text: str = "",
          chosen: str | None = None) -> Route:
    caps = list(capabilities)
    act = normalise(active)
    forced = mentioned(text) or (get(chosen) if chosen else None)
    if forced is not None:
        return Route(forced, forced=True)
    lead: AgentSpec | None = None
    suggest: AgentSpec | None = None
    topic = ""
    for cid in caps:  # strongest capability first
        for a in all_agents():
            if a.default or cid not in a.capabilities:
                continue
            if a.id in act:
                lead = lead or a
            elif suggest is None and lead is None:
                suggest, topic = a, cid
    if lead is None:
        lead = default()
    else:
        suggest, topic = None, ""
    helpers: list[AgentSpec] = []
    for aid in act:
        a = get(aid)
        if a is None or a.id == lead.id:
            continue
        # the default agent helps when part of the request isn't the lead's speciality
        if a.default and any(c not in lead.capabilities for c in caps):
            helpers.append(a)
        elif not a.default and any(c in a.capabilities for c in caps):
            helpers.append(a)
    return Route(lead, helpers, suggest, topic)


# -- remembered selection and suggestion opt-outs (per user data folder) -------------
def _state_file():
    from mewlith import home

    return home.home() / "agents.json"


def _load() -> dict[str, Any]:
    try:
        data = json.loads(_state_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict[str, Any]) -> None:
    f = _state_file()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(f)


def project_key(workspace: str | None) -> str:
    """A stable key for a project folder ("default" when there isn't one)."""
    if not workspace:
        return "default"
    from pathlib import Path

    try:
        return str(Path(workspace).expanduser().resolve())[:1024]
    except OSError:
        return str(workspace)[:1024]


def selection(workspace: str | None = None) -> list[str]:
    """The active agents remembered for this project (falls back to the default selection)."""
    projects = _load().get("projects") or {}
    saved = projects.get(project_key(workspace)) or projects.get("default")
    return normalise(saved if isinstance(saved, list) else None)


def save_selection(workspace: str | None, ids: Iterable[str]) -> list[str]:
    ids = normalise(ids)
    with _LOCK:
        data = _load()
        data.setdefault("projects", {})[project_key(workspace)] = ids
        _save(data)
    return ids


def suggestions_off() -> set[str]:
    return {str(x) for x in (_load().get("no_suggest") or [])}


def set_suggestions(agent_id: str, enabled: bool) -> None:
    spec = get(agent_id)
    if spec is None or spec.default:
        raise ValueError("unknown agent")
    with _LOCK:
        data = _load()
        off = set(data.get("no_suggest") or [])
        (off.discard if enabled else off.add)(spec.id)
        data["no_suggest"] = sorted(off)
        _save(data)


# Suggestions already shown or dismissed in this session (in memory: a new session may suggest again).
_SEEN: dict[str, set[tuple[str, str]]] = {}


def should_suggest(spec: AgentSpec, topic: str, session: str | None) -> bool:
    """At most once per topic per session, never after "don't suggest again"."""
    if spec.default or spec.id in suggestions_off():
        return False
    key = (spec.id, topic)
    with _LOCK:
        seen = _SEEN.setdefault(session or "", set())
        if session and key in seen:
            return False
        if session:
            seen.add(key)
    return True


def dismiss(spec_id: str, topic: str, session: str | None) -> None:
    with _LOCK:
        _SEEN.setdefault(session or "", set()).add((spec_id, topic))


def suggestion(spec: AgentSpec, topic: str) -> dict[str, Any]:
    return {"type": "agent_suggestion", "id": spec.id, "name": spec.name, "role": spec.role, "topic": topic,
            "text": f"{spec.name} specialises in this.",
            "actions": [{"id": "add_once", "label": "Add " + spec.name + " for this request"},
                        {"id": "add_project", "label": "Keep " + spec.name + " on for this project"},
                        {"id": "dismiss", "label": "Not now"},
                        {"id": "never", "label": "Don't suggest " + spec.name + " again"}]}


def catalog(workspace: str | None = None) -> dict[str, Any]:
    return {"default": DEFAULT_ID, "agents": [a.as_dict() for a in all_agents()],
            "active": selection(workspace), "suggestions_off": sorted(suggestions_off())}
