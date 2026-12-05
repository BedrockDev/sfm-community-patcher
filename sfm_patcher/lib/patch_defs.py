# -*- coding: utf-8 -*-
"""Signature patch definitions for the current SFM build.

Targets: game/bin/engine.dll, game/bin/vstdlib.dll and
game/bin/tools/ifm.dll (SFM shadowed-lights limit).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class SignaturePatch:
    """Замена байт по уникальной сигнатуре (размер old == new)."""

    patch_id: str
    description: str
    old: bytes
    new: bytes
    max_occurrences: int = 1
    # Если задано — смещение должно лежать в пределах ±window от anchor
    anchor_string: Optional[bytes] = None
    anchor_window: int = 0x8000


# --- Step 2: Hunk overflow ----------------------------------------------------

HUNK_PATCHES: list[SignaturePatch] = [
    SignaturePatch(
        patch_id="hunk_map_cap_512mb_to_2gb",
        description="Map-load hunk cap: cmp eax, 512MB -> 2GB",
        old=bytes.fromhex("3D 00 00 00 20"),
        new=bytes.fromhex("3D 00 00 00 80"),
        max_occurrences=1,
    ),
    SignaturePatch(
        patch_id="hunk_init_defaults",
        description="Initial hunk: push 32MB + mov 48MB -> push 256MB + mov 256MB",
        old=bytes.fromhex("68 00 00 00 02 68 00 00 01 00 BE 00 00 00 03"),
        new=bytes.fromhex("68 00 00 00 10 68 00 00 01 00 BE 00 00 00 10"),
        max_occurrences=1,
    ),
    SignaturePatch(
        patch_id="hunk_low_reserve_40mb_to_256mb",
        description="Minimum hunk reserve: cmp esi, 40MB -> 256MB",
        old=bytes.fromhex("81 FE 00 00 80 02 7F 07 BE"),
        new=bytes.fromhex("81 FE 00 00 00 10 7F 07 BE"),
        max_occurrences=1,
    ),
]

# --- Step 3: CUtlRBTree overflow ----------------------------------------------

RBTREE_PATCHES: list[SignaturePatch] = [
    SignaturePatch(
        patch_id="rbtree_16bit_index_mask",
        description="Clear 16-bit index mask: and ecx, 0xFFFF -> and ecx, 0x7FFFFFFF",
        old=bytes.fromhex("81 E1 FF FF 00 00 66 89 4D FE"),
        new=bytes.fromhex("81 E1 FF FF FF 7F 66 89 4D FE"),
        max_occurrences=64,  # 24+ in engine.dll
    ),
]

# --- Step 9: Shadowed lights limit (bin/tools/ifm.dll) ------------------------
#
# Verified against the current SFM build by scripts/scan_shadowed_lights.py:
# the only xref to the string "Too many shadowed lights! (%d > %d)" is
# preceded by the counted-lights check:
#   83 F8 08    cmp eax, 8          ; shadowed light count vs limit
#   7E 2C       jle   skip_warning
#   6A 08       push  8             ; the limit shown in the warning text
# Both immediates are replaced with the configured limit so the check and the
# message stay consistent. The pattern is unique in ifm.dll (one occurrence).

SHADOWED_LIGHTS_PATTERN = bytes.fromhex("83 F8 08 7E 2C 6A 08")
SHADOWED_LIGHTS_DEFAULT_LIMIT = 70
SHADOWED_LIGHTS_MIN_LIMIT = 9
SHADOWED_LIGHTS_MAX_LIMIT = 127  # cmp imm8 is sign-extended; >127 would flip jle


def shadowed_lights_patches(limit: int = SHADOWED_LIGHTS_DEFAULT_LIMIT) -> list[SignaturePatch]:
    """Signature patches raising the ifm.dll shadowed-lights limit to `limit`."""
    try:
        value = int(limit)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"shadowed lights limit must be an integer: {limit!r}") from exc
    if not SHADOWED_LIGHTS_MIN_LIMIT <= value <= SHADOWED_LIGHTS_MAX_LIMIT:
        raise ValueError(
            f"shadowed lights limit must be in [{SHADOWED_LIGHTS_MIN_LIMIT}, "
            f"{SHADOWED_LIGHTS_MAX_LIMIT}], got {value}"
        )
    imm = bytes([value])
    return [
        SignaturePatch(
            patch_id=f"shadowed_lights_limit_{value}",
            description=f"Shadowed lights limit: 8 -> {value} (ifm.dll)",
            old=SHADOWED_LIGHTS_PATTERN,
            new=(
                b"\x83\xF8" + imm
                + b"\x7E\x2C\x6A" + imm
            ),
            max_occurrences=1,
        ),
    ]


SHADOWED_LIGHTS_PATCHES = shadowed_lights_patches()

# --- Step 4: ConVar / ConCommand flags ----------------------------------------
# --- Step 5: KeyValues string table (vstdlib.dll) ------------------------------

KEYVALUE_STRING_PATCHES: list[SignaturePatch] = [
    SignaturePatch(
        patch_id="kv_string_grow_past_cap",
        description=(
            "Out of keyvalue string space: allow CUtlBuffer grow past hard cap "
            "(ja -> nop in KeyValues string pool)"
        ),
        old=bytes.fromhex("3B 57 08 77 3B"),
        new=bytes.fromhex("3B 57 08 90 90"),
        max_occurrences=1,
    ),
]

# --- Step 6: Map brush limit (engine.dll) -------------------------------------

MAP_BRUSH_PATCHES: list[SignaturePatch] = [
    SignaturePatch(
        patch_id="map_brushes_8k_to_16k",
        description="CMod_LoadBrushes: cmp brush count 8192 → 16384",
        old=bytes.fromhex("81 FE 00 20 00 00 7E 0D"),
        new=bytes.fromhex("81 FE 00 40 00 00 7E 0D"),
        max_occurrences=1,
    ),
]

# --- Step 8: Edict limit (engine.dll, experimental) ---------------------------

EDICT_PATCHES: list[SignaturePatch] = [
    # 4096 — safe: init + side malloc only (no cmp/mov hard-patches)
    SignaturePatch(
        patch_id="max_edicts_init_2k_to_4k",
        description="SV init: max edicts 2048 → 4096 at sv+0x218",
        old=bytes.fromhex("B8 00 08 00 00 89 86 18 02 00 00 A3 18 25 40 10"),
        new=bytes.fromhex("B8 00 10 00 00 89 86 18 02 00 00 A3 18 25 40 10"),
        max_occurrences=1,
    ),
    SignaturePatch(
        patch_id="max_edicts_init_8k_to_4k",
        description="SV init: max edicts 8192 → 4096 (downgrade from failed test)",
        old=bytes.fromhex("B8 00 20 00 00 89 86 18 02 00 00 A3 18 25 40 10"),
        new=bytes.fromhex("B8 00 10 00 00 89 86 18 02 00 00 A3 18 25 40 10"),
        max_occurrences=1,
    ),
    SignaturePatch(
        patch_id="edict_side_table_2k_to_16k",
        description="ED_Alloc helper: side malloc 0x2000 → 0x4000 bytes (4096 slots)",
        old=bytes.fromhex("68 00 20 00 00 6A 00 68 28 5A 66 10"),
        new=bytes.fromhex("68 00 40 00 00 6A 00 68 28 5A 66 10"),
        max_occurrences=1,
    ),
    SignaturePatch(
        patch_id="edict_side_table_8k_to_16k",
        description="ED_Alloc helper: side malloc 0x8000 → 0x4000 (downgrade)",
        old=bytes.fromhex("68 00 80 00 00 6A 00 68 28 5A 66 10"),
        new=bytes.fromhex("68 00 40 00 00 6A 00 68 28 5A 66 10"),
        max_occurrences=1,
    ),
]

# --- Step 7: Map plane limit (engine.dll) -------------------------------------

MAP_PLANE_PATCHES: list[SignaturePatch] = [
    SignaturePatch(
        patch_id="map_planes_cmp_edi_64k_to_128k",
        description="CMod_LoadPlanes: cmp edi, 65536 → 131072 (before Host_Error)",
        old=bytes.fromhex("81 FF 00 00 01 00 7E 0D"),
        new=bytes.fromhex("81 FF 00 00 02 00 7E 0D"),
        max_occurrences=3,
    ),
    SignaturePatch(
        patch_id="map_planes_cmp_eax_64k_to_128k",
        description="CMod_LoadPlanes: cmp eax, 65536 → 131072",
        old=bytes.fromhex("3D 00 00 01 00 7E 0D"),
        new=bytes.fromhex("3D 00 00 02 00 7E 0D"),
        max_occurrences=1,
    ),
]

# --- Step 4: ConVar / ConCommand flags ----------------------------------------

FCVAR_PATCHES: list[SignaturePatch] = [
    SignaturePatch(
        patch_id="fcvar_cheat_access_check",
        description="Bypass FCVAR_CHEAT access check (test [esi+0xC], 0x4000 -> always allowed)",
        old=bytes.fromhex("F7 46 0C 00 40 00 00 74 14"),
        new=bytes.fromhex("B8 01 00 00 00 EB 18 90 90"),
        max_occurrences=1,
    ),
]
