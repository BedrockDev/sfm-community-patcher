# -*- coding: utf-8 -*-
"""Xrefs to 'Too many shadowed lights!' with correct ImageBase."""

from __future__ import annotations

import os
import struct
import sys

sys.path.insert(0, r"D:\sfm_community_patcher\scripts")
from scan_shadowed_lights import pe_sections  # noqa: E402

B = r"D:\SteamLibrary\steamapps\common\SourceFilmmaker\game"
PATH = os.path.join(B, "bin", "tools", "ifm.dll")
STRING = b"Too many shadowed lights! (%d > %d)"


def main() -> None:
    with open(PATH, "rb") as f:
        data = f.read()
    pe = int.from_bytes(data[0x3C:0x40], "little")
    magic = int.from_bytes(data[pe + 24:pe + 26], "little")
    image_base = int.from_bytes(data[pe + 52:pe + 56], "little")
    print(f"PE magic 0x{magic:04X} image_base 0x{image_base:08X}")
    sections = pe_sections(data)
    off = data.find(STRING)
    rva = None
    for name, base, vsize, rawptr, rawsize in sections:
        if rawptr <= off < rawptr + max(rawsize, vsize):
            rva = base + (off - rawptr)
            print(f"string in {name}: file 0x{off:08X} rva 0x{rva:08X} va 0x{image_base + rva:08X}")
    needle = struct.pack("<I", image_base + rva)
    total = 0
    for name, base, vsize, rawptr, rawsize in sections:
        if name not in (".text", ".rdata", ".data"):
            continue
        blob = data[rawptr:rawptr + rawsize]
        pos = 0
        while True:
            i = blob.find(needle, pos)
            if i < 0:
                break
            pos = i + 1
            total += 1
            fo = rawptr + i
            print(f"\n--- ref in {name} file 0x{fo:08X} va 0x{image_base + base + i:08X} ---")
            print(data[fo - 128:fo + 64].hex(" "))
    print(f"\ntotal refs: {total}")


if __name__ == "__main__":
    main()
