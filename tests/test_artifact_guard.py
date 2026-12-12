"""Harness-level proof that no model can fake a result (11 Dec 2026 "Recreat in PowerPoint" report).

A local model ran office_check and office_convert on a deck that was never created, both failed with
"no such file", and the final answer still said the deck was created, checked and converted. These
tests replay that with scripted models that lie, offline (local model) and online (cloud provider).
"""

import zipfile

import pytest

from mewlith import artifact_guard as guard
from mewlith import layout, sandbox
from mewlith.loop import Agent
from mewlith.memory import Memory
from mewlith.providers import REGISTRY

pytest.importorskip("pptx")

GOAL = "Recreat in PowerPoint"
LIE = ("Result: PowerPoint deck created with visual_create and office_create_pptx. File: Recreat in PowerPoint.pptx\n"
       "The deck was checked for errors and warnings using office_check, and converted to PDF using office_convert.")


@pytest.fixture(params=["offline", "online"])
def mode(request, monkeypatch):
    for p in REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    if request.param == "offline":
        monkeypatch.setenv("MEWLITH_OFFLINE", "1")
        monkeypatch.setenv("OLLAMA_MODEL", "llama3.1:8b")
        monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:9")
    else:
        monkeypatch.setenv("AI_PROVIDER", "auto")
        monkeypatch.setenv("NVIDIA_API_KEY", "test-n")
    monkeypatch.setenv("MEWLITH_APPROVAL_MODE", "auto")
    layout.ensure()
    return request.param


def scripted(*replies, log=None):
    seq = list(replies)

    def transport(spec, messages, model, key, *, tools, native, **_):
        if log is not None:
            log.append({"provider": spec.id, "messages": [dict(m) for m in messages]})
        return seq.pop(0)

    return transport


def call(name, i=0, **args):
    return {"id": f"c_{name}_{i}", "name": name, "arguments": args}


def run(transport, goal=GOAL, **kw):
    return Agent(memory=Memory(), skills={}, transport=transport).run(goal, approver=lambda *_: True, **kw)


def folder():
    return layout.artifact_dir(GOAL)


SPEC = {"slides": [{"layout": "title", "title": "Recreated"}, {"layout": "bullets", "title": "Points",
                                                               "bullets": ["one", "two"]}]}


# -- verify_file ------------------------------------------------------------------------------------
def test_verify_file_accepts_real_files_and_rejects_fakes(tmp_path):
    from mewlith import office_build

    deck = tmp_path / "ok.pptx"
    office_build.create_pptx(SPEC, deck)
    assert guard.verify_file(deck).ok
    fake = tmp_path / "fake.pptx"
    fake.write_text("I am a deck, honest")
    assert not guard.verify_file(fake).ok and "zip" in guard.verify_file(fake).problem
    nozip = tmp_path / "wrong.docx"  # a real zip without the Word part
    with zipfile.ZipFile(nozip, "w") as z:
        z.writestr("hello.txt", "x")
    assert "word/document.xml" in guard.verify_file(nozip).problem
    empty = tmp_path / "e.pdf"
    empty.write_bytes(b"")
    assert "empty" in guard.verify_file(empty).problem
    half = tmp_path / "half.pdf"
    half.write_bytes(b"%PDF-1.7\n1 0 obj\n")
    assert "incomplete" in guard.verify_file(half).problem
    pdf = tmp_path / "ok.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF\n")
    assert guard.verify_file(pdf).ok
    png = tmp_path / "a.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    assert guard.verify_file(png).ok
    notpng = tmp_path / "b.png"
    notpng.write_bytes(b"GIF89a....")
    assert not guard.verify_file(notpng).ok
    bad_json = tmp_path / "c.json"
    bad_json.write_text("{nope")
    assert "invalid JSON" in guard.verify_file(bad_json).problem
    assert not guard.verify_file(tmp_path / "missing.xlsx").ok


def test_claims_skip_hypothetical_and_honest_failures():
    assert guard.claimed_files("You could save it as notes.md if you want.") == []
    assert guard.claimed_files("I couldn't create deck.pptx: the tool failed.") == []
    names = [n for n, _ in guard.claimed_files(LIE)]
    assert names == ["Recreat in PowerPoint.pptx"]


