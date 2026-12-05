# -*- coding: utf-8 -*-
"""
sfmptlib CLI:

    py -3 -m sfmptlib info my_patch.sfmptex
    py -3 -m sfmptlib validate my_patch.sfmptex --game-dir <SFM/game>
    py -3 -m sfmptlib apply   my_patch.sfmptex --game-dir <SFM/game>
    py -3 -m sfmptlib uninstall com.example.my-patch --game-dir <SFM/game>
    py -3 -m sfmptlib create manifest.json -o my_patch.sfmptex

Работает и как отдельная библиотека: скопируйте папку sfmptlib куда угодно
или запустите `py -3 sfm_patcher\\sfmptlib\\__main__.py ...`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys


def _load_core():
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        from . import core  # type: ignore
        return core
    except ImportError:
        import core  # type: ignore
        return core


def main(argv=None) -> int:
    core = _load_core()
    parser = argparse.ArgumentParser(
        prog="sfmptlib", description="sfmptlib — .sfmptex package tool"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="show package metadata")
    p_info.add_argument("package")

    p_val = sub.add_parser("validate", help="check package against an SFM install")
    p_val.add_argument("package")
    p_val.add_argument("--game-dir", required=True)

    p_app = sub.add_parser("apply", help="apply package to an SFM install")
    p_app.add_argument("package")
    p_app.add_argument("--game-dir", required=True)
    p_app.add_argument("--dry-run", action="store_true")

    p_un = sub.add_parser("uninstall", help="undo a package by its id")
    p_un.add_argument("package_id")
    p_un.add_argument("--game-dir", required=True)

    p_create = sub.add_parser("create", help="build .sfmptex from manifest + files/")
    p_create.add_argument("manifest_json")
    p_create.add_argument("-o", "--output", required=True)

    p_vm = sub.add_parser(
        "validate-manifest", help="validate manifest.json without building a package"
    )
    p_vm.add_argument("manifest_json")
    p_vm.add_argument("--no-strict", action="store_true",
                      help="allow legacy paths/executable targets")

    args = parser.parse_args(argv)

    if args.cmd == "validate-manifest":
        try:
            with open(args.manifest_json, encoding="utf-8-sig") as f:
                manifest = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            print(f"INVALID: cannot read manifest: {exc}")
            return 1
        try:
            core.validate_manifest_dict(manifest, strict=not args.no_strict)
        except core.SfmptexError as exc:
            print(f"INVALID: {exc}")
            return 1
        print("OK: manifest is valid.")
        return 0

    if args.cmd == "info":
        with core.SfmptexPackage.open(args.package) as pkg:
            print(f"id:      {pkg.package_id}")
            print(f"name:    {pkg.name} v{pkg.version}")
            print(f"author:  {pkg.author}")
            # source — подсказка автора, а НЕ уровень доверия; trust считает каталог.
            print(f"source:  {pkg.manifest.get('source', 'custom')} (hint only)")
            if pkg.description:
                print(f"desc:    {pkg.description}")
            print(f"actions: {len(pkg.actions)}")
            for act in pkg.actions:
                label = act.patch_id or f"#{act.index}"
                if act.type == "bytes":
                    print(
                        f"  [{label}] bytes {act.file} "
                        f"{act.find.hex(' ')} -> {act.replace.hex(' ')} (max {act.max_occurrences})"
                    )
                elif act.type == "ini":
                    print(f"  [{label}] ini {act.file} {act.section} {act.key}={act.value}")
                elif act.type == "file":
                    print(f"  [{label}] file {act.src} -> {act.dst}")
        return 0

    if args.cmd == "validate":
        with core.SfmptexPackage.open(args.package) as pkg:
            problems = pkg.validate(args.game_dir)
        if problems:
            print("Problems found:")
            for p in problems:
                print("  - " + p)
            return 1
        print("OK: package can be applied.")
        return 0

    if args.cmd == "apply":
        if args.dry_run:
            with core.SfmptexPackage.open(args.package) as pkg:
                problems = pkg.validate(args.game_dir)
                if problems:
                    print("Problems found:")
                    for p in problems:
                        print("  - " + p)
                    return 1
                print("Dry run OK: would apply", len(pkg.actions), "action(s).")
            return 0
        with core.SfmptexPackage.open(args.package) as pkg:
            result = pkg.apply(args.game_dir)
        if result.errors:
            print("Completed with errors:")
            for e in result.errors:
                print("  - " + e)
            return 1
        print(f"Applied {result.applied} action(s). Success.")
        return 0

    if args.cmd == "uninstall":
        result = core.uninstall_package(args.game_dir, args.package_id)
        if result.errors:
            print("Completed with errors:")
            for e in result.errors:
                print("  - " + e)
            return 1
        print(f"Uninstalled ({result.applied} entries reverted).")
        return 0

    if args.cmd == "create":
        with open(args.manifest_json, encoding="utf-8") as f:
            manifest_text = f.read()
        base = os.path.dirname(os.path.abspath(args.manifest_json))
        count = core.create_package(manifest_text, base, args.output)
        print(f"Created {args.output} with {count} file member(s).")
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
