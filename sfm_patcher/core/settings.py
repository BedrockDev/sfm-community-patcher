# -*- coding: utf-8 -*-
"""
Persistent user settings for SFM Community Patcher.

Single JSON file at %APPDATA%\\SFM Community Patcher\\settings.json.
Writes are atomic (tmp + os.replace); the schema is versioned and merged
with defaults so old files never break new versions.

Tests and portable builds can override the directory via
the SFM_PATCHER_CONFIG_DIR environment variable.
"""

from __future__ import annotations

import copy
import json
import os
import tempfile
from typing import Any

APP_DIR_NAME = "SFM Community Patcher"
SCHEMA_VERSION = 1

DEFAULTS: dict[str, Any] = {
    "schema": SCHEMA_VERSION,
    "install": {
        "dxvk": True,
        "reshade": True,
        "proxy": True,
        "patch_dxvk_loadlibrary": False,
        "hunk": True,
        "rbtree": True,
        "fcvar": True,
        "keyvalues": True,
        "brushes": True,
        "planes": True,
        "edicts": False,
        "shadowed_lights": False,
        "shadowed_lights_limit": 70,
        "performance": False,
    },
    "community": {
        "catalog_repo": "BedrockDev/sfm-community-patcher",
        "catalog_ref": "main",
        "allow_unverified": False,
        "allow_unverified_binary": False,
        "require_sha256": True,
        "refresh_hours": 6,
        "extra_repos": [],
        "github_token": None,
    },
}


def settings_dir() -> str:
    override = os.environ.get("SFM_PATCHER_CONFIG_DIR")
    if override:
        return os.path.abspath(override)
    appdata = os.environ.get("APPDATA")
    if appdata:
        return os.path.join(appdata, APP_DIR_NAME)
    return os.path.join(os.path.expanduser("~"), "." + APP_DIR_NAME.replace(" ", "_"))


def settings_path() -> str:
    return os.path.join(settings_dir(), "settings.json")


def cache_dir() -> str:
    """Catalog/package cache: %LOCALAPPDATA%, not roaming."""
    override = os.environ.get("SFM_PATCHER_CACHE_DIR")
    if override:
        return os.path.abspath(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return os.path.join(local, APP_DIR_NAME, "cache")
    return os.path.join(settings_dir(), "cache")


def packages_dir() -> str:
    return os.path.join(cache_dir(), "packages")


def installed_path() -> str:
    return os.path.join(cache_dir(), "installed.json")


def _deep_merge(base: dict, override: dict) -> dict:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_settings() -> dict[str, Any]:
    """Load settings; return defaults on any error."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("settings root must be an object")
    except (OSError, ValueError, json.JSONDecodeError):
        data = {}
    merged = _deep_merge(DEFAULTS, data)
    merged["schema"] = SCHEMA_VERSION
    return merged


def _atomic_write(path: str, text: str) -> None:
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def save_settings(data: dict[str, Any]) -> None:
    merged = _deep_merge(DEFAULTS, data)
    merged["schema"] = SCHEMA_VERSION
    _atomic_write(settings_path(), json.dumps(merged, ensure_ascii=False, indent=2))


def get(path: str, default: Any = None) -> Any:
    """Get a value by dotted path 'install.proxy'."""
    node: Any = load_settings()
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def set_value(path: str, value: Any) -> None:
    """Set a value by dotted path 'install.proxy' and save."""
    data = load_settings()
    node = data
    parts = path.split(".")
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value
    save_settings(data)


def update_section(section: str, values: dict[str, Any]) -> None:
    """Update several keys of one section ('install', 'community')."""
    data = load_settings()
    current = data.get(section)
    if not isinstance(current, dict):
        current = {}
    current.update(values)
    data[section] = current
    save_settings(data)
