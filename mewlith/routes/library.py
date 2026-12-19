"""Agents, skills, memory, routines and local library routes."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, HTTPException, Request
from mewlith import config, hosted, policy, sandbox, tenancy
from mewlith.routes import _common
from mewlith.routes._common import ExecuteIn, FactIn, RoutineIn, RoutinePatch, ScreenIn, SkillIn, _authorise, _local, _run_chat, execute
import base64
from pathlib import Path
from pydantic import BaseModel, Field
from typing import Literal
import time
from mewlith import mcp as mcp_mod
from mewlith import routines as routines_mod
from mewlith import skills as skills_mod
from mewlith import tools as tools_mod
from mewlith.memory import Memory

router = APIRouter()


@router.get("/api/help")
def help_guide(request: Request) -> dict[str, Any]:
    """Plain-language guide for settings, studios and tools. No secrets."""
    _authorise(request)
    from mewlith.help_guide import guide

    return guide()


class AgentSelectionIn(BaseModel):
    workspace: str | None = Field(None, max_length=1024)
    agents: list[str] = Field(default_factory=list, max_length=12)


class AgentSuggestionIn(BaseModel):
    agent: str = Field(..., max_length=40)
    topic: str = Field("", max_length=40)
    session: str | None = Field(None, max_length=120)
    action: Literal["add_once", "add_project", "dismiss", "never", "allow"]
    workspace: str | None = Field(None, max_length=1024)


@router.get("/api/agents")
def agents_list(request: Request, workspace: str | None = None) -> dict[str, Any]:
    """The agents users can pick (AutoMoto default and always on, plus specialists such as Mew) and the
    selection remembered for this project."""
    _authorise(request)
    from mewlith import agents as agents_mod

    return agents_mod.catalog((workspace or "")[:1024] or None)


class AgentSuggestIn(BaseModel):
    text: str = Field(..., max_length=4000)
    agents: list[str] | None = Field(None, max_length=12)
    session: str | None = Field(None, max_length=120)
    workspace: str | None = Field(None, max_length=1024)


@router.post("/api/agents/suggest")
def agents_suggest(body: AgentSuggestIn, request: Request) -> dict[str, Any]:
    """Would a specialist the user hasn't turned on fit this request? Returns the suggestion card or null.
    Counts as shown (once per topic per session); never turns anything on."""
    _authorise(request)
    from mewlith import agents as agents_mod, planner

    active = agents_mod.normalise(body.agents) if body.agents is not None else agents_mod.selection(body.workspace)
    r = agents_mod.route(planner.classify(body.text), active=active, text=body.text)
    card = None
    if r.suggest is not None and agents_mod.should_suggest(r.suggest, r.topic, body.session):
        card = agents_mod.suggestion(r.suggest, r.topic)
    return {"lead": r.lead.id, "team": r.team(), "suggestion": card}


@router.put("/api/agents/selection")
def agents_select(body: AgentSelectionIn, request: Request) -> dict[str, Any]:
    """Remember which agents are on for a project (AutoMoto always stays on)."""
    _authorise(request)
    from mewlith import agents as agents_mod

    bad = [a for a in body.agents if agents_mod.get(a) is None]
    if bad:
        raise HTTPException(422, f"no agent '{str(bad[0])[:40]}'")
    return {"active": agents_mod.save_selection(body.workspace, body.agents)}


@router.post("/api/agents/suggestion")
def agents_suggestion(body: AgentSuggestionIn, request: Request) -> dict[str, Any]:
    """The user's answer to "X specialises in this". Only an explicit add turns an agent on."""
    _authorise(request)
    from mewlith import agents as agents_mod

    spec = agents_mod.get(body.agent)
    if spec is None or spec.default:
        raise HTTPException(422, "no such specialist agent")
    active = agents_mod.selection(body.workspace)
    use = active
    if body.action in ("add_once", "dismiss"):
        agents_mod.dismiss(spec.id, body.topic, body.session)
        if body.action == "add_once":
            use = agents_mod.normalise([*active, spec.id])  # for this request only: nothing saved
    elif body.action == "add_project":
        agents_mod.dismiss(spec.id, body.topic, body.session)
        active = use = agents_mod.save_selection(body.workspace, [*active, spec.id])
    elif body.action == "never":
        agents_mod.dismiss(spec.id, body.topic, body.session)
        agents_mod.set_suggestions(spec.id, False)
    else:  # allow: turn suggestions for this agent back on
        agents_mod.set_suggestions(spec.id, True)
    return {"active": active, "use_agents": use, "suggestions_off": sorted(agents_mod.suggestions_off())}


