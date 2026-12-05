# -*- coding: utf-8 -*-
"""
PatchBuilder — SDK для написания кастомных патчей .sfmptex.

Пример:

    from sfmptlib import PatchBuilder

    patch = (
        PatchBuilder("com.me.shadow-lights", "Shadowed Lights 64", "1.0.0",
                     author="me", description="8 -> 64 shadowed lights")
        .add_target("game/tf/bin/client.dll")
        .add_bytes("game/tf/bin/client.dll",
                   find="83 F8 08 7E", replace="83 F8 40 7E",
                   patch_id="lights")
        .add_ini("ReShade.ini", "[PROXY]", "ProxyLibrary", "d3d9_vlk.dll")
    )
    patch.validate()
    patch.build("shadow-lights.sfmptex")

Манифест можно получить как dict (`patch.manifest`) и сохранить отдельно
(`patch.write_manifest("manifest.json")`), а затем собрать CLI-командой
`py -3 -m sfmptlib create manifest.json -o patch.sfmptex`.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from typing import Any, Optional

try:  # как пакет и как отдельная библиотека
    from . import spec
    from .core import create_package, validate_manifest_dict
    from .spec import ManifestError, SfmptexError
except ImportError:  # pragma: no cover - standalone
    import spec  # type: ignore
    from core import create_package, validate_manifest_dict  # type: ignore
    from spec import ManifestError, SfmptexError  # type: ignore


def _hex(value: Any) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex(" ")
    return str(value)


class PatchBuilder:
    """Пошаговая сборка манифеста и payload'а кастомного патча."""

    def __init__(
        self,
        patch_id: str,
        name: str,
        version: str,
        *,
        author: str = "",
        description: str = "",
        homepage: str = "",
        min_patcher_version: str = "4.0.0",
        source: str = "custom",
        format_version: int = spec.FORMAT_VERSION,
    ) -> None:
        if not patch_id or not name or not version:
            raise ManifestError("patch_id, name and version are required")
        self._manifest: dict[str, Any] = {
            "format": spec.FORMAT_NAME,
            "format_version": format_version,
            "id": patch_id,
            "name": name,
            "version": version,
            "author": author,
            "homepage": homepage,
            "description": description,
            "min_patcher_version": min_patcher_version,
            "source": source,
            "targets": [],
            "actions": [],
        }
        self._files: dict[str, bytes] = {}
        self._tmp = tempfile.mkdtemp(prefix="sfmptex_builder_")

    # --- метаданные ---

    def add_target(self, file: str, sha256: str = "") -> "PatchBuilder":
        self._manifest["targets"].append({"file": file, "sha256": sha256})
        return self

    def set_meta(self, **values: Any) -> "PatchBuilder":
        allowed = {"name", "version", "author", "description", "homepage",
                   "min_patcher_version", "source"}
        for key, value in values.items():
            if key not in allowed:
                raise ValueError(f"unknown manifest field: {key}")
            self._manifest[key] = value
        return self

    # --- действия ---

    def add_bytes(
        self,
        file: str,
        find: Any,
        replace: Any,
        *,
        max: int = 1,
        patch_id: str = "",
        description: str = "",
    ) -> "PatchBuilder":
        self._manifest["actions"].append({
            "type": "bytes",
            "file": file,
            "find": _hex(find),
            "replace": _hex(replace),
            "max": int(max),
            "id": patch_id,
            "description": description,
        })
        return self

    def add_ini(
        self,
        file: str,
        section: str,
        key: str,
        value: str,
        *,
        patch_id: str = "",
        description: str = "",
    ) -> "PatchBuilder":
        self._manifest["actions"].append({
            "type": "ini",
            "file": file,
            "section": section,
            "key": key,
            "value": str(value),
            "id": patch_id,
            "description": description,
        })
        return self

    def add_file(
        self,
        local_path: str,
        to: str,
        *,
        name: Optional[str] = None,
        patch_id: str = "",
        description: str = "",
    ) -> "PatchBuilder":
        if not os.path.isfile(local_path):
            raise SfmptexError(f"file not found: {local_path}")
        with open(local_path, "rb") as f:
            payload = f.read()
        return self.add_file_bytes(
            payload, to, name=name or os.path.basename(local_path),
            patch_id=patch_id, description=description,
        )

    def add_file_bytes(
        self,
        payload: bytes,
        to: str,
        *,
        name: str,
        patch_id: str = "",
        description: str = "",
    ) -> "PatchBuilder":
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise SfmptexError(f"bad payload file name: {name!r}")
        member = f"{spec.FILES_DIR}/{name}"
        if member in self._files:
            raise SfmptexError(f"duplicate payload file: {name}")
        self._files[member] = bytes(payload)
        self._manifest["actions"].append({
            "type": "file",
            "from": member,
            "to": to,
            "id": patch_id,
            "description": description,
        })
        return self

    # --- манифест и сборка ---

    @property
    def manifest(self) -> dict[str, Any]:
        return copy.deepcopy(self._manifest)

    @property
    def file_count(self) -> int:
        return len(self._files)

    def validate(self) -> None:
        validate_manifest_dict(self._manifest, strict=True)

    def write_manifest(self, path: str) -> str:
        self.validate()
        directory = os.path.dirname(os.path.abspath(path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self._manifest, f, ensure_ascii=False, indent=2)
            f.write("\n")
        return path

    def build(self, out_path: str) -> int:
        """Собрать .sfmptex. Возвращает число упакованных payload-файлов."""
        self.validate()
        staging = os.path.join(self._tmp, "staging")
        files_dir = os.path.join(staging, spec.FILES_DIR)
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(files_dir, exist_ok=True)
        try:
            for member, payload in self._files.items():
                rel = member[len(spec.FILES_DIR) + 1:]
                dst = os.path.join(files_dir, rel.replace("/", os.sep))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(payload)
            manifest_path = os.path.join(staging, spec.MANIFEST_NAME)
            with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(self._manifest, f, ensure_ascii=False, indent=2)
            return create_package(
                json.dumps(self._manifest, ensure_ascii=False),
                staging,
                out_path,
            )
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def close(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def __enter__(self) -> "PatchBuilder":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __del__(self) -> None:  # pragma: no cover - best effort
        try:
            self.close()
        except Exception:
            pass
