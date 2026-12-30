"""Turning on Offline only (or choosing a local model) must save and answer 200, not crash the pre-warm."""

from fastapi.testclient import TestClient

from mewlith import gguf_runtime, server


def test_prewarm_without_a_model_is_a_quiet_no_op():
    gguf_runtime.prewarm_background()  # used to raise NameError: name 'selected' is not defined


def test_offline_toggle_saves_and_returns_200():
    c = TestClient(server.app, raise_server_exceptions=False)
    h = {"X-Mewlith-Token": server.SESSION_TOKEN}
    r = c.put("/api/settings", json={"offline": True}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["offline"] is True
    assert c.put("/api/settings", json={"offline": False}, headers=h).status_code == 200
