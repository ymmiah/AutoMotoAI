"""Compatibility shim: the ``automoto`` package is now called ``mewlith``.

``import automoto`` / ``from automoto.x import y`` / ``python -m automoto`` keep working for scripts written
before the rename: every ``automoto.<name>`` module IS the matching ``mewlith.<name>`` module (same object, same
state), and a DeprecationWarning says to switch. Nothing else lives here. Remove in a future major version.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys
import warnings

warnings.warn("The 'automoto' package is now 'mewlith'; please import mewlith instead "
              "(automoto keeps working for now).", DeprecationWarning, stacklevel=2)

import mewlith as _mewlith  # noqa: E402

_OLD, _NEW = "automoto", "mewlith"


class _AliasLoader(importlib.abc.Loader):
    def __init__(self, target: str) -> None:
        self.target = target

    def create_module(self, spec):  # noqa: D401 - return the real mewlith module itself
        return importlib.import_module(self.target)

    def exec_module(self, module) -> None:  # already executed by its real import
        pass


class _AliasFinder(importlib.abc.MetaPathFinder):
    """Resolve ``automoto.<x>`` to the already-importable ``mewlith.<x>`` (no code is loaded from here)."""

    def find_spec(self, fullname, path=None, target=None):
        if not fullname.startswith(_OLD + "."):
            return None
        new = _NEW + fullname[len(_OLD):]
        if new == _NEW + ".__main__":
            return None  # automoto/__main__.py below handles ``python -m automoto``
        if importlib.util.find_spec(new) is None:
            return None
        return importlib.util.spec_from_loader(fullname, _AliasLoader(new))


if not any(isinstance(f, _AliasFinder) for f in sys.meta_path):
    sys.meta_path.insert(0, _AliasFinder())

__version__ = _mewlith.__version__
APP_NAME = _mewlith.APP_NAME
CODENAME = _mewlith.CODENAME


def __getattr__(name: str):
    try:
        return importlib.import_module(f"{_NEW}.{name}")
    except ModuleNotFoundError:
        raise AttributeError(name) from None
