# -*- coding: utf-8 -*-
"""Locate the shadowed-lights limit in ifm.dll / related SFM tool DLLs."""

from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, r"D:\sfm_community_patcher\scripts")
from scan_shadowed_lights import pe_sections, file_to_section  # noqa: E402

B = r"D:\SteamLibrary\steamapps\common\SourceFilmmaker\game"
TARGETS = [
    os.path.join(B, "bin", "tools", name)
    for name in ("ifm.dll", "pet.dll", "vmt.dll")
]

STRING_RE = re.compile(rb"[\x20-\x7e]{5,}")

if __name__ == "__main__":
    for path in TARGETS:
        if not os.path.isfile(path):
            print("missing:", path)
            continue
        with open(path, "rb") as f:
            data = f.read()
        sections = pe_sections(data)
        print(f"\n### {path} ({len(data)} bytes)")
        for m in STRING_RE.finditer(data):
            s = m.group()
            low = s.lower()
            if b"shadow" in low and (b"light" in low or b"limit" in low or b"max" in low):
                print(f"  {file_to_section(sections, m.start()):>8} 0x{m.start():08X}: {s[:140]!r}")
