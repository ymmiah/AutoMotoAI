"""CLI regression tests: missing files and corrupt state report a clean error, never a traceback."""
from __future__ import annotations

import json

from mewlith import cli


def test_ask_missing_image_reports_clean_error(capsys):
    assert cli.main(["ask", "hi", "--image", "/tmp/does-not-exist-xyz.png"]) == 2
    assert "No such file" in capsys.readouterr().out


def test_do_missing_image_reports_clean_error(capsys):
    assert cli.main(["do", "do the thing", "--image", "/tmp/does-not-exist-xyz.png"]) == 2
    assert "No such file" in capsys.readouterr().out


def test_memory_forget_non_numeric_id_reports_clean_error(capsys):
    assert cli.main(["memory", "forget", "abc"]) == 1
    assert "must be a number" in capsys.readouterr().out


def test_open_session_file_missing_keys_reports_clean_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MEWLITH_DATA_DIR", str(tmp_path))
    (tmp_path / "session.json").write_text(json.dumps({"url": "http://127.0.0.1:9"}))
    assert cli.main(["open", "--print"]) == 1
    assert "No running Mewlith server" in capsys.readouterr().out


def test_status_without_keys_or_public_consent_is_not_a_crash(monkeypatch, capsys):
    from mewlith import settings, keyless
    from mewlith.providers import REGISTRY
    from rich.console import Console

    for spec in REGISTRY.values():
        for name in spec.env_keys:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MEWLITH_OLLAMA", "0")
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.setattr(cli, "_console", lambda: Console(width=220, color_system=None))
    monkeypatch.setattr(keyless, "_refresh_async", lambda _pid: None)
    for choice in (None, False):
        settings.update({"offline": False, "free_public_ai": choice})
        assert cli.cmd_status(None) == 1
        output = capsys.readouterr().out
        assert "consent required" in output or ("consent" in output and "required" in output)
        assert "Settings read from:" in output
        assert "No keys yet" in output
    settings.update({"offline": False, "free_public_ai": True})
    assert cli.cmd_status(None) == 0
    assert "Settings read from:" in capsys.readouterr().out
