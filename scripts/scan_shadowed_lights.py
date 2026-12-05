# -*- coding: utf-8 -*-
"""Scan SFM binaries for the shadowed-lights limit check (read-only).

Finds ASCII strings containing 'shadowed' and nearby `cmp reg, 8`
immediate comparisons so the patcher can ship a verified signature.
"""

from __future__ import annotations

import os
import re
import sys

GAME_DIR = r"D:\SteamLibrary\steamapps\common\SourceFilmmaker\game"

TARGETS = [
    os.path.join(GAME_DIR, "bin", name)
    for name in (
        "client.dll", "engine.dll", "materialsystem.dll", "shaderapidx9.dll",
        "vstdlib.dll", "sfm.dll", "toolsclient.dll",
    )
] + [
    os.path.join(GAME_DIR, "tf", "bin", name)
    for name in ("client.dll", "engine.dll", "materialsystem.dll", "shaderapidx9.dll")
]

STRING_RE = re.compile(rb"[\x20-\x7e]{6,}")

CMP_R32_IMM8 = [
    (b"\x3D", "eax"), (b"\x83\xF8", "eax"), (b"\x83\xF9", "ecx"),
    (b"\x83\xFA", "edx"), (b"\x83\xFB", "ebx"), (b"\x83\xFE", "esi"),
    (b"\x83\xFF", "edi"), (b"\x83\xF9\x08", "ecx8"),
]


def section_of(data: bytes, off: int) -> str:
    # crude: just report offset; PE section parse below
    return f"0x{off:08X}"


def pe_sections(data: bytes):
    try:
        pe = int.from_bytes(data[0x3C:0x40], "little")
        nsec = int.from_bytes(data[pe + 6:pe + 8], "little")
        opt_size = int.from_bytes(data[pe + 20:pe + 22], "little")
        sec = pe + 24 + opt_size
        out = []
        for i in range(nsec):
            s = sec + i * 40
            name = data[s:s + 8].rstrip(b"\x00").decode("ascii", "replace")
            vsize = int.from_bytes(data[s + 8:s + 12], "little")
            va = int.from_bytes(data[s + 12:s + 16], "little")
            rawsize = int.from_bytes(data[s + 16:s + 20], "little")
            rawptr = int.from_bytes(data[s + 20:s + 24], "little")
            out.append((name, va, vsize, rawptr, rawsize))
        return out
    except Exception:
        return []


def va_to_file(sections, va):
    for name, base, vsize, rawptr, rawsize in sections:
        if base <= va < base + max(vsize, rawsize):
            return rawptr + (va - base)
    return None


def file_to_section(sections, off):
    for name, base, vsize, rawptr, rawsize in sections:
        if rawptr <= off < rawptr + rawsize:
            return name
    return "?"


def scan(path: str) -> None:
    if not os.path.isfile(path):
        return
    with open(path, "rb") as f:
        data = f.read()
    sections = pe_sections(data)
    hits = []
    for m in STRING_RE.finditer(data):
        s = m.group()
        if b"shadowed" in s.lower() or b"shadow light" in s.lower():
            hits.append((m.start(), s))
    if not hits:
        print(f"\n### {path}: no 'shadowed' strings")
        return
    print(f"\n### {path} ({len(data)} bytes)")
    for off, s in hits[:60]:
        print(f"  {file_to_section(sections, off):>8} 0x{off:08X}: {s[:120]!r}")


if __name__ == "__main__":
    for t in TARGETS:
        scan(t)
