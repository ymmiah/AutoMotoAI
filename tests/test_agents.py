"""Multi-agent foundation: AutoMoto is the default and always on; Mew (and later agents) can be added.

Covers the registry, multi-select, routing with several agents active, @mention override, the remembered
selection per project, specialist suggestions (when they show, when they don't, dismissal, opt-out) and the
Developer Studio agent panel. Nothing here may turn an agent on without the user's consent.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import agents, brand, server, studio_agent_bridge as bridge
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.providers import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
H = {"X-Mewlith-Token": server.SESSION_TOKEN}
BRIDGE = "/api/agent/studios"
CI = "The GitHub Actions checks on my pull request are red, fix them"
JOKE = "Tell me a joke about cats"
MIXED = "Fix the failing CI and also write a Word report about the release for my manager"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_PROVIDER", "auto")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-n")
    agents._SEEN.clear()
    yield
    agents._SEEN.clear()
    agents.unregister("docs-helper")


def _run(text, **kw):
    events, prompts = [], []

    def transport(spec, messages, model, key, *, tools, native, **_):
        prompts.append(messages[0]["content"])
        return "ok", []

    res = Agent(memory=Memory(), transport=transport, **kw).run(text, on_event=events.append)
    assert res.text == "ok"
    return events, prompts[0]


def _ev(events, kind):
    return [e for e in events if e["type"] == kind]


# -- registry and default -------------------------------------------------------------
def test_automoto_is_the_default_and_always_on():
    assert agents.default().id == "automoto" and agents.default().name == brand.AGENT_NAME == "AutoMoto"
    assert agents.get(None) is agents.default() and agents.get("") is agents.default()
    assert agents.normalise([]) == ["automoto"]
    assert agents.normalise(["mew"]) == ["automoto", "mew"]
    assert agents.normalise(["Mew", "mew", "nobody"]) == ["automoto", "mew"]
    with pytest.raises(ValueError):
        agents.register(agents.AgentSpec("other", "Other", "x", default=True))
    agents.unregister("automoto")
    assert agents.get("automoto") is not None


def test_mew_is_a_second_agent_with_its_own_name_persona_tools_and_core_skill():
    mew = agents.get("mew")
    assert mew is agents.get("Mew") is agents.get("@mew")
    assert mew.name == brand.PIPELINE_AGENT_NAME == "Mew" and not mew.default
    assert "GitHub and pipeline specialist" in mew.persona and "Never merge" in mew.persona
    assert mew.core_skills == ("mew-pipeline",) and "pipeline" in mew.capabilities
    assert "developer" in mew.studios and "run_shell" in mew.tools


def test_more_agents_can_be_added_without_touching_the_loop():
    agents.register(agents.AgentSpec("docs-helper", "Docs", "Writes documents.", capabilities=("word",),
                                     studios=("developer",)))
    r = agents.route(["word"], active=["docs-helper"])
    assert r.lead.id == "docs-helper"
    with pytest.raises(ValueError):
        agents.register(agents.AgentSpec("Bad Id", "B", "x"))


def test_default_behaviour_is_unchanged_with_no_agents_picked():
    events, prompt = _run(CI)
    assert _ev(events, "agents")[0]["lead"] == "automoto"
    assert "You are AutoMoto" in prompt and "## Your role" not in prompt
    assert "## Skill: mew-pipeline" not in prompt  # Mew's skill is Mew's; AutoMoto gets the generic guide


# -- routing with several agents ------------------------------------------------------
def test_pipeline_requests_go_to_mew_when_mew_is_on():
    r = agents.route(["pipeline", "code"], active=["automoto", "mew"])
    assert r.lead.id == "mew" and r.suggest is None
    assert [h.id for h in r.helpers] == ["automoto"]  # "code" is not only Mew's: AutoMoto helps
    events, prompt = _run(CI, active_agents=["mew"])
    ev = _ev(events, "agents")[0]
    assert ev["lead"] == "mew" and ev["active"] == ["automoto", "mew"]
    plan = _ev(events, "plan")[0]
    assert plan["agent"]["name"] == "Mew" and plan["team"][0] == {"id": "mew", "name": "Mew", "role": "lead"}
    assert "You are Mew" in prompt and "## Your role" in prompt


def test_everything_else_stays_with_automoto_when_mew_is_on():
    r = agents.route(["word"], active=["automoto", "mew"])
    assert r.lead.id == "automoto" and r.helpers == [] and r.suggest is None
    events, _ = _run(JOKE, active_agents=["mew"])
    assert _ev(events, "agents")[0]["lead"] == "automoto"
    assert not _ev(events, "agent_suggestion")


def test_agents_work_together_and_the_plan_shows_who_does_what():
    events, _ = _run(MIXED, active_agents=["mew"])
    plan = _ev(events, "plan")[0]
    assert [(m["id"], m["role"]) for m in plan["team"]] == [("mew", "lead"), ("automoto", "helper")]


def test_each_step_is_labelled_with_the_agent_that_did_it():
    seq = [("", [{"id": "1", "name": "list_dir", "arguments": {"path": "."}}]), ("done", [])]
    events = []

    def transport(spec, messages, model, key, *, tools, native, **_):
        return seq.pop(0)

    Agent(memory=Memory(), transport=transport, active_agents=["mew"]).run(CI, on_event=events.append,
                                                                           approver=lambda *a, **k: True)
    calls = _ev(events, "tool_call")
    assert calls and all(c["agent"] == "mew" for c in calls)


# -- @mention override ------------------------------------------------------------------
def test_at_mention_forces_an_agent():
    assert agents.mentioned("@Mew why is CI red?").id == "mew"
    assert agents.mentioned("hey @automoto, write a poem").id == "automoto"
    assert agents.mentioned("mail me at bob@mew.com") is None  # an email address isn't a mention
    assert agents.mentioned("@nobody hi") is None
    r = agents.route(["pipeline"], active=["automoto", "mew"], text="@AutoMoto check the CI")
    assert r.lead.id == "automoto" and r.forced and r.suggest is None
    r = agents.route([], active=["automoto"], text="@Mew have a look at this repo")
    assert r.lead.id == "mew" and r.forced  # a mention is consent for this request only
    events, prompt = _run("@Mew tell me a joke")
    assert _ev(events, "agents")[0]["lead"] == "mew" and _ev(events, "agents")[0]["forced"] is True
    assert agents.selection() == ["automoto"]  # ... and nothing was saved


# -- remembered selection -----------------------------------------------------------------
def test_selection_is_remembered_per_project(tmp_path):
    a, b = tmp_path / "proj-a", tmp_path / "proj-b"
    a.mkdir(), b.mkdir()
    assert agents.selection(str(a)) == ["automoto"]
    assert agents.save_selection(str(a), ["mew"]) == ["automoto", "mew"]
    assert agents.selection(str(a)) == ["automoto", "mew"]
    assert agents.selection(str(b)) == ["automoto"]
    assert agents.selection(str(a) + "/") == ["automoto", "mew"]  # same folder, same key
    agents.save_selection(str(a), [])
    assert agents.selection(str(a)) == ["automoto"]  # AutoMoto can't be turned off


def test_agents_api_saves_and_lists_the_selection(tmp_path):
    c = TestClient(server.app)
    proj = str(tmp_path / "todo")
    r = c.put("/api/agents/selection", headers=H, json={"workspace": proj, "agents": ["mew"]})
    assert r.status_code == 200 and r.json()["active"] == ["automoto", "mew"]
    cat = c.get("/api/agents", headers=H, params={"workspace": proj}).json()
    assert cat["default"] == "automoto" and cat["active"] == ["automoto", "mew"]
    assert {a["id"] for a in cat["agents"]} >= {"automoto", "mew"}
    assert c.get("/api/agents", headers=H).json()["active"] == ["automoto"]
    assert c.put("/api/agents/selection", headers=H, json={"agents": ["nobody"]}).status_code == 422
    assert c.get("/api/agents").status_code in (401, 403)


def test_agent_run_uses_the_saved_selection(monkeypatch, tmp_path):
    starts = []

    class FakeTask:
        id, status = "t1", "queued"

    monkeypatch.setattr(server.TASKS, "start", lambda *a, **kw: starts.append(kw) or FakeTask())
    c = TestClient(server.app)
    agents.save_selection(None, ["mew"])
    r = c.post("/api/agent", headers=H, json={"messages": [{"role": "user", "content": CI}]})
    assert r.status_code == 200, r.text
    assert starts[-1]["agent_kwargs"]["active_agents"] == ["automoto", "mew"]
    c.post("/api/agent", headers=H, json={"messages": [{"role": "user", "content": CI}], "agents": []})
    assert starts[-1]["agent_kwargs"]["active_agents"] == ["automoto"]
    assert c.post("/api/agent", headers=H, json={"messages": [{"role": "user", "content": CI}],
                                                  "agents": ["ghost"]}).status_code == 422


# -- suggestions --------------------------------------------------------------------------
def test_suggestion_shows_when_a_specialist_fits_but_is_off():
    events, prompt = _run(CI, session="s1")
    assert _ev(events, "agents")[0]["lead"] == "automoto"  # AutoMoto still answers
    s = _ev(events, "agent_suggestion")
    assert len(s) == 1 and s[0]["id"] == "mew" and s[0]["topic"] == "pipeline"
    assert s[0]["text"] == "Mew specialises in this."
    assert [a["id"] for a in s[0]["actions"]] == ["add_once", "add_project", "dismiss", "never"]
    assert agents.selection() == ["automoto"]  # never auto-enabled


def test_suggestion_does_not_show_when_unrelated_mew_is_on_or_forced():
    assert not _ev(_run(JOKE, session="s2")[0], "agent_suggestion")
    assert not _ev(_run(CI, session="s3", active_agents=["mew"])[0], "agent_suggestion")
    assert not _ev(_run("@AutoMoto " + CI, session="s4")[0], "agent_suggestion")


def test_suggestion_shows_at_most_once_per_topic_per_session():
    assert len(_ev(_run(CI, session="s5")[0], "agent_suggestion")) == 1
    assert not _ev(_run("Prepare a release v2 with a changelog", session="s5")[0], "agent_suggestion")
    assert len(_ev(_run(CI, session="s6")[0], "agent_suggestion")) == 1  # a new session may suggest again


def test_dismiss_and_dont_suggest_again(tmp_path):
    c = TestClient(server.app)
    first = c.post("/api/agents/suggest", headers=H, json={"text": CI, "session": "p1"}).json()
    assert first["suggestion"]["id"] == "mew" and first["lead"] == "automoto"
    # dismissed in this session: no card again
    r = c.post("/api/agents/suggestion", headers=H, json={"agent": "mew", "topic": "pipeline", "session": "p2",
                                                          "action": "dismiss"})
    assert r.status_code == 200 and r.json()["active"] == ["automoto"]
    assert c.post("/api/agents/suggest", headers=H, json={"text": CI, "session": "p2"}).json()["suggestion"] is None
    # don't suggest again: no card in any session, until allowed again
    c.post("/api/agents/suggestion", headers=H, json={"agent": "mew", "topic": "pipeline", "session": "p3",
                                                      "action": "never"})
    assert "mew" in agents.suggestions_off()
    assert c.post("/api/agents/suggest", headers=H, json={"text": CI, "session": "p9"}).json()["suggestion"] is None
    assert not _ev(_run(CI, session="p10")[0], "agent_suggestion")
    c.post("/api/agents/suggestion", headers=H, json={"agent": "mew", "action": "allow"})
    assert c.post("/api/agents/suggest", headers=H, json={"text": CI, "session": "p11"}).json()["suggestion"]
    assert agents.selection() == ["automoto"]  # none of these turned Mew on


def test_add_for_this_request_or_keep_for_project(tmp_path):
    c = TestClient(server.app)
    proj = str(tmp_path / "app")
    r = c.post("/api/agents/suggestion", headers=H, json={"agent": "mew", "topic": "pipeline", "session": "q1",
                                                          "action": "add_once", "workspace": proj}).json()
    assert r["use_agents"] == ["automoto", "mew"] and r["active"] == ["automoto"]
    assert agents.selection(proj) == ["automoto"]  # this request only
    r = c.post("/api/agents/suggestion", headers=H, json={"agent": "mew", "topic": "pipeline", "session": "q1",
                                                          "action": "add_project", "workspace": proj}).json()
    assert r["active"] == ["automoto", "mew"] and agents.selection(proj) == ["automoto", "mew"]
    assert c.post("/api/agents/suggestion", headers=H, json={"agent": "automoto", "action": "dismiss"}).status_code == 422


# -- Developer Studio panel --------------------------------------------------------------
def test_developer_studio_lists_agents_and_hands_off_with_several_active(monkeypatch):
    c = TestClient(server.app)
    cat = c.get(BRIDGE + "/catalog", headers=H).json()
    assert cat["default_agent"] == "automoto"
    dev = [a["id"] for a in cat["agents"] if "developer" in a["studios"]]
    assert dev[:2] == ["automoto", "mew"]
    starts = []

    class FakeTask:
        id, status = "mew-task", "queued"

    monkeypatch.setattr(server.TASKS, "start", lambda *a, **kw: starts.append((a, kw)) or FakeTask())
    payload = {"studio": "developer", "action": "review", "request": "Why are the checks red on my PR?",
               "confirmed": True, "accept_agent_review_only": True, "agents": ["mew"], "session": "page-1"}
    r = c.post(BRIDGE + "/handoff", headers=H, json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["active_agents"] == ["automoto", "mew"] and r.json()["deployment_started"] is False
    args, kw = starts[0]
    assert "Active agents: AutoMoto, Mew" in args[0][0]["content"]
    assert kw["agent_kwargs"]["active_agents"] == ["automoto", "mew"] and kw["agent_kwargs"]["session"] == "page-1"
    assert kw["agent_kwargs"]["review_only"] is True and kw["auto_deny"] is True
    # Mew isn't offered in the Visual Studio panel
    assert c.post(BRIDGE + "/handoff", headers=H, json={**payload, "studio": "visual"}).status_code == 422
    assert c.post(BRIDGE + "/handoff", headers=H, json={**payload, "agents": ["ghost"]}).status_code == 422
    # a review-only hand-off can open skill sections, and still nothing that writes or runs
    assert "load_skill" in server.STUDIO_REVIEW_TOOLS
    assert not {"run_shell", "write_file", "edit_file", "run_app"} & server.STUDIO_REVIEW_TOOLS


def test_studio_panel_js_multi_select_and_suggestion():
    js = (ROOT / "mewlith" / "web" / "static" / "studio-agent-bridge.js").read_text(encoding="utf-8")
    assert 'id="studioAgentTeam"' in js and 'cb.type="checkbox"' in js and "cb.disabled=!!a.default" in js
    assert '"/api/agents/selection"' in js and '"/api/agents/suggest"' in js and '"/api/agents/suggestion"' in js
    assert "req.agents=chosenAgents()" in js
    assert '"Mew' not in js  # names come from the server (mewlith/agents.py)
    app_js = (ROOT / "mewlith" / "web" / "static" / "app.js").read_text(encoding="utf-8")
    assert "agent_suggestion" not in app_js  # the desktop chat home is untouched by this feature
