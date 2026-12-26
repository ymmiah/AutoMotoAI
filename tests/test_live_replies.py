"""Assistant replies appear while they are written, plain questions go out without tools, and a slow model
that is still writing is never cut off or asked again."""

import dataclasses
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mewlith import planner, providers, router
from mewlith.loop import Agent, LiveText
from mewlith.tasks import Task

QUESTION = "Why is the sky blue?"
JOB = "Save a note about bees in bees.txt"


class FakeAI:
    """OpenAI-style and Ollama streaming. ``replies``: lists of text pieces / tool-call deltas, one per request."""

    def __init__(self, *replies, first=0.0, gap=0.0):
        self.replies, self.requests = list(replies), []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.endswith("/api/show"):
                    out = json.dumps({"capabilities": ["completion", "tools"], "model_info": {}}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
                    return
                fake.requests.append(body)
                pieces = fake.replies[min(len(fake.requests), len(fake.replies)) - 1]
                ollama = self.path.endswith("/api/chat")
                try:
                    time.sleep(first)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for p in pieces:
                        time.sleep(gap)
                        delta = {"content": p} if isinstance(p, str) else p
                        line = (json.dumps({"message": delta}) + "\n" if ollama else "data: " + json.dumps(
                            {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m",
                             "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}) + "\n\n")
                        self.wfile.write(line.encode())
                        self.wfile.flush()
                    if not ollama:
                        self.wfile.write(b"data: [DONE]\n\n")
                except OSError:
                    pass  # the client hung up

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"


@pytest.fixture
def ai(monkeypatch):
    for p in providers.REGISTRY.values():
        for k in p.env_keys:
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(LiveText, "EVERY_S", 0.0)
    fakes = []

    def make(*replies, **kw):
        fake = FakeAI(*replies, **kw)
        fakes.append(fake)
        monkeypatch.setitem(providers.REGISTRY, "groq",
                            dataclasses.replace(providers.REGISTRY["groq"], base_url=fake.url + "/v1"))
        providers.reset_http_pool()
        return fake

    yield make
    providers.reset_http_pool()
    for f in fakes:
        f.srv.shutdown()
        f.srv.server_close()


def run(goal, **kw):
    seen = []
    res = Agent(client="web").run(goal, on_event=seen.append, prefer="groq", **kw)
    return res, seen


def live(seen):
    out = ""
    for e in seen:
        if e["type"] == "delta":
            out = ("" if e.get("reset") else out) + e["text"]
    return out


# -- live text ---------------------------------------------------------------------------------
def test_reply_is_shown_while_it_is_written_and_not_kept_with_the_run(ai):
    ai(["Light ", "scatters ", "in air."])
    res, seen = run(QUESTION)
    kinds = [e["type"] for e in seen]
    assert res.text == "Light scatters in air." and live(seen) == res.text
    assert kinds.count("delta") == 3 and kinds.index("delta") < kinds.index("final")
    assert not any(e["type"] == "delta" for e in res.events)


def test_live_text_is_not_saved_in_the_conversation(monkeypatch):
    from mewlith.routes import _common

    saved = []
    monkeypatch.setattr(_common, "Conversations", lambda: type("C", (), {"add_message": lambda self, *a: saved.append(a)})())
    task = Task(id="t", title="t", source="web", events=[{"type": "delta", "text": "x"}, {"type": "final", "text": "x"}],
                result={"text": "x"})
    _common._saver("c")(task)
    assert [e["type"] for e in saved[0][3]["events"]] == ["final"]


@pytest.mark.parametrize("text, shown", [
    ("<think>secret plan", ""),
    ("<think>secret</think>Answer", "Answer"),
    ('Saving.\n```tool\n{"name": "write_file"', "Saving."),
    ('Saving.\n{"name": "write_file", "arg', "Saving."),
    ("Saving.\n<tool_call>{", "Saving."),
    ("Calling write_file(path=", "Calling"),
    ("NEED_", ""),
    ("NEED_TOOLS", ""),
    ("Use `len(x)` and\n```python\nprint(1)\n```\ndone", "Use `len(x)` and\n```python\nprint(1)\n```\ndone"),
])
def test_private_parts_of_a_reply_are_never_shown_live(text, shown):
    assert LiveText(lambda e: None, {"write_file"}).visible(text) == shown


def test_live_text_starts_over_when_another_model_takes_over():
    seen = []
    live_text = LiveText(seen.append, set())
    live_text.EVERY_S = 0.0
    live_text("First model")
    live_text("Second")
    assert seen[-1] == {"type": "delta", "text": "Second", "reset": True}


# -- streamed tool calls -------------------------------------------------------------------------
def test_streamed_tool_call_pieces_are_joined(ai):
    ai([{"tool_calls": [{"index": 0, "id": "a", "function": {"name": "write_file", "arguments": '{"path": "scratch/bees.txt",'}}]},
        {"tool_calls": [{"index": 0, "function": {"arguments": ' "content": "buzz"}'}}]}], ["Saved the note."])
    res, seen = run(JOB)
    call = next(e for e in seen if e["type"] == "tool_call")
    assert call["name"] == "write_file" and call["args"] == {"path": "scratch/bees.txt", "content": "buzz"}
    assert next(e for e in seen if e["type"] == "tool_result")["ok"]


def test_two_complete_calls_under_one_index_stay_separate(ai):
    """Gemini's OpenAI-compatible stream does this, and each call carries its own thought signature."""
    def call(cid, path):
        return {"tool_calls": [{"index": 0, "id": cid, "function": {"name": "read_file", "arguments": json.dumps({"path": path})},
                                "extra_content": {"google": {"thought_signature": cid}}}]}

    ai([call("a", "1.txt"), call("b", "2.txt")])
    _, calls = providers.complete_turn(providers.REGISTRY["groq"], [{"role": "user", "content": "x"}], "m", "k",
                                       tools=[], native=True, on_text=lambda t: None)
    assert [c["arguments"]["path"] for c in calls] == ["1.txt", "2.txt"]
    assert [c["extra"]["google"]["thought_signature"] for c in calls] == ["a", "b"]


def test_ollama_turn_streams_text_and_tool_calls(ai, monkeypatch):
    fake = ai(["Look", "ing. ", {"content": "", "tool_calls": [{"function": {"name": "list_dir", "arguments": {"path": "."}}}]}])
    monkeypatch.setenv("OLLAMA_HOST", fake.url)
    seen = []
    text, calls = providers.complete_turn(providers.REGISTRY["ollama"], [{"role": "user", "content": "x"}], "m", "",
                                          tools=[], native=True, on_text=seen.append)
    assert text == "Looking." and calls[0]["name"] == "list_dir" and seen[0] == "Look"
    assert fake.requests[0]["stream"] is True


# -- slow models -----------------------------------------------------------------------------------
def test_a_slow_reply_longer_than_the_timeout_is_finished_not_restarted(ai, monkeypatch):
    monkeypatch.setenv("AI_TIMEOUT", "1")
    fake = ai(["word "] * 8, gap=0.25)  # 2 s in total, never silent for 1 s
    res, _ = run(QUESTION)
    assert res.stopped == "done" and res.text.count("word") == 8
    assert len(fake.requests) == 1


def test_a_silent_model_is_not_asked_twice(monkeypatch):
    calls = []

    def silent(spec, messages, model, key, **kw):
        calls.append((spec.id, model))
        raise providers.ProviderError(spec.id, "APITimeoutError: Request timed out.", transient=True)

    monkeypatch.setenv("GROQ_API_KEY", "test")
    with pytest.raises(router.AllProvidersFailed):
        router.ask_turn([{"role": "user", "content": "x"}], [], known=set(), prefer="groq", transport=silent)
    assert len(calls) == len(set(calls))


def test_stop_ends_a_reply_that_is_still_being_written(ai):
    fake = ai(["word "] * 100, gap=0.05)
    cancel, seen = threading.Event(), []

    def on_event(ev):
        seen.append(ev)
        if ev["type"] == "delta":
            cancel.set()

    begun = time.monotonic()
    res = Agent(client="web").run(QUESTION, on_event=on_event, prefer="groq", cancel=cancel)
    assert res.stopped == "cancelled" and time.monotonic() - begun < 3
    assert len(fake.requests) == 1  # no other AI was asked


# -- plain questions ------------------------------------------------------------------------------
def test_a_plain_question_is_sent_without_tools(ai):
    fake = ai(["Scattering."])
    run(QUESTION)
    assert "tools" not in fake.requests[0]
    assert len(json.dumps(fake.requests[0]["messages"])) < 1500


def test_need_tools_brings_the_tools_back(ai):
    fake = ai(["NEED_", "TOOLS"], ["Here is the answer."])
    res, seen = run(QUESTION)
    assert res.text == "Here is the answer." and "NEED" not in live(seen)
    assert "tools" not in fake.requests[0] and len(fake.requests[1]["tools"]) >= 9
    assert "NEED_TOOLS" not in json.dumps(fake.requests[1]["messages"])


@pytest.mark.parametrize("goal", [
    QUESTION, "What is the capital of France?", "Explain how photosynthesis works", "How do bees make honey?",
    "Can you explain gravity?",
])
def test_general_questions_answer_directly(goal):
    tools = Agent(client="web").tools
    assert planner.answers_directly(planner.plan(goal, tools), goal)


@pytest.mark.parametrize("goal", [
    JOB, "What is in my notes?", "What does this say?", "What is the latest news?", "What is the weather in Leeds?",
    "Who is the prime minister?", "Is report.docx finished?", "What is on https://example.com?", "Make me a Word document",
    "How much is a new phone?", "What can you do?", "Where did you save it?", "Delete the old drafts", "Find a good recipe",
    "What do I prefer?", "What is the current base rate?", "Why does main.py crash?",
])
def test_anything_that_may_need_tools_keeps_them(goal):
    tools = Agent(client="web").tools
    assert not planner.answers_directly(planner.plan(goal, tools), goal)
