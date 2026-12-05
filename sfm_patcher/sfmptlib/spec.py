# -*- coding: utf-8 -*-
"""
.sfmptex — формат пакета патчей сообщества SFM Community Patcher.

Файл .sfmptex — это ZIP-архив:

    manifest.json          — манифест пакета (метаданные + список действий)
    files/...              — произвольные файлы-ресурсы (для actions типа "file")

Манифест:

    {
      "format": "sfmptex",
      "format_version": 1,
      "id": "com.example.my-patch",
      "name": "My Patch",
      "version": "1.0.0",
      "author": "nickname",
      "homepage": "https://...",
      "description": "what it does",
      "min_patcher_version": "4.0.0",
      "targets": [{"file": "bin/engine.dll", "sha256": "..."}],
      "actions": [
        {"type": "bytes", "file": "bin/engine.dll",
         "find": "3D 00 00 00 20", "replace": "3D 00 00 00 80",
         "max": 1, "id": "hunk", "description": "..."},
        {"type": "ini", "file": "ReShade.ini",
         "section": "[PROXY]", "key": "ProxyLibrary", "value": "d3d9_vlk.dll"},
        {"type": "file", "from": "files/autoexec.cfg",
         "to": "platform/cfg/autoexec.cfg"}
      ]
    }

Правила безопасности (проверяются sfmptlib, strict=True по умолчанию):
  * все пути относительные, внутри каталога SFM, без ".." и абсолютных путей;
  * "bytes": len(find) == len(replace) — размер PE-файла не меняется,
    цель — только .dll в bin/, game/, tf/, update/;
  * "ini": только .ini/.cfg/.txt и никогда файлы под bin/;
  * "file": только контентные каталоги (DATA_ROOTS), без .dll/.exe/.bat и т.п.;
  * журналирование: каждое действие пишет бэкап и запись в journal.json
    (журнал сохраняется после каждого действия), uninstall восстанавливает
    состояние на момент установки пакета.
"""

from __future__ import annotations

FORMAT_NAME = "sfmptex"
FORMAT_VERSION = 1

# Ограничения, защищающие от мусорных/опасных пакетов
MAX_MANIFEST_BYTES = 512 * 1024          # manifest.json <= 512 KB
MAX_ACTIONS = 256                        # действий в пакете
MAX_FILE_ACTION_BYTES = 256 * 1024 * 1024  # один копируемый файл <= 256 MB
MAX_TOTAL_FILE_BYTES = 512 * 1024 * 1024   # суммарный payload <= 512 MB
MAX_STRING_VALUE = 4096                  # длина значения в ini-действии
MAX_BYTES_OCCURRENCES = 64               # max вхождений на одно bytes-действие

MANIFEST_NAME = "manifest.json"
FILES_DIR = "files"

# Префиксы, которые разрешено менять bytes/ini-действиям (относительно каталога game)
ALLOWED_ROOTS = ("bin/", "platform/", "game/", "tf/", "update/", "addons/")

# Куда пакету разрешено копировать готовые файлы (действие "file").
# Только данные/контент: никаких DLL/EXE, никаких файлов в корне.
DATA_ROOTS = (
    "addons/",
    "platform/cfg/",
    "materials/",
    "models/",
    "sound/",
    "particles/",
    "resource/",
    "scripts/",
)

# Расширения, которые нельзя записывать действием "file".
BINARY_SUFFIXES = (
    ".exe", ".dll", ".sys", ".drv", ".ocx", ".cpl", ".scr", ".com",
    ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
    ".msi", ".msp", ".lnk", ".pif", ".reg",
)

# ini-действие пишет только текстовые конфиги.
INI_SUFFIXES = (".ini", ".cfg", ".txt")


class SfmptexError(Exception):
    """Базовая ошибка библиотеки sfmptlib."""


class ManifestError(SfmptexError):
    """Манифест отсутствует, повреждён или не прошёл валидацию."""


class ApplyError(SfmptexError):
    """Ошибка применения действия (файл не найден, сигнатура не найдена и т.п.)."""


def parse_hex(text: str) -> bytes:
    """'3D 00 80' / '3D0080' -> b'\\x3d\\x00\\x80'. Пустая строка запрещена."""
    cleaned = "".join(ch for ch in (text or "") if ch not in " ,\t\r\n-")
    if not cleaned:
        raise SfmptexError("empty hex string")
    if len(cleaned) % 2 != 0:
        raise SfmptexError(f"odd hex length: {text!r}")
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise SfmptexError(f"bad hex string: {text!r} ({exc})") from exc


def safe_relpath(path: str) -> str:
    """
    Нормализует путь и проверяет, что он безопасен:
    относительный, без '..' и дисков, с '/'-разделителями.
    Возвращает нормализованный путь ('bin/engine.dll').
    Бросает SfmptexError.
    """
    if not path or not isinstance(path, str):
        raise SfmptexError("empty path")
    p = path.replace("\\", "/").strip().lstrip("/")
    if not p:
        raise SfmptexError("empty path")
    if ":" in p.split("/")[0] and len(p.split("/")[0]) <= 2:
        raise SfmptexError(f"drive letter not allowed: {path!r}")
    if p.startswith("//"):
        raise SfmptexError(f"UNC path not allowed: {path!r}")
    parts = []
    for part in p.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise SfmptexError(f"'..' not allowed: {path!r}")
        parts.append(part)
    if not parts:
        raise SfmptexError("empty path")
    return "/".join(parts)


def inside_game_dir(abs_path: str, game_dir: str) -> bool:
    """Проверка, что abs_path находится внутри каталога game_dir."""
    try:
        ap = os.path.realpath(abs_path)
        gd = os.path.realpath(game_dir)
    except Exception:
        return False
    return ap == gd or ap.startswith(gd.rstrip("\\/") + os.sep)


import os  # noqa: E402  (используется inside_game_dir; импорт внизу для читаемости докстринга)
