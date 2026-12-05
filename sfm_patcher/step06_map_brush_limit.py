# -*- coding: utf-8 -*-
"""
Step 6 — BSP brush count at map load (engine.dll).

Engine error: "Map has too many brushes"
Raises the runtime check in CMod_LoadBrushes from 8192 (0x2000) to 16384 (0x4000).
Does not change VBSP compile limits or brushside/vert caps.

Usage:
    py -3 sfm_patcher\\step06_map_brush_limit.py [--bin-dir ...]
    py -3 sfm_patcher\\step06_map_brush_limit.py --dry-run
    py -3 sfm_patcher\\step06_map_brush_limit.py --restore
"""

from __future__ import annotations

import argparse
import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from lib.binary_patch import PatchError, fail, resolve_bin_dir  # noqa: E402
from lib.step_runner import restore_step, run_step  # noqa: E402

STEP_ID = "map_brush_limit"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SFM Step 6: Map brush limit 8192 -> 16384 (engine.dll)"
    )
    parser.add_argument("--bin-dir", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()

    bin_dir = os.path.abspath(args.bin_dir or resolve_bin_dir(_SCRIPT_DIR))

    if args.restore:
        restore_step(STEP_ID, bin_dir)
        return

    res = run_step(STEP_ID, bin_dir, dry_run=args.dry_run)
    if res.status == "error":
        fail(res.message)
    if not args.dry_run:
        print("Done: brush limit 8192 -> 16384. Restart SFM.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except PatchError as exc:
        fail(str(exc))
