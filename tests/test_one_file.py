"""One file per artifact: updates reuse the same path, history is kept."""

import hashlib
import json

import pytest

from mewlith.one_file import KINDS, OneFileRegistry, create_or_update, slugify


def writer(data):
    def _write(path):
        path.write_bytes(data)

    return _write


def live_files(root):
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and ".versions" not in p.parts and p.name not in ("manifest.json", ".one-file.lock")
    )


def test_create_then_update_reuses_same_path(tmp_path):
    reg = OneFileRegistry(tmp_path, "conv-1")
    first = reg.create_or_update("document", "Q3 Report", writer(b"v1"))
    second = reg.create_or_update("document", "Q3 Report", writer(b"v2 longer"))
    third = reg.create_or_update("document", "q3 report!", writer(b"v3"))

    assert first.created and not first.updated and first.version == 1
    assert second.updated and second.version == 2
    assert third.version == 3
    assert first.path == second.path == third.path
    assert first.path.name == "q3-report.docx"
    assert first.path.read_bytes() == b"v3"
    # Exactly one live file, however many updates happened.
    assert live_files(tmp_path) == [first.path]


def test_version_chain_manifest_with_hashes_and_history(tmp_path):
    reg = OneFileRegistry(tmp_path, "conv-1")
    reg.create_or_update("spreadsheet", "Budget", writer(b"one"))
    latest = reg.create_or_update("spreadsheet", "Budget", writer(b"two"))

    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    (entry,) = manifest["artifacts"].values()
    assert entry["kind"] == "spreadsheet" and entry["current_version"] == 2
    assert [v["version"] for v in entry["versions"]] == [1, 2]
    for record, data in zip(entry["versions"], (b"one", b"two")):
        assert record["sha256"] == hashlib.sha256(data).hexdigest()
        assert record["size"] == len(data)
        snapshot = tmp_path / record["history_path"]
        assert ".versions" in snapshot.parts
        assert snapshot.read_bytes() == data
    assert latest.sha256 == hashlib.sha256(b"two").hexdigest()
    assert [v["version"] for v in reg.history("spreadsheet", "Budget")] == [1, 2]


def test_identical_update_is_noop(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    first = reg.create_or_update("pdf", "Notes", writer(b"same"))
    again = reg.create_or_update("pdf", "Notes", writer(b"same"))
    assert again.path == first.path
    assert again.version == 1 and not again.created and not again.updated
    assert len(reg.history("pdf", "Notes")) == 1


def test_failed_or_empty_writer_leaves_file_untouched(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    first = reg.create_or_update("slides", "Deck", writer(b"good"))

    def boom(path):
        path.write_bytes(b"partial")
        raise RuntimeError("nope")

    with pytest.raises(RuntimeError):
        reg.create_or_update("slides", "Deck", boom)
    with pytest.raises(ValueError):
        reg.create_or_update("slides", "Deck", writer(b""))

    assert first.path.read_bytes() == b"good"
    assert reg.get("slides", "Deck").version == 1
    assert live_files(tmp_path) == [first.path]
    assert not list(tmp_path.rglob("*.tmp-*"))  # no temp litter


def test_new_true_makes_second_file_then_updates_reuse_it(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    first = reg.create_or_update("document", "Report", writer(b"a"))
    second = reg.create_or_update("document", "Report", writer(b"b"), new=True)
    third = reg.create_or_update("document", "Report", writer(b"c"))

    assert second.created and second.version == 1
    assert second.path != first.path
    assert second.path.name == "report-2.docx"
    assert third.path == second.path and third.version == 2
    assert first.path.read_bytes() == b"a"  # the old file is left as it was
    assert second.path.read_bytes() == b"c"
    assert len(live_files(tmp_path)) == 2
    assert len(reg.list_artifacts()) == 2


def test_conversation_and_kind_separate_artifacts(tmp_path):
    reg = OneFileRegistry(tmp_path, "conv-a")
    a = reg.create_or_update("document", "Report", writer(b"a"))
    b = reg.create_or_update("document", "Report", writer(b"b"), conversation_id="conv-b")
    pdf = reg.create_or_update("pdf", "Report", writer(b"%PDF-a"))
    assert len({a.path, b.path, pdf.path}) == 3
    assert pdf.path.suffix == ".pdf"
    # Updating one does not touch the others.
    reg.create_or_update("document", "Report", writer(b"a2"))
    assert b.path.read_bytes() == b"b" and pdf.path.read_bytes() == b"%PDF-a"


def test_all_kinds_and_default_extensions(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    expected = {"document": ".docx", "spreadsheet": ".xlsx", "slides": ".pptx", "pdf": ".pdf"}
    assert set(KINDS) == set(expected)
    for kind, ext in expected.items():
        art = reg.create_or_update(kind, "Thing", writer(b"x"))
        assert art.path.suffix == ext


def test_invalid_kind_and_ext_change_rejected(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    with pytest.raises(ValueError):
        reg.create_or_update("image", "Pic", writer(b"x"))
    reg.create_or_update("document", "Notes", ext=".md", writer=writer(b"# hi"))
    with pytest.raises(ValueError):
        reg.create_or_update("document", "Notes", ext=".txt", writer=writer(b"hi"))
    # Same extension again is a normal in-place update.
    art = reg.create_or_update("document", "Notes", ext="md", writer=writer(b"# bye"))
    assert art.version == 2 and art.path.suffix == ".md"


def test_writer_forms(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    assert reg.create_or_update("document", "A", b"raw bytes").path.read_bytes() == b"raw bytes"
    assert reg.create_or_update("document", "B", "raw text").path.read_text() == "raw text"
    assert reg.create_or_update("document", "C", lambda: b"returned").path.read_bytes() == b"returned"
    assert reg.create_or_update("document", "D", lambda p: "returned text").path.read_text() == "returned text"


def test_persistence_across_instances_and_module_shortcut(tmp_path):
    first = create_or_update("document", "Report", writer(b"1"), root=tmp_path, conversation_id="c")
    second = OneFileRegistry(tmp_path, "c").create_or_update("document", "Report", writer(b"2"))
    assert second.path == first.path and second.version == 2
    assert OneFileRegistry(tmp_path, "c").get("document", "Missing") is None
    assert OneFileRegistry(tmp_path, "c").history("document", "Missing") == []


def test_preexisting_unregistered_file_is_adopted_not_lost(tmp_path):
    reg = OneFileRegistry(tmp_path, "c")
    # Simulate a file already sitting at the artifact path with no manifest.
    probe = reg.create_or_update("document", "Report", writer(b"registered"))
    (tmp_path / "manifest.json").unlink()
    for snap in tmp_path.rglob("*"):
        if snap.is_file() and ".versions" in snap.parts:
            snap.unlink()

    art = OneFileRegistry(tmp_path, "c").create_or_update("document", "Report", writer(b"new"))
    assert art.path == probe.path and art.version == 2
    history = OneFileRegistry(tmp_path, "c").history("document", "Report")
    assert (tmp_path / history[0]["history_path"]).read_bytes() == b"registered"


def test_slugify():
    assert slugify("Q3 Report!") == "q3-report"
    assert slugify("  Café — déjà vu  ") == "cafe-deja-vu"
    assert slugify("!!!") == "untitled"
    assert slugify("../escape") == "escape"
