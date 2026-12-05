"""The released wheel carries every file the engine needs.

The next release is the first to ship Developer Studio V32–V54, phone control and the Mewlith
brand assets. A file under ``mewlith/`` that no package-data pattern matches would silently
be missing from the wheel, the Store package and the installed engine.
"""
from __future__ import annotations

import fnmatch
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "mewlith"


def _patterns() -> list[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["tool"]["setuptools"]["package-data"]["mewlith"]


def _data_files() -> list[str]:
    out = []
    for path in PKG.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".py", ".pyc"):
            continue
        out.append(path.relative_to(PKG).as_posix())
    return sorted(out)


def _covered(rel: str, patterns: list[str]) -> bool:
    # setuptools globs don't cross "/" with "*", so compare directory depth too.
    return any(fnmatch.fnmatch(rel, pat) and rel.count("/") == pat.count("/") for pat in patterns)


def test_every_data_file_is_in_package_data():
    patterns = _patterns()
    missing = [rel for rel in _data_files() if not _covered(rel, patterns)]
    assert not missing, f"add a package-data pattern for: {missing[:10]}"


def test_brand_assets_the_pages_load_are_packaged():
    patterns = _patterns()
    for page in (PKG / "web").glob("*.html"):
        text = page.read_text(encoding="utf-8")
        for ref in set(re.findall(r'/static/(brand/[\w.-]+\.svg)', text)):
            assert (PKG / "web" / "static" / ref).is_file(), ref
            assert _covered(f"web/static/{ref}", patterns), ref


def test_main_only_developer_studio_modules_are_python_packages():
    # These modules are on main but not in v5.6.0; the next release must include them.
    for name in ("developer_run", "developer_git", "developer_remote", "developer_pulls",
                 "developer_safe_patch", "developer_safe_create", "developer_agent_patch",
                 "developer_task_plan", "developer_debug", "developer_devices",
                 "developer_phone", "developer_phone_wda", "offline_tune", "studio_queue"):
        assert (PKG / f"{name}.py").is_file(), name


def test_director_registry_and_editor_ship_in_the_package():
    """The Store package bundles the wheel built from these patterns: the engine registry, its licence gate,
    the sync and motion checks and the storyboard editor must be in it."""
    patterns = _patterns()
    skill = "skills_bundled/mewlith-director"
    for rel in (f"{skill}/data/engine_registry.json", f"{skill}/scripts/_registry.py",
                f"{skill}/scripts/sync_check.py", f"{skill}/scripts/motion_check.py",
                "web/static/director-storyboard.js", "web/static/director-storyboard.css"):
        assert (PKG / rel).is_file(), rel
        assert _covered(rel, patterns), f"{rel} is not matched by a package-data pattern"
    assert (PKG / "director_engines.py").is_file() and (PKG / "director_storyboard.py").is_file()
