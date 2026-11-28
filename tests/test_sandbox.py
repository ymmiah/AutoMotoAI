"""Sandbox secret-file filter: backup copies of keys count as secrets too."""
from pathlib import Path

import pytest

from automoto import sandbox


@pytest.mark.parametrize("name", [
    "id_rsa", "id_rsa.bak", "id_rsa.old", "id_rsa.pub.bak", "id_ed25519.old",
    "credentials.json.bak", "credentials.yaml.orig", "mykey.pem.bak", "secret.key.bak",
    ".netrc.bak", ".env.bak", "service-account.json.tmp", "id_rsa~",
])
def test_backup_copies_of_secret_files_are_sensitive(name):
    assert sandbox.sensitive(Path(name)) is not None


@pytest.mark.parametrize("name", [
    "notes.txt", "notes.txt.bak", "report.pdf", "photo.png", "archive.zip.bak",
    "mykey.txt", "credentials.md", "id_rsa.txt",
])
def test_ordinary_files_are_not_sensitive(name):
    assert sandbox.sensitive(Path(name)) is None
