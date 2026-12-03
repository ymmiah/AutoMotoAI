"""Find a font file by family name and check which characters it covers, without fontconfig.

Windows and macOS usually have no ``fc-list``/``fc-match``. This reads the font files directly:
the ``name`` table for the family and the ``cmap`` table (formats 4 and 12) for coverage.
TrueType/OpenType files and collections (.ttc/.otc) are supported. Pure standard library.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

EXTS = {".ttf", ".otf", ".ttc", ".otc"}
MAX_FILES = 6000


def font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "win32":
        win = Path(os.environ.get("WINDIR", "C:/Windows"))
        local = Path(os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local")))
        dirs = [win / "Fonts", local / "Microsoft" / "Windows" / "Fonts"]
    elif sys.platform == "darwin":
        dirs = [Path("/System/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"), Path("/Library/Fonts"),
                home / "Library" / "Fonts"]
    else:
        dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts", home / ".local/share/fonts"]
    extra = os.environ.get("MEWLITH_FONT_DIRS", "")
    dirs = [Path(p) for p in extra.split(os.pathsep) if p.strip()] + dirs
    return [d for d in dirs if d.is_dir()]


def font_files() -> list[Path]:
    out: list[Path] = []
    for d in font_dirs():
        for root, _dirs, files in os.walk(d):
            for f in files:
                if Path(f).suffix.lower() in EXTS:
                    out.append(Path(root) / f)
                    if len(out) >= MAX_FILES:
                        return out
    return out


def _faces(data: bytes) -> list[int]:
    if data[:4] == b"ttcf":
        n = struct.unpack(">I", data[8:12])[0]
        return list(struct.unpack(f">{n}I", data[12:12 + 4 * n]))
    return [0]


def _tables(data: bytes, off: int) -> dict[bytes, tuple[int, int]]:
    n = struct.unpack(">H", data[off + 4:off + 6])[0]
    out = {}
    for i in range(n):
        rec = off + 12 + 16 * i
        tag, _chk, toff, tlen = struct.unpack(">4sIII", data[rec:rec + 16])
        out[tag] = (toff, tlen)
    return out


def _families(data: bytes, tables: dict) -> set[str]:
    if b"name" not in tables:
        return set()
    base, _ = tables[b"name"]
    _fmt, count, soff = struct.unpack(">HHH", data[base:base + 6])
    names = set()
    for i in range(count):
        pid, eid, _lid, nid, ln, off = struct.unpack(">HHHHHH", data[base + 6 + 12 * i: base + 18 + 12 * i])
        if nid not in (1, 16):
            continue
        raw = data[base + soff + off: base + soff + off + ln]
        try:
            names.add((raw.decode("utf-16-be") if pid in (0, 3) else raw.decode("latin-1")).strip())
        except UnicodeDecodeError:
            continue
    return names


def _cmap(data: bytes, tables: dict):
    """Return a function codepoint -> bool (has a real glyph)."""
    if b"cmap" not in tables:
        return lambda cp: False
    base, _ = tables[b"cmap"]
    n = struct.unpack(">H", data[base + 2:base + 4])[0]
    subs = {}
    for i in range(n):
        pid, eid, off = struct.unpack(">HHI", data[base + 4 + 8 * i: base + 12 + 8 * i])
        subs[(pid, eid)] = base + off
    for key in ((3, 10), (0, 6), (0, 4)):
        if key in subs and struct.unpack(">H", data[subs[key]:subs[key] + 2])[0] == 12:
            t = subs[key]
            groups = struct.unpack(">I", data[t + 12:t + 16])[0]
            ranges = [struct.unpack(">III", data[t + 16 + 12 * g: t + 28 + 12 * g]) for g in range(groups)]
            return lambda cp: any(s <= cp <= e and (gid + cp - s) != 0 for s, e, gid in ranges)
    for key in ((3, 1), (0, 3), (0, 4), (0, 1), (0, 0), (3, 0)):
        if key in subs and struct.unpack(">H", data[subs[key]:subs[key] + 2])[0] == 4:
            t = subs[key]
            seg = struct.unpack(">H", data[t + 6:t + 8])[0] // 2
            ends = struct.unpack(f">{seg}H", data[t + 14:t + 14 + 2 * seg])
            starts = struct.unpack(f">{seg}H", data[t + 16 + 2 * seg:t + 16 + 4 * seg])
            deltas = struct.unpack(f">{seg}h", data[t + 16 + 4 * seg:t + 16 + 6 * seg])
            ro_pos = t + 16 + 6 * seg
            ros = struct.unpack(f">{seg}H", data[ro_pos:ro_pos + 2 * seg])

            def has(cp: int) -> bool:
                if cp > 0xFFFF:
                    return False
                for i in range(seg):
                    if starts[i] <= cp <= ends[i]:
                        if ros[i] == 0:
                            return (cp + deltas[i]) & 0xFFFF != 0
                        addr = ro_pos + 2 * i + ros[i] + 2 * (cp - starts[i])
                        g = struct.unpack(">H", data[addr:addr + 2])[0]
                        return g != 0
                return False
            return has
    return lambda cp: False


def _read(path: Path):
    try:
        data = path.read_bytes()
        for off in _faces(data):
            tables = _tables(data, off)
            yield _families(data, tables), _cmap(data, tables)
    except (OSError, struct.error, IndexError, ValueError):
        return


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


def find(family: str, chars: str = "") -> Path | None:
    """First font file whose family is ``family`` (case-insensitive) and that covers ``chars``.

    Only files whose name looks like the family are opened (``NotoSansBengali-Regular.ttf`` for
    "Noto Sans Bengali", ``segoeui.ttf`` for "Segoe UI"), so this stays fast on big font folders."""
    want = family.strip().lower()
    key, first = _norm(family), _norm(family.split()[0]) if family.split() else ""
    cps = [ord(c) for c in set(chars) if not c.isspace()]
    for f in font_files():
        stem = _norm(f.stem)
        if not (stem.startswith(key) or key.startswith(stem[:max(4, len(first))]) or (first and stem.startswith(first))):
            continue
        for fams, has in _read(f):
            if want in {x.lower() for x in fams} and all(has(cp) for cp in cps):
                return f
    return None


def any_covering(chars: str) -> tuple[str, Path] | None:
    """(family, file) of any installed font that covers every character in ``chars``."""
    cps = [ord(c) for c in set(chars) if not c.isspace()]
    for f in sorted(font_files()):
        try:
            if f.stat().st_size > 40_000_000:  # skip huge CJK collections in the fallback scan
                continue
        except OSError:
            continue
        for fams, has in _read(f):
            if fams and all(has(cp) for cp in cps):
                return sorted(fams)[0], f
    return None
