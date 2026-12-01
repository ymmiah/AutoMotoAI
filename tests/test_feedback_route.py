"""Feedback has a clear route: issue templates on GitHub and a Help card in the app."""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"


def _load(name: str) -> dict:
    return yaml.safe_load((TEMPLATES / name).read_text(encoding="utf-8"))


def test_bug_and_idea_templates_are_valid_forms():
    for name in ("bug-report.yml", "idea.yml", "report-content.yml"):
        form = _load(name)
        assert form["name"] and form["description"] and form["body"], name
        ids = [item["id"] for item in form["body"] if "id" in item]
        assert len(ids) == len(set(ids)), name
        assert any(item.get("validations", {}).get("required") for item in form["body"]), name


def test_templates_warn_against_pasting_secrets():
    text = (TEMPLATES / "bug-report.yml").read_text(encoding="utf-8").lower()
    assert "don't paste passwords" in text


def test_chooser_routes_security_reports_privately():
    config = _load("config.yml")
    assert config["blank_issues_enabled"] is False
    urls = [link["url"] for link in config["contact_links"]]
    assert "https://github.com/ymmiah/AutoMotoAI/security/advisories/new" in urls


def test_help_page_has_a_feedback_card():
    from automoto import help_guide

    card = next(p for p in help_guide.PAGES if p["id"] == "feedback")
    assert help_guide.FEEDBACK_URL in card["text"]
    assert help_guide.FEEDBACK_URL.startswith("https://github.com/ymmiah/AutoMotoAI/issues/new")
