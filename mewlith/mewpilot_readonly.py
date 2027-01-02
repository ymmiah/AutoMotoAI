"""Experimental one-shot read-only worker for an already approved lease.

No path is accepted from IPC callers. The trusted broker supplies the resource.
The returned base64 is data, never instructions, and is not logged.
"""
from __future__ import annotations

import base64
import hashlib
import os
import stat
from contextlib import contextmanager
from pathlib import Path

from mewlith.native_handles import NativeHandleError, check_windows_handle
from mewlith.mewpilot_broker import PilotDenied, _identity, _relative

MAX_READ = 4096
MAX_ENTRIES = 48


def _check_file(fd, lease):
    st = os.fstat(fd)
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1
            or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            or _identity(st) != lease.identity or st.st_size > MAX_READ):
        raise PilotDenied("Approved regular file identity or size changed.")


@contextmanager
def _held_resource(lease, root):
    parts = _relative(lease.action.relative_path)
    descriptors = []
    try:
        if os.name == "nt":
            if lease.action.kind != "read_file":
                raise PilotDenied("Native directory enumeration is not verified on Windows.")
            import ctypes
            import msvcrt
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            getdrive = kernel.GetDriveTypeW
            getdrive.argtypes = [wintypes.LPCWSTR]
            getdrive.restype = wintypes.UINT
            if getdrive(root.anchor) != 3:
                raise PilotDenied("Only fixed local drives are supported.")
            create = kernel.CreateFileW
            create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                               wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            create.restype = wintypes.HANDLE
            close = kernel.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            gettype = kernel.GetFileType
            gettype.argtypes = [wintypes.HANDLE]
            gettype.restype = wintypes.DWORD
            # OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT; no write or delete sharing.
            handle = create(str(root.joinpath(*parts)), 0x80000000, 1, None, 3, 0x00200000, None)
            if handle == ctypes.c_void_p(-1).value or handle is None:
                raise PilotDenied("Cannot acquire approved file handle.")
            try:
                if gettype(handle) != 1:
                    raise PilotDenied("Not a disk file.")
                fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            except BaseException:
                close(handle)
                raise
            descriptors.append(fd)
            check_windows_handle(fd, root, Path(*parts))
            _check_file(fd, lease)
        else:
            if (not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY")
                    or os.open not in os.supports_dir_fd):
                raise PilotDenied("Secure native access unavailable.")
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            dirflags = flags | os.O_DIRECTORY
            descriptors.append(os.open(root, dirflags))
            if _identity(os.fstat(descriptors[-1]), root=True) != lease._broker._roots[lease.action.root_id].identity:
                raise PilotDenied("Held root changed.")
            for part in parts[:-1] if lease.action.kind == "read_file" else parts:
                lease.checkpoint()
                descriptors.append(os.open(part, dirflags, dir_fd=descriptors[-1]))
            if lease.action.kind == "read_file":
                descriptors.append(os.open(parts[-1], flags, dir_fd=descriptors[-1]))
                _check_file(descriptors[-1], lease)
            elif _identity(os.fstat(descriptors[-1])) != lease.identity:
                raise PilotDenied("Held directory changed.")
        yield descriptors[-1]
    except (OSError, NativeHandleError, ValueError):
        raise PilotDenied("Cannot safely open or verify approved resource.") from None
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def execute_readonly(lease):
    """Called only by authenticated sidecar dispatch, once per consumed lease."""
    lease.checkpoint()
    action = lease.action
    if action.kind not in {"read_file", "list_directory"}:
        raise PilotDenied("This native adapter is not available.")
    root = lease._broker._root(action.root_id)
    with _held_resource(lease, root) as fd:
        if action.kind == "read_file":
            result = bytearray()
            while len(result) <= MAX_READ:
                lease.checkpoint()
                _check_file(fd, lease)
                block = os.read(fd, min(1024, MAX_READ + 1 - len(result)))
                if not block:
                    break
                result.extend(block)
            if len(result) > MAX_READ or len(result) != os.fstat(fd).st_size:
                raise PilotDenied("Approved file exceeds read bound or changed.")
            _check_file(fd, lease)
            if os.name == "nt":
                try:
                    check_windows_handle(fd, root, Path(*_relative(action.relative_path)))
                except NativeHandleError:
                    raise PilotDenied("Approved handle changed.") from None
            data = bytes(result)
            output = {"kind": "read_file", "encoding": "base64", "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest(),
                      "data": base64.b64encode(data).decode("ascii")}
        else:
            if os.scandir not in os.supports_fd:
                raise PilotDenied("Held-descriptor enumeration unavailable.")
            entries = []
            with os.scandir(fd) as iterator:
                for i, entry in enumerate(iterator):
                    lease.checkpoint()
                    if i >= MAX_ENTRIES:
                        raise PilotDenied("Directory exceeds entry bound.")
                    try:
                        _relative(entry.name)
                    except PilotDenied:
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if stat.S_ISLNK(st.st_mode) or not (stat.S_ISDIR(st.st_mode) or
                            (stat.S_ISREG(st.st_mode) and st.st_nlink == 1)):
                        continue
                    # Keep a worst-case escaped JSON result below the private frame cap.
                    if len(entry.name.encode("utf-8", "strict")) > 32:
                        continue
                    entries.append({"name": entry.name, "kind": "directory" if stat.S_ISDIR(st.st_mode) else "file"})
            if _identity(os.fstat(fd)) != lease.identity:
                raise PilotDenied("Directory changed during enumeration.")
            output = {"kind": "list_directory", "entries": sorted(entries, key=lambda x: x["name"]),
                      "filtered": True}
        lease.checkpoint()
    lease.checkpoint()
    return output
