# -*- coding: utf-8 -*-
"""
ШАГ 4 — доступ к ConVar / ConCommand с флагом FCVAR_CHEAT (engine.dll).

Патч заменяет проверку test dword ptr [esi+0Ch], 4000h на mov eax,1; jmp
(всегда «разрешено»).

Использование:
    py -3 sfm_patcher\\step04_fcv_flags.py [--bin-dir ...]
    py -3 sfm_patcher\\step04_fcv_flags.py --dry-run
    py -3 sfm_patcher\\step04_fcv_flags.py --restore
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

STEP_ID = "fcv_flags"


def main() -> None:
    parser = argparse.ArgumentParser(description="SFM Step 4: FCVAR_CHEAT access")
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
        print(
            "Done. You may still need 'sv_cheats 1' in the console for some commands.",
            flush=True,
        )


if __name__ == "__main__":
    try:
        main()
    except PatchError as exc:
        fail(str(exc))
