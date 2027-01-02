"""Exercise Windows handle identity instead of mixing path and descriptor stats."""
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mewlith.artifact_catalog import ArtifactCatalog
from mewlith.mewpilot_broker import _identity, _plain
from mewlith.native_handles import open_windows_regular

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows kernel handle contract")


def _simulate_cached_path_timestamp(monkeypatch, path):
    actual_lstat = Path.lstat
    def cached(self, *args, **kwargs):
        result = actual_lstat(self, *args, **kwargs)
        if self == path:
            fields = {key: getattr(result, key) for key in dir(result) if key.startswith("st_")}
            fields["st_ctime_ns"] += 100
            return SimpleNamespace(**fields)
        return result
    monkeypatch.setattr(Path, "lstat", cached)


def test_approval_and_read_use_consistent_native_identity(tmp_path, monkeypatch):
    path = tmp_path.resolve() / "approved.txt"
    path.write_bytes(b"unchanged")
    _simulate_cached_path_timestamp(monkeypatch, path)
    selected = _identity(_plain(path, directory=False))
    fd = open_windows_regular(path.parent, Path(path.name))
    try:
        assert selected == _identity(os.fstat(fd))
        assert os.read(fd, 32) == b"unchanged"
        with pytest.raises(OSError):
            path.write_bytes(b"changed")
        with pytest.raises(OSError):
            path.rename(path.with_name("replacement.txt"))
    finally:
        os.close(fd)
    assert path.read_bytes() == b"unchanged"


def test_retention_verifies_exact_bytes_despite_cached_path_timestamp(monkeypatch):
    catalog = ArtifactCatalog()
    raw = b"synthetic retention bytes"
    sha = hashlib.sha256(raw).hexdigest()
    path = catalog.blobs / sha
    path.write_bytes(raw)
    _simulate_cached_path_timestamp(monkeypatch, path)
    assert catalog._same_retention_bytes(path, sha, len(raw))
    path.write_bytes(b"x" * len(raw))
    assert not catalog._same_retention_bytes(path, sha, len(raw))
    assert path.exists()
