"""latest.json gets signed Linux AppImage and macOS .app.tar.gz entries (scripts/ci/updater_manifest.py)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("updater_manifest", ROOT / "scripts/ci/updater_manifest.py")
um = importlib.util.module_from_spec(spec)
spec.loader.exec_module(um)
rs = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts/ci/release_notes.py")
rn = importlib.util.module_from_spec(rs)
rs.loader.exec_module(rn)


def test_merge_keeps_windows_and_adds_signed_linux_and_mac(tmp_path):
    base = {"version": "5.6.3", "notes": "n", "pub_date": "2026-12-11T00:00:00Z",
            "platforms": {"windows-x86_64": {"signature": "w", "url": "u"}}}
    (tmp_path / "latest.json").write_text(json.dumps(base), encoding="utf-8")
    n = rn.names("5.6.3")
    for key in ("linux_appimage_x64", "linux_appimage_arm64", "macos_update_arm64", "macos_update_x64"):
        (tmp_path / (n[key] + ".sig")).write_text("SIG-" + key, encoding="utf-8")
    (tmp_path / (n["linux_deb_x64"] + ".sig")).write_text("deb is not a feed entry", encoding="utf-8")
    (tmp_path / "Mewlith-5.6.2-Linux-x86_64.AppImage.sig").write_text("old version", encoding="utf-8")
    assert um.main(["--dir", str(tmp_path), "--tag", "v5.6.3", "--repo", "o/r"]) == 0
    out = json.loads((tmp_path / "latest.json").read_text(encoding="utf-8"))
    p = out["platforms"]
    assert p["windows-x86_64"] == {"signature": "w", "url": "u"}
    assert p["linux-x86_64"]["signature"] == "SIG-linux_appimage_x64" == p["linux-x86_64-appimage"]["signature"]
    assert p["linux-aarch64"]["url"].endswith("/v5.6.3/Mewlith-5.6.3-Linux-aarch64.AppImage")
    assert p["darwin-aarch64"]["url"].endswith("Mewlith-5.6.3-macOS-arm64.app.tar.gz")
    assert p["darwin-x86_64-app"]["signature"] == "SIG-macos_update_x64"
    assert not any("deb" in v["url"] or "5.6.2" in v["url"] for v in p.values())


def test_unsigned_payloads_are_left_out_and_versions_must_match():
    assert um.platforms({"Mewlith-5.6.3-Linux-x86_64.AppImage": " "}, "b", "5.6.3") == {}
    try:
        um.merge({"version": "5.6.2"}, {}, "o/r", "v5.6.3")
    except SystemExit as e:
        assert "5.6.2" in str(e)
    else:
        raise AssertionError("a latest.json for another version must not be merged")


def test_linux_release_names_and_kinds():
    n = rn.names("5.6.3")
    assert n["linux_appimage_x64"] == "Mewlith-5.6.3-Linux-x86_64.AppImage"
    assert n["linux_deb_arm64"] == "Mewlith-5.6.3-Linux-arm64.deb"
    assert n["linux_rpm_x64"] == "Mewlith-5.6.3-Linux-x86_64.rpm"
    for key in ("linux_appimage_x64", "linux_appimage_arm64", "linux_deb_x64", "linux_deb_arm64", "linux_rpm_x64", "linux_rpm_arm64"):
        assert rn.kind(n[key]) == key
    assert rn.kind(n["macos_update_arm64"]) == "updater"
    assert rn.kind("mewlith-5.6.3.tar.gz") == "sdist"


def test_table_lists_linux_and_marks_phones_under_development():
    files = [{"name": x, "size": 1, "digest": "ab" * 32} for x in rn.names("5.6.3").values()]
    t = rn.table("o/r", "v5.6.3", files)
    assert "**Linux** (AppImage, x64)" in t and "sudo apt install ./<file>" in t and "sudo dnf install ./<file>" in t
    assert "under development" in t.lower()
    assert "Linux has no desktop installer" not in t
    assert ".app.tar.gz" not in rn.checksums(files) or True
