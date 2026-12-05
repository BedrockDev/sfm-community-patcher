# -*- coding: utf-8 -*-
"""
sfmptlib — библиотека/SDK пакетов кастомных патчей (формат .sfmptex).

Публичный API (см. sfmptlib.core и sfmptlib.builder):

    PatchBuilder(...).add_bytes(...).add_ini(...).build(path)
                                     — написать патч кодом
    SfmptexPackage.open(path)        — открыть и провалидировать манифест
    .validate(game_dir)              — список проблем ([] = можно применять)
    .preview(game_dir)               — что будет изменено, без записи
    .apply(game_dir)                 — применить, с бэкапами и журналом
    .uninstall(game_dir)             — откат по журналу
    uninstall_package(game_dir, id)  — откат по id без открытия пакета
    create_package(manifest, base)   — собрать .sfmptex из manifest.json + files/
    validate_manifest_dict(m)        — проверить манифест без упаковки

Формат пакета и правила безопасности описаны в sfmptlib.spec.
"""

from __future__ import annotations

try:
    from .builder import PatchBuilder  # noqa: F401
    from .core import (  # noqa: F401
        ApplyResult,
        PlannedAction,
        PreviewResult,
        SfmptexPackage,
        create_package,
        sha256_file,
        uninstall_package,
        validate_manifest_dict,
    )
    from .spec import (  # noqa: F401
        FORMAT_NAME,
        FORMAT_VERSION,
        ApplyError,
        ManifestError,
        SfmptexError,
    )
except ImportError:  # pragma: no cover - standalone (каталог sfmptlib скопирован отдельно)
    from builder import PatchBuilder  # noqa: F401
    from core import (  # noqa: F401
        ApplyResult,
        PlannedAction,
        PreviewResult,
        SfmptexPackage,
        create_package,
        sha256_file,
        uninstall_package,
        validate_manifest_dict,
    )
    from spec import (  # noqa: F401
        FORMAT_NAME,
        FORMAT_VERSION,
        ApplyError,
        ManifestError,
        SfmptexError,
    )

__all__ = [
    "SfmptexPackage", "ApplyResult", "PreviewResult", "PlannedAction",
    "PatchBuilder", "SfmptexError", "ApplyError", "ManifestError",
    "uninstall_package", "create_package", "validate_manifest_dict",
    "sha256_file", "FORMAT_NAME", "FORMAT_VERSION",
]
