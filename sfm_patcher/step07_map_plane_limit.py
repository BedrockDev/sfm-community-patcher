# -*- coding: utf-8 -*-
"""
Step 7 — BSP plane count at map load (engine.dll).

Engine error: "Map has too many planes"
Raises runtime checks in CMod_LoadPlanes from 65536 (0x10000) to 131072 (0x20000).
Does not change VBSP compile limits.

Usage:
    py -3 sfm_patcher\\step07_map_plane_limit.py [--bin-dir ...]
    py -3 sfm_patcher\\step07_map_plane_limit.py --dry-run
    py -3 sfm_patcher\\step07_map_plane_limit.py --restore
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

STEP_ID = "map_plane_limit"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SFM Step 7: Map plane limit 65536 -> 131072 (engine.dll)"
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
        print("Done: plane limit 65536 -> 131072. Restart SFM.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except PatchError as exc:
        fail(str(exc))
