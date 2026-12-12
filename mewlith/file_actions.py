"""Open, show in folder and "save a copy as" for files the agent made - on the user's own computer.

Called only by the local web API (POST /api/files/action) after it has checked the session token,
that the caller is on this computer, and that the path is a real file inside the workspace
(symlinks resolved, traversal refused). This module adds the last two rules:

* Never execute. "Open" refuses programs and scripts (by extension *and* by their first bytes:
  Windows PE "MZ", ELF, Mach-O, "#!" scripts), so a file a model wrote can't run by a click.
  Showing such a file in its folder is still allowed.
* No shell. Every command is an argument list (Windows Explorer gets one fixed, quoted string),
  and names reach dialogs through environment variables, never through the command text.
"""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

# Programs, scripts, installers, shortcuts and macro-enabled documents: never opened by a click.
RUNNABLE = {
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".ps1xml", ".vbs", ".vbe", ".js", ".jse", ".wsf",
    ".wsh", ".msi", ".msp", ".mst", ".scr", ".pif", ".cpl", ".hta", ".jar", ".lnk", ".url", ".reg", ".inf",
    ".msc", ".gadget", ".application", ".appref-ms", ".appx", ".appxbundle", ".msix", ".msixbundle",
    ".settingcontent-ms", ".library-ms", ".search-ms", ".scf", ".chm", ".hlp", ".dll", ".sys", ".drv", ".ocx",
    ".sh", ".bash", ".zsh", ".ksh", ".csh", ".fish", ".command", ".tool", ".app", ".pkg", ".mpkg", ".dmg",
    ".scpt", ".scptd", ".applescript", ".workflow", ".terminal", ".desktop", ".run", ".bin", ".appimage",
    ".deb", ".rpm", ".snap", ".flatpakref", ".py", ".pyw", ".pyz", ".pyc", ".rb", ".pl", ".php", ".lua", ".tcl",
    ".iso", ".img", ".vhd", ".vhdx", ".xll", ".xlam", ".ppam", ".docm", ".dotm", ".xlsm", ".xltm", ".xlsb",
    ".pptm", ".potm", ".ppsm", ".sldm", ".so", ".dylib", ".elf", ".out",
}
_MAGIC = (b"MZ", b"\x7fELF", b"#!", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe",
          b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


class ActionError(Exception):
    """A refused or failed action; the message is safe to show the user."""

    def __init__(self, message: str, *, blocked: bool = False):
        super().__init__(message)
        self.blocked = blocked


def platform() -> str:
    return "windows" if os.name == "nt" else "macos" if sys.platform == "darwin" else "linux"


def runnable(p: Path) -> str:
    """Why opening the file could run code, or "" when it is a plain document."""
    ext = p.suffix.lower()
    if ext in RUNNABLE:
        return f"'{ext}' files are programs or scripts (or can contain macros)"
    try:
        with p.open("rb") as fh:
            head = fh.read(4)
    except OSError:
        return "the file can't be read"
    if any(head.startswith(m) for m in _MAGIC):
        return "the file is a program or script inside (it starts like one)"
    return ""


def available() -> dict[str, bool]:
    """What this computer can do. Linux needs a desktop session for any of it."""
    plat = platform()
    if plat == "linux":
        gui = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
        opener = gui and bool(shutil.which("xdg-open"))
        return {"open": opener, "reveal": opener,
                "save_dialog": gui and bool(shutil.which("zenity") or shutil.which("kdialog"))}
    return {"open": True, "reveal": True, "save_dialog": plat == "macos" or bool(shutil.which("powershell"))}


def _spawn(argv: list[str] | str) -> None:
    kw: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                "close_fds": True}
    if os.name != "nt":
        kw["start_new_session"] = True
    subprocess.Popen(argv, **kw)  # nosec B603


def open_file(p: Path) -> None:
    why = runnable(p)
    if why:
        raise ActionError(f"Not opened, for your safety: {why}. Mewlith never runs files. "
                          "Use Show in folder if you want to look at it yourself.", blocked=True)
    plat = platform()
    if plat == "windows":
        os.startfile(str(p))  # type: ignore[attr-defined]  # nosec B606
    elif plat == "macos":
        _spawn(["open", str(p)])
    else:
        if not available()["open"]:
            raise ActionError("This computer has no desktop session to open files in.")
        _spawn(["xdg-open", str(p)])


