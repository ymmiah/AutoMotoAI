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


def open_windows_regular(root: Path, relative: Path) -> int:  # pragma: no cover - Windows only
    """Acquire a verified fixed-drive regular-file handle, deny write/delete sharing.

    The caller owns the returned descriptor. Take identity snapshots from
    handles at every stage: Windows path-stat and descriptor-stat may return
    different metadata timestamps for the same unchanged file (CPython #157671).
    """
    import ctypes
    import msvcrt
    import stat
    from ctypes import wintypes

    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise NativeHandleError("Invalid relative file.")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    getdrive = kernel.GetDriveTypeW
    getdrive.argtypes = [wintypes.LPCWSTR]
    getdrive.restype = wintypes.UINT
    if getdrive(root.anchor) != 3:
        raise NativeHandleError("Only fixed local drives are supported.")
    create = kernel.CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                       wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    gettype = kernel.GetFileType
    gettype.argtypes = [wintypes.HANDLE]
    gettype.restype = wintypes.DWORD
    # GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT.
    handle = create(str(root / relative), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value or handle is None:
        raise NativeHandleError("Cannot acquire verified file handle.")
    try:
        if gettype(handle) != 1:
            raise NativeHandleError("Not a disk file.")
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        close(handle)
        raise
    try:
        check_windows_handle(fd, root, relative)
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or not st.st_ino
                or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)):
            raise NativeHandleError("Unsafe or unidentified file handle.")
        return fd
    except BaseException:
        os.close(fd)
        raise
