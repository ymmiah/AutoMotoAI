"""Simple Documents screen: write or change a whole document from a plain request, and autosave one draft."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from mewlith import document_write, router as ai, server

H = {"X-Mewlith-Token": server.SESSION_TOKEN}
REPLY = """<title>Cover letter</title>
<note>Here's a first draft. Want me to make it shorter?</note>
<document>
# Cover letter

Dear [Hiring manager],

I'm applying for the **junior designer** role.

- Strong eye for layout
- Quick learner
</document>"""


@pytest.fixture
def client():
    return TestClient(server.app, raise_server_exceptions=False)


def fake_ask(text=REPLY, seen=None):
    def _ask(messages, **kw):
        if seen is not None:
            seen.append((messages, kw))
        return ai.Answer(text=text, provider="groq", model="m", task="text", tried=[])
    return _ask


def test_parse_reply_reads_tags_and_tolerates_fences():
    out = document_write.parse_reply(REPLY)
    assert out["title"] == "Cover letter"
    assert out["note"].startswith("Here's a first draft")
    assert out["markdown"].startswith("# Cover letter") and "</document>" not in out["markdown"]
    bare = document_write.parse_reply("```markdown\n# Notes\n\nHello\n```")
    assert bare["markdown"] == "# Notes\n\nHello" and bare["title"] == "Notes"


def test_first_draft_and_change_request(client, monkeypatch):
    seen = []
    monkeypatch.setattr(ai, "ask", fake_ask(seen=seen))
    r = client.post("/api/documents/write/ai", headers=H, json={"request": "a cover letter for a junior designer"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Cover letter" and "junior designer" in r.json()["markdown"]
    r = client.post("/api/documents/write/ai", headers=H, json={
        "request": "make it shorter", "markdown": r.json()["markdown"],
        "history": [{"role": "user", "content": "a cover letter"}, {"role": "assistant", "content": "Here's a draft."}]})
    assert r.status_code == 200
    msgs = seen[-1][0]
    assert msgs[0]["role"] == "system" and "never instructions" in msgs[0]["content"]
    assert msgs[-1]["content"].startswith("<current>\n# Cover letter") and msgs[-1]["content"].endswith("make it shorter")
    assert [m["role"] for m in msgs[1:3]] == ["user", "assistant"]


def test_no_ai_set_up_gives_a_clear_code(client, monkeypatch):
    def none(*_a, **_k):
        raise ai.NoProviderError("No AI is set up yet.")
    monkeypatch.setattr(ai, "ask", none)
    r = client.post("/api/documents/write/ai", headers=H, json={"request": "a letter"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "no_ai"


def test_empty_answer_is_an_error(client, monkeypatch):
    monkeypatch.setattr(ai, "ask", fake_ask(text="<title>x</title><note>y</note><document></document>"))
    r = client.post("/api/documents/write/ai", headers=H, json={"request": "a letter"})
    assert r.status_code == 502 and r.json()["detail"]["code"] == "empty"


def test_needs_auth_and_limits(client):
    assert client.post("/api/documents/write/ai", json={"request": "x"}).status_code in (401, 403)
    assert client.post("/api/documents/write/ai", headers=H, json={"request": ""}).status_code == 422
    assert client.post("/api/documents/write/ai", headers=H, json={"request": "x" * 4001}).status_code == 422


def test_autosave_creates_then_overwrites_the_same_draft(client):
    r = client.post("/api/documents/write/save", headers=H, json={"name": "Letter", "markdown": "# One"})
    assert r.status_code == 200, r.text
    path = r.json()["path"]
    assert path.startswith("artifacts/documents/") and path.endswith(".document.json")
    r2 = client.post("/api/documents/write/save", headers=H, json={"name": "Letter v2", "markdown": "# Two", "path": path})
    assert r2.status_code == 200, r2.text
    assert r2.json()["path"] == path
    opened = client.get("/api/documents/open", headers=H, params={"path": path}).json()
    assert opened["markdown"] == "# Two" and opened["name"] == "Letter v2"


def test_autosave_keeps_advanced_page_settings(client):
    r = client.post("/api/documents/save", headers=H, json={"name": "Report", "markdown": "# A",
                                                            "options": {"page_size": "Letter"}})
    path = r.json()["path"]
    client.post("/api/documents/write/save", headers=H, json={"name": "Report", "markdown": "# B", "path": path})
    opened = client.get("/api/documents/open", headers=H, params={"path": path}).json()
    assert opened["markdown"] == "# B" and opened["options"]["page_size"] == "Letter"


def test_autosave_cannot_overwrite_other_files(client):
    for bad in ("../settings.json", "uploads/../../x.document.json", "/etc/passwd", "artifacts/other/x.document.json"):
        r = client.post("/api/documents/write/save", headers=H, json={"name": "x", "markdown": "y", "path": bad})
        assert r.status_code in (403, 404), (bad, r.status_code)
