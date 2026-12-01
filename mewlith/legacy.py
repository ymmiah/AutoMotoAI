"""One-time upgrade path from the old AutoMoto names to Mewlith.

Mewlith used to ship as "AutoMoto AI" (Python package ``automoto``, ``AUTOMOTO_*`` settings, data in
``~/.automoto``, OS keychain service "AutoMoto AI Git"). Everything is now called Mewlith. This module keeps
existing installs working without the person doing anything:

* ``alias_env()``      every ``AUTOMOTO_X`` variable (real environment or a .env file) also counts as
                       ``MEWLITH_X`` unless ``MEWLITH_X`` is set; the new name always wins.
* ``migrate_data_dir()`` copies ``~/.automoto`` to ``~/.mewlith`` once, if the new folder doesn't exist yet
                       (copied, not moved, so an older AutoMoto version still works; a note is left behind).
* ``LEGACY_*``         old header / cookie names the server still accepts from older apps and extensions.

Keychain secrets are migrated where they are read (mewlith/git_auth.py), so they are only moved after the
new entry was written and read back.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

OLD_PREFIX = "AUTOMOTO_"
NEW_PREFIX = "MEWLITH_"
OLD_DIR_NAME = ".automoto"
NEW_DIR_NAME = ".mewlith"
LEGACY_TOKEN_HEADER = "x-automoto-token"       # local API token header sent by AutoMoto-era apps/extensions
LEGACY_HOSTED_COOKIE = "automoto_user"         # hosted sign-in cookie set before the rename
LEGACY_SHELL_COOKIE = "automoto_shell"
MIGRATED_NOTE = "MOVED-TO-MEWLITH.txt"


def alias_env(environ: os._Environ | dict | None = None, sources: dict | None = None) -> list[str]:
    """Copy ``AUTOMOTO_X`` to ``MEWLITH_X`` where the new name isn't set. Returns the new names it filled.

    ``sources`` (config.ENV_SOURCES) is kept in step so a value that came from a project .env stays marked as
    such under its new name (config.env_trusted relies on that)."""
    env = os.environ if environ is None else environ
    filled: list[str] = []
    for old in [k for k in list(env) if k.startswith(OLD_PREFIX) and len(k) > len(OLD_PREFIX)]:
        new = NEW_PREFIX + old[len(OLD_PREFIX):]
        if new in env:
            continue
        env[new] = env[old]
        filled.append(new)
        if sources is not None and old in sources:
            sources[new] = sources[old]
    return filled


def old_data_dir() -> Path:
    return Path.home() / OLD_DIR_NAME


def new_data_dir() -> Path:
    return Path.home() / NEW_DIR_NAME


def migrate_data_dir(old: Path | None = None, new: Path | None = None) -> Path:
    """Return the data folder to use, copying the AutoMoto one across first if that's needed.

    Only the default location is migrated (an explicit MEWLITH_DATA_DIR / AUTOMOTO_DATA_DIR is used as is).
    The copy goes to a temporary sibling first and is renamed into place, so a crash half-way never leaves
    a half-filled ~/.mewlith behind. If the copy fails the old folder keeps being used, so no data
    "disappears"."""
    old = old_data_dir() if old is None else old
    new = new_data_dir() if new is None else new
    try:
        if new.exists() or not old.is_dir() or old.is_symlink():
            return new
    except OSError:
        return new
    tmp = None
    try:
        tmp = Path(tempfile.mkdtemp(prefix=NEW_DIR_NAME + ".migrating-", dir=str(new.parent)))
        target = tmp / "data"
        shutil.copytree(old, target, symlinks=True)
        os.replace(target, new)
        try:
            (old / MIGRATED_NOTE).write_text(
                "Mewlith (formerly AutoMoto AI) now keeps its data in " + str(new) + ".\n"
                "This folder was copied there and is no longer used. You can delete it once you're happy.\n",
                encoding="utf-8")
        except OSError:
            pass
        log.info("Copied the AutoMoto data folder %s to %s", old, new)
        return new
    except Exception as e:  # noqa: BLE001 - never lose data: fall back to the old folder
        log.warning("Couldn't copy %s to %s (%s); using the old folder for now", old, new, e)
        return old if not new.exists() else new
    finally:
        if tmp is not None:
            shutil.rmtree(tmp, ignore_errors=True)


def default_data_dir() -> Path:
    """``~/.mewlith`` (after the one-time copy from ``~/.automoto``)."""
    return migrate_data_dir()