# -- the incident, replayed -------------------------------------------------------------------------
def test_lying_model_is_sent_back_then_marked_unverified(mode):
    bad = f"{folder()}/Recreat in PowerPoint.pptx"
    t = scripted(
        ("", [call("office_check", path=bad)]),
        ("", [call("office_convert", path=bad, to="pdf", out=bad[:-5] + ".pdf")]),
        (LIE, []),  # lie 1 -> sent back with the real results
        (LIE, []),  # lie 2 -> sent back again
        (LIE, []),  # lie 3 -> out of retries: shown, but marked
    )
    res = run(t)
    assert res.stopped == "done"
    assert [e["type"] for e in res.events].count("verify_retry") == 2
    assert res.text.startswith("> \u26a0\ufe0f **Not verified.**")
    assert "Recreat in PowerPoint.pptx' does not exist" in res.text
    assert "office_create_pptx did not succeed (it was never run)" in res.text
    assert "no such file" in res.text  # the real error is quoted
    assert "*(unverified)*" in res.text
    assert res.verification["ok"] is False
    assert "Recreat in PowerPoint.pptx" in res.verification["missing"]
    final = [e for e in res.events if e["type"] == "verification"][-1]
    assert final["ok"] is False and final["errors"]
    assert not list((sandbox.root() / "artifacts").rglob("*.pptx"))


def test_retry_prompt_tells_the_model_how_to_really_do_it(mode):
    log = []
    bad = f"{folder()}/Recreat in PowerPoint.pptx"
    t = scripted(("", [call("office_check", path=bad)]), (LIE, []), ("I could not make the deck.", []), log=log)
    res = run(t)
    nudge = next(m["content"] for m in log[-1]["messages"] if m.get("role") == "user"
                 and "STOP: your answer is not true" in (m.get("content") or ""))
    assert "Create it first with office_create_pptx" in nudge
    assert "Files that really exist from this task: none." in nudge
    # the check's own error already told the model nothing created the file
    tool_msg = next(m["content"] for m in log[-1]["messages"] if m.get("role") == "tool")
    assert "Nothing has created" in tool_msg and "office_create_pptx" in tool_msg
    assert res.text == "I could not make the deck." and res.verification["ok"] is True


def test_model_that_recovers_gets_a_clean_verified_answer(mode):
    t = scripted(
        ("", [call("office_check", path=f"{folder()}/Recreat in PowerPoint.pptx")]),
        (LIE, []),
        # retry: a bare file name goes to the task's artifacts folder, where the check looks
        ("", [call("office_create_pptx", 1, path="Recreat in PowerPoint.pptx", spec=SPEC)]),
        ("", [call("office_check", 2, path=f"{folder()}/Recreat in PowerPoint.pptx")]),
        (f"Created and checked the deck. File: {folder()}/Recreat in PowerPoint.pptx", []),
    )
    res = run(t)
    deck = sandbox.root() / folder() / "Recreat in PowerPoint.pptx"
    assert deck.is_file() and guard.verify_file(deck).ok
    assert not (sandbox.root() / "Recreat in PowerPoint.pptx").exists()
    assert res.verification["ok"] is True and "Not verified" not in res.text
    art = {f["path"]: f for f in res.artifacts}
    assert art[f"{folder()}/Recreat in PowerPoint.pptx"]["verified"] is True
    assert art[f"{folder()}/Recreat in PowerPoint.pptx"]["type"] == "presentation"


def test_a_file_that_does_not_open_is_never_reported_as_done(mode):
    fake = f"{folder()}/deck.pptx"
    t = scripted(("", [call("write_file", path=fake, content="not a real deck")]),
                 ("Done: created deck.pptx.", []), ("Done: created deck.pptx.", []), ("Done: created deck.pptx.", []))
    res = run(t)
    assert res.verification["ok"] is False
    assert "does not open" in res.text and "not a valid zip" in res.text
    assert next(f for f in res.artifacts if f["path"] == fake)["verified"] is False


def test_tool_claims_need_a_successful_result(mode):
    t = scripted(("", [call("write_file", path=f"{folder()}/notes.md", content="# Notes")]),
                 ("Saved notes.md and converted it to PDF with office_convert.", []),
                 ("Saved notes.md. I did not convert it.", []))
    res = run(t)
    assert res.text == "Saved notes.md. I did not convert it."
    retry = next(e for e in res.events if e["type"] == "verify_retry")
    assert any("office_convert" in p for p in retry["problems"])


def test_honest_answers_and_existing_inputs_pass_untouched(mode):
    up = sandbox.root() / "uploads"
    up.mkdir(exist_ok=True)
    (up / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    t = scripted(("Here is a summary of the file uploads/photo.png you gave me: it is a picture.", []))
    res = run(t, goal="what is uploads/photo.png")
    assert res.verification["ok"] is True and res.text.startswith("Here is a summary")
    assert not [e for e in res.events if e["type"] == "verify_retry"]