def reveal(p: Path) -> None:
    plat = platform()
    if plat == "windows":
        # Explorer parses its own command line: /select,"<path>". Windows paths can't contain a quote.
        if '"' in str(p):
            raise ActionError("bad file name")
        _spawn(f'explorer.exe /select,"{p}"')
    elif plat == "macos":
        _spawn(["open", "-R", str(p)])
    else:
        gdbus = shutil.which("gdbus")
        if gdbus:
            try:
                r = subprocess.run([gdbus, "call", "--session", "--dest", "org.freedesktop.FileManager1",  # nosec B603
                                    "--object-path", "/org/freedesktop/FileManager1",
                                    "--method", "org.freedesktop.FileManager1.ShowItems",
                                    "['" + p.as_uri().replace("'", "%27") + "']", ""],
                                   capture_output=True, timeout=5, check=False)
                if r.returncode == 0:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
        if not available()["reveal"]:
            raise ActionError("This computer has no desktop session to show folders in.")
        _spawn(["xdg-open", str(p.parent)])


_PS_SAVE = (
    "Add-Type -AssemblyName System.Windows.Forms;"
    "$o = New-Object System.Windows.Forms.Form -Property @{TopMost=$true; ShowInTaskbar=$false};"
    "$d = New-Object System.Windows.Forms.SaveFileDialog;"
    "$d.Title = 'Save a copy'; $d.FileName = $env:MEWLITH_SAVE_NAME; $d.OverwritePrompt = $true;"
    "$d.Filter = $env:MEWLITH_SAVE_FILTER;"
    "if ($d.ShowDialog($o) -eq 'OK') { [Console]::Out.Write($d.FileName) }"
)
_AS_SAVE = 'POSIX path of (choose file name with prompt "Save a copy" default name (system attribute "MEWLITH_SAVE_NAME"))'


def ask_save_path(name: str) -> str | None:
    """Show the computer's own Save dialog. Returns the chosen path, or None when cancelled."""
    plat = platform()
    ext = Path(name).suffix
    env = {**os.environ, "MEWLITH_SAVE_NAME": name,
           "MEWLITH_SAVE_FILTER": f"{ext.upper()[1:] or 'All'} file|*{ext or '.*'}|All files|*.*"}
    if plat == "windows":
        argv = ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-Command", _PS_SAVE]
    elif plat == "macos":
        argv = ["osascript", "-e", _AS_SAVE]
    elif not available()["save_dialog"]:
        raise ActionError("no save dialog on this computer")  # no desktop session, or no zenity/kdialog
    elif shutil.which("zenity"):
        argv = ["zenity", "--file-selection", "--save", "--confirm-overwrite", "--title=Save a copy",
                f"--filename={name}"]
    elif shutil.which("kdialog"):
        argv = ["kdialog", "--getsavefilename", name]
    else:
        raise ActionError("no save dialog on this computer")
    kw: dict = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=900, env=env, check=False, **kw)  # nosec B603
    except (OSError, subprocess.SubprocessError) as exc:
        raise ActionError(f"the save dialog didn't open ({exc.__class__.__name__})") from None
    if r.returncode not in (0, 1) and not (r.stdout or "").strip():  # 1 = the person pressed Cancel
        raise ActionError("the save dialog didn't open")
    return (r.stdout or "").strip() or None


def downloads_dir() -> Path:
    d = Path.home() / "Downloads"
    return d if d.is_dir() else Path.home()


def unique(dest: Path) -> Path:
    if not dest.exists():
        return dest
    for i in range(2, 1000):
        cand = dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
        if not cand.exists():
            return cand
    raise ActionError("too many files with this name in the folder")


def save_copy(src: Path) -> dict:
    """Ask where to save (the computer's own dialog), then copy. Without a dialog: copy into Downloads."""
    fallback = False
    try:
        chosen = ask_save_path(src.name)
    except ActionError:
        chosen, fallback = str(unique(downloads_dir() / src.name)), True
    if not chosen:
        return {"ok": False, "cancelled": True}
    dest = Path(chosen).expanduser()
    if not dest.is_absolute() or not dest.parent.is_dir():
        raise ActionError("that folder doesn't exist")
    if dest.resolve() != src.resolve():
        shutil.copyfile(src, dest)
    return {"ok": True, "saved": str(dest), "fallback": fallback}
