"""The website copy kit in docs/website stays complete and consistent with the app."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "docs" / "website"


def test_copy_kit_files_exist():
    for name in ("README.md", "COPY.md", "privacy.md", "terms.md", "licence-and-contact.md"):
        assert (WEB / name).is_file(), name


def test_config_snippet_has_real_links_and_checksum():
    text = (WEB / "COPY.md").read_text(encoding="utf-8")
    assert 'github: "https://github.com/ymmiah/AutoMotoAI"' in text
    assert 'releases: "https://github.com/ymmiah/AutoMotoAI/releases"' in text
    assert "https://apps.microsoft.com/detail/9N9J7FLSSFG8" in text
    assert re.search(r'sha256: "[0-9a-f]{64}"', text)


def test_replacement_copy_never_asks_for_ollama():
    text = (WEB / "COPY.md").read_text(encoding="utf-8")
    replacements = [b for b in text.split("**Replace") if b]
    assert all("Install Ollama first" not in b.split("\n\n", 2)[1] for b in replacements[1:])
    assert "You don't need Ollama" in text


def test_phone_copy_matches_grant_window():
    from mewlith import developer_phone

    text = (WEB / "COPY.md").read_text(encoding="utf-8")
    minutes = developer_phone.GRANT_SECONDS // 60
    assert f"access ends after {minutes} minutes" in text


def test_footer_names_the_real_copyright_holder():
    text = (WEB / "licence-and-contact.md").read_text(encoding="utf-8")
    assert "© 2025–2026 Yasin Mohammed Miah" in text
    assert "AGPL-3.0-only" in text


def test_app_privacy_policy_covers_offline_downloads_and_phone_control():
    text = (ROOT / "docs" / "PRIVACY.md").read_text(encoding="utf-8")
    assert "huggingface.co" in text and "ggml-org/llama.cpp" in text
    assert "phone-audit.jsonl" in text
    assert "website/privacy.md" in text


def test_readme_does_not_call_an_unreleased_version_the_current_release():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Current stable app, version **5.6.1**" not in readme

def test_readme_and_copy_point_at_the_current_stable_release():
    # After a stable tag, user-facing download links and website copy must follow the
    # published release, not the previous one or a "still in beta" line.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "5.6.2 is in beta" not in readme
    assert "releases/download/v5.6.2/Mewlith-Setup-5.6.2-Windows-x64.exe" in readme
    assert "releases/tag/v5.6.2" in readme
    assert "The latest GitHub release is **5.6.2**" in readme
    copy = (WEB / "COPY.md").read_text(encoding="utf-8")
    assert "releases/download/v5.6.2/Mewlith-Setup-5.6.2-Windows-x64.exe" in copy
    assert 'sha256: "3aadc6143bbc25f176b8e108c5adbc557ee066ea9a8be5ba9cb8468148f76254"' in copy
