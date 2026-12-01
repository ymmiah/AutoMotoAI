"""Save as skill: a finished task becomes a reviewable SKILL.md draft, then a reusable skill."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from automoto import help_guide, server, skills, task_skills
from automoto.tasks import Task

AUTH = {"X-AutoMoto-Token": server.SESSION_TOKEN}


def _events(*calls):
    out = []
    for i, (name, label, ok) in enumerate(calls):
        out.append({"type": "tool_call", "id": f"c{i}", "name": name, "label": label, "args": {}})
        out.append({"type": "tool_result", "id": f"c{i}", "name": name, "ok": ok})
    return out


def _task(status="done", title="Please write a short brief about solar panels", events=None):
    return Task(id="t1", title=title, source="web", status=status,
                events=events if events is not None else _events(
                    ("web_search", "Searching the web for solar panels", True),
                    ("fetch_page", "Reading a page", False),
                    ("write_file", "Writing brief.md", True),
                    ("load_skill", "Loading a skill", True)))


def test_draft_keeps_only_successful_useful_steps():
    d = task_skills.draft(_task(), taken=set())
    assert d["name"] == "write-short-brief-solar-panels"
    assert "1. Searching the web for solar panels (`web_search`)" in d["body"]
    assert "2. Writing brief.md (`write_file`)" in d["body"]
    assert "fetch_page" not in d["body"] and "load_skill" not in d["body"]
    assert "tools: web_search, write_file" in d["body"]
    assert "status: untested" in d["body"]
    assert skills.NAME_RE.match(d["name"])


def test_draft_refuses_unfinished_or_toolless_tasks():
    with pytest.raises(task_skills.DraftError):
        task_skills.draft(_task(status="error"), taken=set())
    with pytest.raises(task_skills.DraftError):
        task_skills.draft(_task(events=[]), taken=set())


def test_secrets_never_reach_the_draft():
    events = _events(("run_shell", "Running export TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789", True),
                     ("write_file", "Writing notes.md", True),
                     ("send_email", "Emailing someone@example.com", True))
    d = task_skills.draft(_task(title="my password is hunter2, write notes", events=events), taken=set())
    assert "ghp_abcdefghijklmnop" not in d["body"]
    assert "someone@example.com" not in d["body"]
    assert "hunter2" not in d["body"] and "hunter2" not in d["name"]
    assert "Writing notes.md" in d["body"]


def test_name_avoids_existing_skills():
    assert task_skills.slug("Write a brief", {"write-brief"}) == "write-brief-2"
    assert task_skills.slug("!!!", set()) == "my-task"


def test_saved_draft_is_a_user_skill_the_agent_can_see_and_delete():
    d = task_skills.draft(_task(), taken=set())
    saved = skills.save("solar-brief", d["body"], d["description"])  # renamed in the editor
    assert saved.name == "solar-brief" and saved.meta.get("status") == "untested"
    assert "solar-brief" in skills.discover()
    assert "solar-brief" in skills.prompt_block()
    assert skills.delete("solar-brief") and "solar-brief" not in skills.discover()


def test_route_returns_draft_without_saving(monkeypatch):
    task = _task()
    monkeypatch.setitem(server.TASKS.tasks, task.id, task)
    with TestClient(server.app) as c:
        r = c.get(f"/api/tasks/{task.id}/skill-draft", headers=AUTH)
        assert r.status_code == 200, r.text
        assert r.json()["body"].startswith("---\nname: ")
        assert c.get("/api/tasks/nope/skill-draft", headers=AUTH).status_code == 404
    assert not [s for s in skills.discover().values() if not s.bundled]


def test_route_explains_why_a_task_cannot_become_a_skill(monkeypatch):
    task = _task(status="error")
    monkeypatch.setitem(server.TASKS.tasks, task.id, task)
    with TestClient(server.app) as c:
        r = c.get(f"/api/tasks/{task.id}/skill-draft", headers=AUTH)
    assert r.status_code == 409 and "finished" in r.json()["detail"]


def test_help_explains_save_as_skill():
    tasks = next(p for p in help_guide.PAGES if p["id"] == "tasks")
    assert "Save as skill" in tasks["text"]
