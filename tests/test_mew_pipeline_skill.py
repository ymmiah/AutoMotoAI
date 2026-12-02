"""Mew, the pipeline agent: the universal ``mew-pipeline`` skill in Developer Studio.

It must ship in the wheel, load (index + sections), be picked by the planner for CI / release / deploy /
security / claims requests on ANY project (not only Mewlith), stay out of unrelated chats, and be offered
in Developer Studio's agent panel under the single ``brand.PIPELINE_AGENT_NAME`` constant.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mewlith import brand, planner, server, skills as skills_mod, studio_agent_bridge as bridge, tools as tools_mod
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.providers import REGISTRY

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "mewlith" / "skills_bundled" / brand.PIPELINE_SKILL
TOOLS = tools_mod.build()
H = {"X-Mewlith-Token": server.SESSION_TOKEN}
BRIDGE = "/api/agent/studios"


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AI_PROVIDER", "auto")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-n")


def _skill() -> skills_mod.Skill:
    return skills_mod.discover()[brand.PIPELINE_SKILL]


# -- naming -------------------------------------------------------------------------
def test_mew_is_one_constant_and_the_main_agent_stays_automoto():
    assert brand.PIPELINE_AGENT_NAME == "Mew"
    assert brand.PIPELINE_SKILL == "mew-pipeline"
    assert brand.AGENT_NAME == "AutoMoto"
    s = _skill()
    assert s.bundled and s.description.startswith(brand.PIPELINE_AGENT_NAME + ", the pipeline agent")
    assert f"# {brand.PIPELINE_AGENT_NAME}, the pipeline agent" in s.body()
    from mewlith import agents

    mew = agents.get("mew")
    assert mew.name == brand.PIPELINE_AGENT_NAME and mew.core_skills == (brand.PIPELINE_SKILL,)
    assert agents.default().name == brand.AGENT_NAME


# -- packaging ----------------------------------------------------------------------
def test_skill_and_every_section_are_in_package_data():
    from tests.test_package_contents import _covered, _patterns

    pats = _patterns()
    files = [p.relative_to(ROOT / "mewlith").as_posix() for p in SKILL_DIR.rglob("*.md")]
    assert "skills_bundled/mew-pipeline/SKILL.md" in files
    assert len([f for f in files if "/sections/" in f]) >= 9
    assert all(_covered(f, pats) for f in files), [f for f in files if not _covered(f, pats)]


# -- content --------------------------------------------------------------------------
def test_index_lists_exactly_the_section_files_and_fits_the_planner_budget():
    s = _skill()
    listed = set(re.findall(r"^- `([a-z0-9-]+)` - ", s.body(), re.M))
    assert listed == set(s.sections())
    assert {"working-method", "detect-project", "red-to-green", "security", "false-claims",
            "release-and-deploy", "debugging", "setup-and-testing", "compliance"} <= listed
    # planner.prompt_block injects up to 3500 chars: the whole index must fit, so no rule is cut off
    assert len(s.body()) < 3200


def test_skill_is_project_agnostic_and_keeps_the_safety_defaults():
    s = _skill()
    index = s.body()
    assert "Mewlith" not in index and "AutoMotoAI" not in index  # the index assumes no project
    everything = index + "\n".join(s.section(x) for x in s.sections())
    assert "Chat" "GPT" not in everything  # (split so the banned word never appears in the repo)
    for must in ("Merge", "force-push", "tag", "Submit", "git config", ".patch", "403"):
        assert must in index, must
    detect = s.section("detect-project")
    for ci in (".github/workflows", ".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml", ".circleci"):
        assert ci in detect, ci
    for eco in ("Cargo.toml", "go.mod", "package.json", "pyproject.toml", "pom.xml", "pubspec.yaml", "Dockerfile"):
        assert eco in detect, eco
    red = s.section("red-to-green")
    assert "Flake or real" in red and "Worked examples" in red
    method = s.section("working-method")
    assert "```bash" in method and "git am" in method  # copyable patch fallback
    assert "| PR | What failed | Root cause | Fix |" in method


# -- load_skill ---------------------------------------------------------------------
def test_load_skill_returns_index_then_one_section():
    ctx = tools_mod.ToolContext(skills=skills_mod.discover())
    ok, out = tools_mod.call(TOOLS["load_skill"], ctx, {"name": "mew-pipeline"})
    assert ok and "Mew, the pipeline agent" in out and "Sections (load_skill" in out and "red-to-green" in out
    ok, out = tools_mod.call(TOOLS["load_skill"], ctx, {"name": "mew-pipeline", "section": "red-to-green"})
    assert ok and "Flake or real" in out
    ok, out = tools_mod.call(TOOLS["load_skill"], ctx, {"name": "mew-pipeline", "section": "nope"})
    assert not ok and "Sections:" in out
    for bad in ("../SKILL", "../../brand", "/etc/passwd", "sections/security"):
        ok, out = tools_mod.call(TOOLS["load_skill"], ctx, {"name": "mew-pipeline", "section": bad})
        assert not ok, bad


def test_user_override_keeps_bundled_sections(tmp_path):
    skills_mod.save("mew-pipeline", "---\ndescription: my own Mew\n---\nMy rules first.", user_dir=tmp_path)
    s = skills_mod.discover(tmp_path)["mew-pipeline"]
    assert not s.bundled and "My rules first." in s.body()
    assert "security" in s.sections() and "Secrets and keys" in s.section("security")


def test_skills_api_lists_mew_with_sections():
    c = TestClient(server.app)
    r = c.get("/api/skills", headers=H)
    assert r.status_code == 200
    assert any(x["name"] == "mew-pipeline" for x in r.json()["skills"])
    r = c.get("/api/skills/mew-pipeline", headers=H)
    assert r.status_code == 200 and "red-to-green" in r.json()["sections"]


# -- recall on a non-Mewlith project ------------------------------------------------
@pytest.fixture
def todo_app(tmp_path):
    """A small Node project that has nothing to do with Mewlith."""
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\non: [push, pull_request]\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n"
        "      - uses: actions/checkout@v4\n      - run: npm ci\n      - run: npm test\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"name": "todo-app", "version": "1.2.0", "scripts": {"test": "jest"}}',
                                           encoding="utf-8")
    return tmp_path


TRIGGERS = [
    "The GitHub Actions checks on my todo-app pull request are red, fix them",
    "CI fails on Windows after my last commit, can you get it green?",
    "Prepare a release v2.0.0 for todo-app with a changelog",
    "Deploy this app to Vercel",
    "npm audit shows vulnerabilities in the todo-app, do a security review",
    "Check the README for false claims before we publish",
    "Debug the build pipeline, the job keeps failing",
    "We have flaky tests in GitLab CI",
    "Set up branch protection and Dependabot for this repo",
    "Get the app ready for the Play Store and TestFlight",
]
UNRELATED = [
    "Write a press release for my bakery opening",
    "Summarise my sales pipeline notes",
    "Tell me a joke about cats",
    "Make slides about road safety at school",
    "remember that I like tea",
    "What's the weather like in London tomorrow?",
    "Make a Word report about healthy eating",
    "Translate this paragraph into French",
]


@pytest.mark.parametrize("goal", TRIGGERS)
def test_pipeline_requests_are_recognised_on_a_non_mewlith_project(goal, todo_app):
    p = planner.plan(goal, TOOLS, files=["package.json"], skills=skills_mod.discover())
    assert "pipeline" in p.capabilities, (goal, p.capabilities)


@pytest.mark.parametrize("goal", TRIGGERS)
def test_mew_brings_its_skill_for_pipeline_requests(goal, todo_app):
    seen = []

    def transport(spec, messages, model, key, *, tools, native, **_):
        seen.append(messages[0]["content"])
        return "ok", []

    res = Agent(memory=Memory(), transport=transport, active_agents=["mew"]).run(goal)
    assert res.text == "ok"
    assert "## Skill: mew-pipeline (follow it)" in seen[0] and "Detect first" in seen[0]
    assert "You are Mew, the AI agent" in seen[0]
    assert 'load_skill(name="mew-pipeline", section=' in seen[0]  # the whole index survives the budget


@pytest.mark.parametrize("goal", UNRELATED)
def test_unrelated_chats_are_not_pipeline_work(goal):
    p = planner.plan(goal, TOOLS, skills=skills_mod.discover())
    assert "pipeline" not in p.capabilities, (goal, p.capabilities)
    assert "mew-pipeline" not in p.skills


def test_mew_on_but_unrelated_chat_stays_with_automoto():
    seen = []

    def transport(spec, messages, model, key, *, tools, native, **_):
        seen.append(messages[0]["content"])
        return "ok", []

    Agent(memory=Memory(), transport=transport, active_agents=["mew"]).run("Tell me a joke about cats")
    assert "## Skill: mew-pipeline" not in seen[0] and "You are AutoMoto" in seen[0]
