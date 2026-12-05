# -*- coding: utf-8 -*-
"""
Unified patch-step runner (v4.0).

Every stepXX script shares one safe cycle:
  check file -> verify error string -> plan replacements ->
  backup to <dir>\\backups\\ -> apply -> assert PE size unchanged.

The PATCH_STEPS registry is used by the CLI scripts, setup.py and the GUI:
each step is defined exactly once here (id, target, signatures, error string).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from .apply_patches import apply_planned_patches, plan_signature_patches
from .binary_patch import (
    PatchError,
    apply_replacements,
    can_expand_into_padding,
    ensure_backup,
    ensure_file_exists,
    find_all,
    log as _default_log,
    read_all,
    restore_backup,
    write_all,
)
from .patch_defs import (
    EDICT_PATCHES,
    FCVAR_PATCHES,
    HUNK_PATCHES,
    KEYVALUE_STRING_PATCHES,
    MAP_BRUSH_PATCHES,
    MAP_PLANE_PATCHES,
    RBTREE_PATCHES,
    SHADOWED_LIGHTS_PATCHES,
    shadowed_lights_patches,
)

# --- Step 1 (DXVK): constants from step01_dxvk_loadlibrary.py -----------------

DXVK_OLD_STRING = bytes.fromhex("64 33 64 39 2E 64 6C 6C")           # b"d3d9.dll"
DXVK_NEW_STRING = bytes.fromhex("64 33 64 39 5F 76 6C 6B 2E 64 6C 6C")  # b"d3d9_vlk.dll"
DXVK_PRIMARY_DLL = "shaderapidx9.dll"
DXVK_LEGACY_DLL = "materialsystem.dll"


@dataclass(frozen=True)
class PatchStep:
    """One patching step definition."""

    step_id: str
    title: str
    target: str                       # file name inside bin\\ (or bin\\<subdir>)
    patches: Optional[list] = None    # list[SignaturePatch]; None — special step
    error_string: Optional[bytes] = None
    default_on: bool = True           # part of «Apply all»
    experimental: bool = False
    # subdirectory of bin\\ the target lives in ("" = bin\\ itself).
    # Backups go to <dir>\\backups\\ automatically.
    subdir: str = ""
    # for the DXVK string step (old->new with zero-padding expansion)
    string_old: Optional[bytes] = None
    string_new: Optional[bytes] = None
    extra_targets: tuple = ()         # additional DLLs (DXVK step only)


PATCH_STEPS: List[PatchStep] = [
    PatchStep(
        step_id="dxvk_loadlibrary",
        title="DXVK: d3d9.dll -> d3d9_vlk.dll (LoadLibrary)",
        target=DXVK_PRIMARY_DLL,
        error_string=None,
        default_on=True,
        string_old=DXVK_OLD_STRING,
        string_new=DXVK_NEW_STRING,
        extra_targets=(DXVK_LEGACY_DLL,),
    ),
    PatchStep(
        step_id="hunk_overflow",
        title="Hunk overflow: 512 MB -> 2 GB",
        target="engine.dll",
        patches=HUNK_PATCHES,
        error_string=b"Engine hunk overflow!",
    ),
    PatchStep(
        step_id="rbtree_overflow",
        title="CUtlRBTree overflow: 16-bit index mask off",
        target="engine.dll",
        patches=RBTREE_PATCHES,
        error_string=b"CUtlRBTree overflow!",
    ),
    PatchStep(
        step_id="fcv_flags",
        title="FCVAR_CHEAT access bypass",
        target="engine.dll",
        patches=FCVAR_PATCHES,
        error_string=None,
    ),
    PatchStep(
        step_id="keyvalue_string_space",
        title="KeyValues string space: grow cap removed (vstdlib.dll)",
        target="vstdlib.dll",
        patches=KEYVALUE_STRING_PATCHES,
        error_string=b"Out of keyvalue string space",
    ),
    PatchStep(
        step_id="map_brush_limit",
        title="Map brushes: 8192 -> 16384",
        target="engine.dll",
        patches=MAP_BRUSH_PATCHES,
        error_string=b"Map has too many brushes",
    ),
    PatchStep(
        step_id="map_plane_limit",
        title="Map planes: 65536 -> 131072",
        target="engine.dll",
        patches=MAP_PLANE_PATCHES,
        error_string=b"Map has too many planes",
    ),
    PatchStep(
        step_id="edict_limit",
        title="Max edicts: 2048 -> 4096 (experimental)",
        target="engine.dll",
        patches=EDICT_PATCHES,
        error_string=b"ED_Alloc: no free edicts",
        default_on=False,
        experimental=True,
    ),
    PatchStep(
        step_id="shadowed_lights",
        title="Shadowed lights limit: 8 -> configurable (ifm.dll)",
        target="ifm.dll",
        subdir="tools",
        patches=SHADOWED_LIGHTS_PATCHES,
        error_string=None,
        default_on=False,
    ),
]


def step_target_dir(step: PatchStep, bin_dir: str) -> str:
    return os.path.join(bin_dir, step.subdir) if step.subdir else bin_dir


def shadowed_lights_step(limit: int) -> PatchStep:
    """shadowed_lights step bound to a specific limit value."""
    step = get_step("shadowed_lights")
    return PatchStep(
        step_id=step.step_id,
        title=f"Shadowed lights limit: 8 -> {limit} (ifm.dll)",
        target=step.target,
        subdir=step.subdir,
        patches=shadowed_lights_patches(limit),
        default_on=False,
    )


def get_step(step_id: str) -> PatchStep:
    for s in PATCH_STEPS:
        if s.step_id == step_id:
            return s
    raise KeyError(f"Unknown patch step: {step_id}")


@dataclass
class StepResult:
    step_id: str = ""
    title: str = ""
    status: str = "skipped"   # applied | already | planned | skipped | error | restored
    applied: int = 0          # число замен
    message: str = ""
    details: List[str] = field(default_factory=list)


def _check_error_string(
    data: bytes, step: PatchStep, log: Callable[[str], None]
) -> bool:
    """
    Missing error string -> different file version. Warns but still tries
    the signatures (returns True).
    """
    if step.error_string and step.error_string not in data:
        log(
            f"  WARNING: {step.error_string.decode(errors='replace')!r} not found "
            f"in {step.target} — wrong build? Trying signatures anyway."
        )
    return True


def _plan_string_step(data: bytes, step: PatchStep, log: Callable[[str], None]):
    """DXVK step planning: string replacement expanded into zero padding."""
    old, new = step.string_old, step.string_new
    assert old is not None and new is not None
    planned = []
    for offset in find_all(data, old):
        if data[offset : offset + len(new)] == new:
            log(f"  [skip] 0x{offset:X}: already patched")
            continue
        if not can_expand_into_padding(data, offset, len(old), len(new)):
            log(
                f"  [skip] 0x{offset:X}: not enough zero padding "
                f"(cannot expand safely)"
            )
            continue
        planned.append((offset, old, new))
    return planned


def run_step(
    step_id: str,
    bin_dir: str,
    dry_run: bool = False,
    log: Optional[Callable[[str], None]] = None,
) -> StepResult:
    """
    Run one step. Never raises: any error becomes StepResult(status="error").
    File size after write is verified (PE must not change).
    """
    return run_step_obj(get_step(step_id), bin_dir, dry_run=dry_run, log=log)


def run_step_obj(
    step: PatchStep,
    bin_dir: str,
    dry_run: bool = False,
    log: Optional[Callable[[str], None]] = None,
) -> StepResult:
    """Run a step object directly (e.g. limit-bound shadowed_lights step)."""
    log = log or _default_log
    res = StepResult(step_id=step.step_id, title=step.title)

    targets = [step.target, *step.extra_targets]
    # DXVK: primary target first, extra (materialsystem) is optional
    target_dir = step_target_dir(step, bin_dir)
    for name in targets:
        path = os.path.join(target_dir, name)
        if not os.path.isfile(path):
            log(f"  SKIP: {name} not found")
            continue
        try:
            applied = _run_step_on_file(step, path, dry_run, log, res)
        except PatchError as exc:
            res.status = "error"
            res.message = str(exc)
            log(f"  ERROR: {exc}")
            return res
        except Exception as exc:  # unexpected error — file untouched before write
            res.status = "error"
            res.message = f"{type(exc).__name__}: {exc}"
            log(f"  ERROR: {res.message}")
            return res
        res.applied += applied
        if res.status not in ("error", "applied"):
            res.status = "applied" if applied else res.status

    if res.applied == 0 and res.status == "skipped":
        res.message = "nothing to patch (missing files or already applied)"
    elif dry_run and res.applied:
        res.status = "planned"
        res.message = f"{res.applied} replacement(s) planned (dry-run)"
    elif res.applied:
        res.message = f"{res.applied} replacement(s) applied"
    return res


def _run_step_on_file(
    step: PatchStep,
    path: str,
    dry_run: bool,
    log: Callable[[str], None],
    res: StepResult,
) -> int:
    ensure_file_exists(path)
    data = read_all(path)
    _check_error_string(data, step, log)

    if step.patches is None:
        planned = _plan_string_step(data, step, log)
        triples = [(off, old, new) for off, old, new in planned]
    else:
        planned = plan_signature_patches(data, step.patches)
        triples = [(off, old, new) for off, old, new, _ in planned]

    if not planned:
        log(f"  {os.path.basename(path)}: no changes (already applied?)")
        return 0

    for item in planned:
        off = item[0]
        pid = item[3] if len(item) > 3 else "string"
        res.details.append(f"{os.path.basename(path)}: 0x{off:08X} [{pid}]")
        log(f"  [{pid}] 0x{off:08X}")

    if dry_run:
        return len(planned)

    ensure_backup(path)
    buf = bytearray(data)
    original_size = len(buf)
    if step.patches is None:
        apply_replacements(buf, triples)
    else:
        apply_planned_patches(buf, planned)
    write_all(path, bytes(buf))

    new_size = os.path.getsize(path)
    if new_size != original_size:
        raise PatchError(
            f"{os.path.basename(path)} size changed ({original_size} -> {new_size}) — "
            f"restore from bin\\backups\\"
        )
    log(f"  {os.path.basename(path)}: applied {len(planned)}")
    return len(planned)


def restore_step(step_id: str, bin_dir: str) -> StepResult:
    """Roll back one step from its adjacent backups\\ folder."""
    return restore_step_obj(get_step(step_id), bin_dir)


def restore_step_obj(step: PatchStep, bin_dir: str) -> StepResult:
    res = StepResult(step_id=step.step_id, title=step.title)
    target_dir = step_target_dir(step, bin_dir)
    for name in [step.target, *step.extra_targets]:
        path = os.path.join(target_dir, name)
        if not os.path.isfile(path):
            continue
        if restore_backup(path):
            res.status = "restored"
            res.applied += 1
            res.details.append(f"restored {name}")
    if res.status != "restored":
        res.message = "no backups found"
    return res


def run_steps(
    steps: List,
    bin_dir: str,
    dry_run: bool = False,
    log: Optional[Callable[[str], None]] = None,
) -> List[StepResult]:
    """Run steps in order; a failing step does not stop the others.

    `steps` accepts step ids or PatchStep objects.
    """
    log = log or _default_log
    results = []
    for item in steps:
        step = item if isinstance(item, PatchStep) else get_step(item)
        log(f"\n>>> {step.step_id}: {step.title}")
        results.append(
            run_step_obj(step, bin_dir, dry_run=dry_run, log=log)
        )
    return results


def default_steps() -> List[str]:
    """Ids of steps included in «Apply all» (non-experimental)."""
    return [s.step_id for s in PATCH_STEPS if s.default_on]
