# -*- coding: utf-8 -*-
"""
Unified setup process: detect SFM -> download deps -> install -> configure -> patch.
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import performance
from .downloader import download_dxvk, download_reshade
from .reshade_installer import install_reshade
from .sfm_detector import detect_sfm_game_dir, validate_game_dir

_SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from lib.binary_patch import (
    PatchError,
    log as _log,
    resolve_bin_dir,
)
from lib.step_runner import PATCH_STEPS, default_steps, run_steps, shadowed_lights_step
from configure_reshade_dxvk import configure_reshade_ini, DXVK_PROXY_DLL


@dataclass
class SetupConfig:
    game_dir: str = ""
    install_dxvk: bool = True
    install_reshade: bool = True
    # Separate option for the ReShade -> DXVK [PROXY] chain in ReShade.ini.
    configure_proxy: bool = True
    # shaderapidx9.dll patch (d3d9.dll -> d3d9_vlk.dll). Only needed when
    # ReShade is not used; redundant with a working proxy.
    patch_dxvk_loadlibrary: bool = False
    apply_hunk: bool = True
    apply_rbtree: bool = True
    apply_fcvar: bool = True
    apply_keyvalues: bool = True
    apply_brushes: bool = True
    apply_planes: bool = True
    apply_edicts: bool = False
    # ifm.dll shadowed-lights limit (opt-in; 9..127, default 70).
    apply_shadowed_lights: bool = False
    shadowed_lights_limit: int = 70
    # Performance preset: usermod/cfg files only, fully reversible.
    apply_performance: bool = False
    dry_run: bool = False


@dataclass
class SetupResult:
    success: bool = False
    sfm_path: str = ""
    dxvk_installed: bool = False
    reshade_installed: bool = False
    performance_applied: bool = False
    patches_applied: int = 0
    errors: list[str] = field(default_factory=list)


# Files without which patches cannot possibly apply
_REQUIRED_BIN_FILES = ("engine.dll", "vstdlib.dll", "shaderapidx9.dll")
_WARN_BIN_FILES = ("dmxedit.exe",)  # needed for the ReShade installer


def _is_pe_file(path: str, min_size: int = 1_000_000) -> bool:
    """Existing file, not a stub/text: starts with MZ and is large enough."""
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < min_size:
            return False
        with open(path, "rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def validate_environment(game_dir: str, log: Callable[[str], None]) -> list[str]:
    """
    Pre-flight before any downloads or patches.
    Returns a list of problems; empty means the environment is usable.
    """
    problems: list[str] = []
    bin_dir = os.path.join(game_dir, "bin")

    if not os.path.isdir(bin_dir):
        problems.append(f"bin folder missing: {bin_dir}")
        return problems

    for name in _REQUIRED_BIN_FILES:
        p = os.path.join(bin_dir, name)
        if not os.path.isfile(p):
            problems.append(f"required file missing: bin\\{name}")

    for name in _WARN_BIN_FILES:
        p = os.path.join(bin_dir, name)
        if not os.path.isfile(p):
            log(f"WARNING: {name} not found — ReShade install may need manual setup")

    # files must not be locked by another program (is SFM running?)
    for name in _REQUIRED_BIN_FILES:
        p = os.path.join(bin_dir, name)
        if os.path.isfile(p):
            try:
                with open(p, "r+b"):
                    pass
            except PermissionError:
                problems.append(
                    f"bin\\{name} is locked — close Source Filmmaker and retry"
                )

    return problems


def _restore_backup_dir(base_dir: str, log: Callable[[str], None]) -> int:
    """Copy base_dir\\backups\\* files back into base_dir (skips subfolders
    such as the sfmptlib community journal)."""
    backups_dir = os.path.join(base_dir, "backups")
    if not os.path.isdir(backups_dir):
        return 0
    restored = 0
    for name in sorted(os.listdir(backups_dir)):
        src = os.path.join(backups_dir, name)
        dst = os.path.join(base_dir, name)
        if not os.path.isfile(src):
            continue
        shutil.copy2(src, dst)
        restored += 1
        log(f"Restored: {os.path.relpath(dst, os.path.dirname(base_dir))}")
    return restored


def restore_backups(game_dir: str,
                    log: Callable[[str], None] = print) -> int:
    """Restore all DLL backups (bin\\, bin\\tools\\) and remove the
    performance preset. The sfmptlib community journal is not touched."""
    bin_dir = os.path.join(game_dir, "bin")
    restored = _restore_backup_dir(bin_dir, log)
    restored += _restore_backup_dir(os.path.join(bin_dir, "tools"), log)
    try:
        performance.remove_preset(game_dir, log=log)
    except OSError as exc:
        log(f"WARNING: performance preset removal failed: {exc}")
    if restored:
        log(f"Restored {restored} file(s) from backups.")
    else:
        log("No DLL backups found.")
    return restored


def _apply_patch_steps(
    bin_dir: str,
    config: SetupConfig,
    log: Callable[[str], None],
    *,
    patch_dxvk_loadlibrary: bool = False,
) -> tuple[int, list[str]]:
    """Apply the selected steps through the shared step_runner registry.

    Returns (replacement count / planned step count, error list).
    Step errors are never lost: they end up in SetupResult.errors.
    """
    step_flags = {
        # the DXVK step only runs when explicitly enabled and the DLL exists
        "dxvk_loadlibrary": patch_dxvk_loadlibrary,
        "hunk_overflow": config.apply_hunk,
        "rbtree_overflow": config.apply_rbtree,
        "fcv_flags": config.apply_fcvar,
        "keyvalue_string_space": config.apply_keyvalues,
        "map_brush_limit": config.apply_brushes,
        "map_plane_limit": config.apply_planes,
        "edict_limit": config.apply_edicts,
    }
    steps: list = [sid for sid in default_steps() if step_flags.get(sid, False)]
    if config.apply_edicts and "edict_limit" not in steps:
        steps.append("edict_limit")
    if config.apply_shadowed_lights:
        try:
            steps.append(shadowed_lights_step(config.shadowed_lights_limit))
        except ValueError as exc:
            return 0, [f"shadowed_lights: {exc}"]

    results = run_steps(steps, bin_dir, dry_run=config.dry_run, log=log)
    applied = 0
    ok_steps = 0
    errors: list[str] = []
    for r in results:
        if r.status == "error":
            errors.append(f"{r.step_id}: {r.message}")
            log(f"ERROR: {r.step_id} failed: {r.message}")
        elif r.status == "planned":
            ok_steps += 1
        elif r.applied > 0 or r.status == "applied":
            ok_steps += 1
        applied += r.applied
    return (ok_steps if config.dry_run else applied), errors


def run_setup(
    config: SetupConfig,
    log_cb: Optional[Callable[[str], None]] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> SetupResult:
    result = SetupResult()

    def log(msg: str) -> None:
        if log_cb:
            log_cb(msg)
        else:
            print(msg, flush=True)

    # Step 1: Find SFM
    log("=== Step 1: Finding Source Filmmaker ===")
    game_dir = config.game_dir
    if not game_dir:
        game_dir = detect_sfm_game_dir() or ""
    if game_dir:
        valid, msg = validate_game_dir(game_dir)
        if valid:
            log(f"Found SFM: {game_dir}")
            result.sfm_path = game_dir
        else:
            log(f"ERROR: {msg}")
            result.errors.append(msg)
            return result
    else:
        log("ERROR: Could not find Source Filmmaker installation.")
        result.errors.append("SFM not found")
        return result

    bin_dir = os.path.join(game_dir, "bin")

    # Pre-flight validation before any download or patching
    problems = validate_environment(game_dir, log)
    if problems:
        log("Environment validation failed:")
        for p in problems:
            log(f"  - {p}")
        result.errors.extend(problems)
        return result

    # Step 2: Download DXVK
    if config.install_dxvk:
        log("\n=== Step 2: DXVK (Vulkan) ===")
        try:
            dxvk_path = os.path.join(bin_dir, DXVK_PROXY_DLL)
            if _is_pe_file(dxvk_path):
                log(f"DXVK already installed: {dxvk_path}")
                result.dxvk_installed = True
            else:
                if os.path.isfile(dxvk_path):
                    log("Existing d3d9_vlk.dll looks broken — re-downloading")
                log("Downloading DXVK x32...")
                download_dxvk(bin_dir, progress_cb)
                if not _is_pe_file(dxvk_path):
                    raise RuntimeError("downloaded d3d9_vlk.dll is not a valid PE file")
                log(f"Installed: {dxvk_path}")
                result.dxvk_installed = True
        except Exception as e:
            msg = f"DXVK download failed: {e}"
            log(f"WARNING: {msg}")
            result.errors.append(msg)

    # Step 3: Download & install ReShade
    if config.install_reshade:
        log("\n=== Step 3: ReShade (Post-processing) ===")
        try:
            d3d9_path = os.path.join(bin_dir, "d3d9.dll")
            if _is_pe_file(d3d9_path, 3_000_000):
                log(f"ReShade already installed: {d3d9_path}")
                result.reshade_installed = True
            else:
                log("Downloading ReShade...")
                cache_dir = os.path.join(os.path.dirname(bin_dir), ".patcher_cache")
                os.makedirs(cache_dir, exist_ok=True)
                setup_path = download_reshade(cache_dir, progress_cb)
                log("Installing ReShade to dmxedit.exe (D3D9, 32-bit)...")

                dmxedit = os.path.join(bin_dir, "dmxedit.exe")
                if not os.path.isfile(dmxedit):
                    log("WARNING: dmxedit.exe not found, trying sfm.exe...")
                    dmxedit = os.path.join(os.path.dirname(bin_dir), "sfm.exe")

                success = install_reshade(setup_path, dmxedit, "d3d9", log_cb)
                if success:
                    log("ReShade installed successfully")
                    result.reshade_installed = True
                else:
                    log("WARNING: ReShade installation may have failed")
                    result.errors.append("ReShade install failed")
        except Exception as e:
            msg = f"ReShade setup failed: {e}"
            log(f"WARNING: {msg}")
            result.errors.append(msg)

    # Step 4: Configure ReShade proxy (separate option, not a DXVK side effect)
    dxvk_present = result.dxvk_installed or _is_pe_file(
        os.path.join(bin_dir, DXVK_PROXY_DLL)
    )
    has_reshade = _is_pe_file(os.path.join(bin_dir, "d3d9.dll"), 3_000_000)
    if not config.configure_proxy:
        log("\n=== Step 4: ReShade proxy skipped (disabled) ===")
    elif not dxvk_present:
        log("\n=== Step 4: ReShade proxy skipped (DXVK not installed) ===")
    elif not has_reshade:
        log("\n=== Step 4: ReShade proxy skipped (ReShade not installed) ===")
    else:
        log("\n=== Step 4: Configure ReShade proxy chain ===")
        try:
            reshade_ini = os.path.join(bin_dir, "ReShade.ini")
            game_ini = os.path.join(os.path.dirname(bin_dir), "ReShade.ini")

            configure_reshade_ini(reshade_ini, DXVK_PROXY_DLL, config.dry_run)
            if os.path.isfile(game_ini):
                configure_reshade_ini(game_ini, DXVK_PROXY_DLL, config.dry_run)
        except Exception as e:
            msg = f"Proxy config failed: {e}"
            log(f"WARNING: {msg}")
            result.errors.append(msg)

    # Step 5: Apply engine patches
    log("\n=== Step 5: Engine patches ===")
    try:
        result.patches_applied, step_errors = _apply_patch_steps(
            bin_dir,
            config,
            log,
            patch_dxvk_loadlibrary=(
                config.patch_dxvk_loadlibrary and dxvk_present
            ),
        )
        result.errors.extend(step_errors)
    except Exception as e:
        msg = f"Patching failed: {e}"
        log(f"ERROR: {msg}")
        result.errors.append(msg)

    # Step 6: Performance preset (cfg files only, reversible)
    if config.apply_performance:
        log("\n=== Step 6: Performance preset ===")
        try:
            performance.apply_preset(game_dir, log=log, dry_run=config.dry_run)
            result.performance_applied = True
        except Exception as e:
            msg = f"Performance preset failed: {e}"
            log(f"WARNING: {msg}")
            result.errors.append(msg)

    # Summary
    log("\n" + "=" * 50)
    log("=== Setup Complete ===")
    log(f"SFM: {result.sfm_path}")
    log(f"DXVK: {'OK' if result.dxvk_installed else 'Skipped'}")
    log(f"ReShade: {'OK' if result.reshade_installed else 'Skipped'}")
    log(f"Performance preset: {'OK' if result.performance_applied else 'Skipped'}")
    log(f"Patches: {result.patches_applied} replacement(s)")
    if result.errors:
        log(f"Errors: {len(result.errors)}")
        for err in result.errors:
            log(f"  - {err}")
    log("=" * 50)

    result.success = not result.errors and (
        config.dry_run
        or result.patches_applied > 0
        or result.dxvk_installed
        or result.reshade_installed
    )
    return result
