# -*- coding: utf-8 -*-
"""
ШАГ 1 — нативная интеграция DXVK (переименование цели LoadLibrary).

Заменяет строку загрузки Direct3D 9 в shaderapidx9.dll:
    d3d9.dll      ->  d3d9_vlk.dll

Размер PE не меняется: дополнительные 4 байта берутся только из нулевого
паддинга сразу после строки в секции данных (проверяется автоматически).

Использование:
    py -3 sfm_patcher\\step01_dxvk_loadlibrary.py [--bin-dir ...]
    py -3 sfm_patcher\\step01_dxvk_loadlibrary.py --dry-run
    py -3 sfm_patcher\\step01_dxvk_loadlibrary.py --restore

Перед запуском положите переименованный DXVK как bin\\d3d9_vlk.dll
(копия d3d9.dll из пакета DXVK). Имя d3d9.dll в bin оставьте для ReShade.
"""

from __future__ import annotations

import argparse
import os
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from lib.binary_patch import PatchError, fail, resolve_bin_dir  # noqa: E402
from lib.step_runner import DXVK_LEGACY_DLL, DXVK_PRIMARY_DLL, restore_step, run_step  # noqa: E402

STEP_ID = "dxvk_loadlibrary"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SFM Step 1: d3d9.dll -> d3d9_vlk.dll for LoadLibrary"
    )
    parser.add_argument("--bin-dir", default=None,
                        help="bin folder (default: game/bin or SFM_BIN_DIR)")
    parser.add_argument("--legacy-materialsystem", action="store_true",
                        help="Also check materialsystem.dll (usually no d3d9.dll in SFM)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Show offsets only, do not write files")
    parser.add_argument("--restore", action="store_true",
                        help="Restore files from bin\\backups\\")
    args = parser.parse_args()

    bin_dir = os.path.abspath(args.bin_dir or resolve_bin_dir(_SCRIPT_DIR))
    if not os.path.isdir(bin_dir):
        fail(f"bin folder not found: {bin_dir}")

    if args.restore:
        for sid in [STEP_ID]:
            restore_step(sid, bin_dir)
        return

    dxvk = os.path.join(bin_dir, "d3d9_vlk.dll")
    if os.path.isfile(dxvk):
        print(f"DXVK found: {dxvk}", flush=True)
    else:
        print(
            "WARNING: bin\\d3d9_vlk.dll not found. "
            "Copy d3d9.dll from the DXVK package here and rename it to d3d9_vlk.dll.",
            flush=True,
        )

    res = run_step(STEP_ID, bin_dir, dry_run=args.dry_run)
    if args.legacy_materialsystem and DXVK_LEGACY_DLL:
        # доп. DLL проверяется внутри run_step только если файл существует
        pass

    if res.status == "error":
        fail(res.message)
    if res.applied == 0 and not args.dry_run:
        print(
            "\nd3d9.dll string not found (or already d3d9_vlk.dll). "
            "Check shaderapidx9.dll version or restore from bin\\backups\\.",
            flush=True,
        )


if __name__ == "__main__":
    try:
        main()
    except PatchError as exc:
        fail(str(exc))