@router.get("/api/skills")
def skills_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    names = set(hosted.hosted_tools() if tenancy.multiuser() else
                tools_mod.build(desktop=config.desktop_enabled(), extra=_common.MCP_TOOLS))
    return {"skills": [{"name": s.name, "description": s.description, "bundled": s.bundled,
                        **s.requirements(names)} for s in skills_mod.discover().values()]}


@router.get("/api/skills/{name}")
def skills_get(name: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    s = skills_mod.discover().get(name)
    if not s:
        raise HTTPException(404, "no such skill")
    return {"name": s.name, "description": s.description, "bundled": s.bundled, "body": s.body(),
            "sections": s.sections(), **s.requirements()}


@router.put("/api/skills/{name}")
def skills_put(name: str, body: SkillIn, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    try:
        s = skills_mod.save(name, body.body, body.description)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"name": s.name, "description": s.description, "bundled": False, "body": s.body()}


@router.delete("/api/skills/{name}")
def skills_delete(name: str, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    return {"ok": skills_mod.delete(name)}


@router.get("/api/memory")
def memory_get(request: Request) -> dict[str, Any]:
    _authorise(request)
    m = Memory()
    return {"facts": m.facts(), "journal": m.journal(30)}


@router.post("/api/memory")
def memory_add(body: FactIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    return Memory().remember(body.text, body.tags)


class FactEdit(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    tags: str | None = Field(None, max_length=200)


@router.put("/api/memory/{fact_id}")
def memory_edit(fact_id: int, body: FactEdit, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        ok = Memory().update(fact_id, body.text, body.tags)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not ok:
        raise HTTPException(404, "no such fact")
    return {"ok": True}


@router.delete("/api/memory/{fact_id}")
def memory_forget(fact_id: int, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": Memory().forget(fact_id)}


@router.get("/api/routines")
def routines_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"routines": [r.__dict__ for r in routines_mod.RoutineStore().load().values()],
            "scheduler": bool(_common.SCHEDULER and _common.SCHEDULER.thread and _common.SCHEDULER.thread.is_alive())}


@router.post("/api/routines")
def routines_add(body: RoutineIn, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return routines_mod.RoutineStore().add(body.name, body.schedule, body.prompt).__dict__
    except routines_mod.ScheduleError as exc:
        raise HTTPException(400, str(exc)) from None


@router.patch("/api/routines/{name}")
def routines_patch(name: str, body: RoutinePatch, request: Request) -> dict[str, Any]:
    _authorise(request)
    try:
        return routines_mod.RoutineStore().update(name, schedule=body.schedule, prompt=body.prompt,
                                                  enabled=body.enabled).__dict__
    except KeyError:
        raise HTTPException(404, "no such routine") from None
    except routines_mod.ScheduleError as exc:
        raise HTTPException(400, str(exc)) from None


@router.delete("/api/routines/{name}")
def routines_remove(name: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    return {"ok": routines_mod.RoutineStore().remove(name)}


@router.post("/api/routines/{name}/run")
def routines_run(name: str, request: Request) -> dict[str, Any]:
    _authorise(request)
    r = routines_mod.RoutineStore().load().get(name)
    if not r:
        raise HTTPException(404, "no such routine")
    started = time.time()

    def record(task) -> None:
        res = task.result or {}
        routines_mod.RoutineStore().record(name, task.status if task.status != "done" else (res.get("stopped") or "done"),
                                           res.get("text") or "", started)

    task = _common.TASKS.start([{"role": "user", "content": r.prompt}], title=f"routine: {name}", source="routine",
                       auto_deny=True, agent_kwargs={"desktop": False, "client": "routine"}, on_done=record)
    return {"task_id": task.id}


@router.get("/api/agent/info")
def agent_info(request: Request) -> dict[str, Any]:
    _authorise(request)
    desktop = config.desktop_enabled() and _local(request)
    hosted_mode = tenancy.multiuser()
    tl = hosted.hosted_tools() if hosted_mode else tools_mod.build(desktop=desktop, extra=_common.MCP_TOOLS,
                                                                  local_apps=_local(request))
    from mewlith import planner

    return {"tools": [{"name": t.name, "level": t.level, "group": t.group, "description": t.description,
                       "hidden": t.hidden} for t in tl.values()],
            "ideas": planner.default_ideas(),
            "skills": [{"name": s.name, "description": s.description, "bundled": s.bundled}
                       for s in skills_mod.discover().values()],
            "approval_mode": policy.mode(), "sandbox": "hosted (per-user)" if hosted_mode else sandbox.mode(),
            "workspace": "your private workspace" if hosted_mode else str(sandbox.root()),
            "mcp_errors": [] if hosted_mode else _common.MCP_ERRORS,
            "extra_roots": [] if hosted_mode else [str(p) for p in sandbox.extra_roots()]}


@router.post("/api/ideas")
def ideas(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Friendly next-step chips for the chat: defaults, or ones that fit the files the user just attached."""
    _authorise(request)
    from mewlith import planner

    files = [str(f)[:300] for f in (body.get("files") or [])[:20] if isinstance(f, str)]
    return {"ideas": planner.ideas_for(files) if files else planner.default_ideas()}


@router.get("/api/apps")
def apps_list(request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import apps as apps_mod

    return {"apps": apps_mod.listing()}


@router.get("/api/services")
def services_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    from mewlith import services as services_mod

    return {"services": services_mod.status_list()}  # token presence only, never values


@router.get("/api/connectors")
def connectors_list(request: Request) -> dict[str, Any]:
    _authorise(request)
    from mewlith import mcp_catalog

    return {"connectors": mcp_catalog.listing(), "connected_tools": len(_common.MCP_TOOLS), "errors": _common.MCP_ERRORS}


@router.post("/api/connectors/{cid}/{action}")
def connectors_toggle(cid: str, action: str, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    from mewlith import mcp_catalog

    if action == "enable":
        try:
            mcp_catalog.enable(cid)
        except KeyError:
            raise HTTPException(404, "no such connector") from None
    elif action == "disable":
        mcp_catalog.disable(cid)
    else:
        raise HTTPException(404, "unknown action")
    return {"ok": True, "connectors": mcp_catalog.listing(), "note": "reload connectors or restart to apply"}


@router.post("/api/connectors-reload")
def connectors_reload(request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    mcp_mod.close_all()
    tools, errors = mcp_mod.connect_all()
    _common.MCP_TOOLS[:] = tools
    _common.MCP_ERRORS[:] = errors
    return {"connected_tools": len(tools), "errors": errors}


@router.post("/api/actions/execute")
def actions_execute(body: ExecuteIn, request: Request) -> dict[str, Any]:
    _authorise(request, local_only=True)
    return execute(body.action, confirmed=body.confirmed)


@router.post("/api/screen/explain")
def screen_explain(body: ScreenIn, request: Request):
    _authorise(request, local_only=True)
    if not body.confirmed:
        raise HTTPException(400, "screen capture needs confirmed: true")
    res = execute({"tool": "screenshot", "args": {"path": "mewlith-screen.png"}}, confirmed=True)
    if not res.get("ok"):
        raise HTTPException(500, res.get("error", "screenshot failed"))
    data = base64.b64encode(Path(res["result"]).read_bytes()).decode()
    msgs = [{"role": "user", "content": [
        {"type": "text", "text": body.question},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}},
    ]}]
    return _run_chat(msgs, prefer=body.prefer, need_vision=True, keys=body.keys, client="desktop", desktop=True)
