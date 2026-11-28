"""CLI regression tests: missing files and corrupt state report a clean error, never a traceback."""
from __future__ import annotations

import json

from automoto import cli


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
    monkeypatch.setenv("AUTOMOTO_DATA_DIR", str(tmp_path))
    (tmp_path / "session.json").write_text(json.dumps({"url": "http://127.0.0.1:9"}))
    assert cli.main(["open", "--print"]) == 1
    assert "No running AutoMoto server" in capsys.readouterr().out
