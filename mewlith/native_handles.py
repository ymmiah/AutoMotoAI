"""Minimal kernel-handle verification. No configuration or dotenv imports."""
from __future__ import annotations
import os
from pathlib import Path

class NativeHandleError(RuntimeError):
    """The opened handle could not be bound to the approved path."""


def check_windows_handle(fd: int, root: Path, relative: Path) -> None:  # pragma: no cover - Windows only
    import ctypes
    import msvcrt
    from ctypes import wintypes

    getpath = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    getpath.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
    getpath.restype = wintypes.DWORD
    handle = msvcrt.get_osfhandle(fd)
    length = getpath(handle, None, 0, 0)
    if length == 0 or length > 32768:
        raise NativeHandleError("Cannot verify artifact output handle.")
    buf = ctypes.create_unicode_buffer(length + 1)
    n = getpath(handle, buf, len(buf), 0)
    if n == 0 or n >= len(buf):
        raise NativeHandleError("Cannot verify artifact output handle.")
    raw = buf.value
    if raw.startswith("\\\\?\\UNC\\"):
        raw = "\\\\" + raw[8:]
    elif raw.startswith("\\\\?\\"):
        raw = raw[4:]
    actual = Path(raw)
    # Bound the actual opened kernel handle, rather than trusting the path text.
    if os.path.normcase(str(actual)) != os.path.normcase(str(root / relative)):
        raise NativeHandleError("Artifact output escaped its approved workspace.")
