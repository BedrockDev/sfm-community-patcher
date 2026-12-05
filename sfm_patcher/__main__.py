# -*- coding: utf-8 -*-
"""
SFM Community Patcher v4.0 — Entry point.

Usage:
    python -m sfm_patcher          # Launch GUI
    python -m sfm_patcher --cli    # CLI mode (for PyInstaller)
"""

from __future__ import annotations

import argparse
import os
import sys

# With `python -m sfm_patcher` sys.path[0] is the repo root, not the package.
# Add the package directory so absolute core/gui/lib imports work both from
# sources and inside the PyInstaller bundle.
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
for _candidate in (_SCRIPT_DIR, os.path.join(_SCRIPT_DIR, "sfm_patcher")):
    if os.path.isdir(_candidate) and _candidate not in sys.path:
        sys.path.insert(0, _candidate)


def main() -> None:
    parser = argparse.ArgumentParser(description="SFM Community Patcher v4.0")
    parser.add_argument("--cli", action="store_true", help="Run in CLI mode")
    parser.add_argument("--bin-dir", default=None,
                        help="Path to the SFM game directory (contains bin/)")
    parser.add_argument("--dry-run", action="store_true", help="Preview only")
    parser.add_argument("--restore", action="store_true", help="Restore from backups")
    parser.add_argument("--install-dxvk", action="store_true", help="Install DXVK")
    parser.add_argument("--install-reshade", action="store_true", help="Install ReShade")
    parser.add_argument("--no-proxy", action="store_true",
                        help="Do not configure the ReShade -> DXVK [PROXY] chain")
    parser.add_argument("--patch-dxvk-loadlibrary", action="store_true",
                        help="Patch shaderapidx9.dll (d3d9.dll -> d3d9_vlk.dll)")
    parser.add_argument("--shadowed-lights", action="store_true",
                        help="Raise the shadowed lights limit in bin/tools/ifm.dll")
    parser.add_argument("--shadowed-limit", type=int, default=70,
                        help="Shadowed lights limit when --shadowed-lights is set "
                             "(9..127, default 70)")
    parser.add_argument("--performance", action="store_true",
                        help="Write the reversible performance preset to usermod/cfg")
    args = parser.parse_args()

    if args.cli:
        from core.sfm_detector import detect_sfm_game_dir, validate_game_dir
        from core.setup import SetupConfig, restore_backups, run_setup

        game_dir = args.bin_dir or ""
        if args.restore:
            game_dir = game_dir or (detect_sfm_game_dir() or "")
            valid, msg = validate_game_dir(game_dir)
            if not valid:
                print(f"ERROR: {msg}", flush=True)
                sys.exit(1)
            restore_backups(game_dir)
            sys.exit(0)

        config = SetupConfig(
            game_dir=game_dir,
            install_dxvk=args.install_dxvk or args.bin_dir is None,
            install_reshade=args.install_reshade or args.bin_dir is None,
            configure_proxy=not args.no_proxy,
            patch_dxvk_loadlibrary=args.patch_dxvk_loadlibrary,
            apply_shadowed_lights=args.shadowed_lights,
            shadowed_lights_limit=args.shadowed_limit,
            apply_performance=args.performance,
            dry_run=args.dry_run,
        )
        result = run_setup(config)
        sys.exit(0 if result.success else 1)
    else:
        from gui.app import App
        app = App()
        app.run()


if __name__ == "__main__":
    main()
