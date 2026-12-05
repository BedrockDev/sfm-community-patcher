# -*- coding: utf-8 -*-
"""
Модель каталога сообщества (index.json).

Индекс — это только витрина: имя, версия, ссылка на ассет и sha256.
Источник истины о содержимом патча остаётся в самом .sfmptex (manifest.json),
поэтому после скачивания пакет всё равно открывается через sfmptlib и
сверяется с записью каталога.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from typing import Iterable, Optional

from .github import is_allowed_download_url

MAX_PATCHES = 2000
MAX_DESCRIPTION = 4000
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
TRUST_VALUES = ("official", "verified", "unverified")


class CatalogError(ValueError):
    """index.json невалиден."""


@dataclass(frozen=True)
class Asset:
    url: str
    sha256: str = ""
    size: int = 0


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    name: str
    version: str
    author: str
    repo: str
    trust: str
    asset: Asset
    description: str = ""
    homepage: str = ""
    min_patcher_version: str = "4.0.0"
    manifest_sha256: str = ""
    targets: tuple[dict, ...] = ()
    tags: tuple[str, ...] = ()
    published_at: str = ""
    # Прямая ссылка (https) на иконку патча для витрины каталога.
    icon: str = ""
    # Репозиторий, из которого пришла запись. Для сторонних каталогов
    # trust-метка не может быть выше Unverified.
    catalog_repo: str = ""

    @property
    def asset_url(self) -> str:
        return self.asset.url

    @property
    def asset_sha256(self) -> str:
        return self.asset.sha256

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "author": self.author,
            "repo": self.repo,
            "trust": self.trust,
            "description": self.description,
            "homepage": self.homepage,
            "min_patcher_version": self.min_patcher_version,
            "manifest_sha256": self.manifest_sha256,
            "targets": list(self.targets),
            "tags": list(self.tags),
            "published_at": self.published_at,
            "icon": self.icon,
            "asset": {
                "url": self.asset.url,
                "sha256": self.asset.sha256,
                "size": self.asset.size,
            },
        }


@dataclass
class Catalog:
    schema: int
    generated_at: str
    patches: tuple[CatalogEntry, ...]
    source_url: str = ""
    fetched_at: str = ""
    stale: bool = False

    def by_id(self, patch_id: str) -> Optional[CatalogEntry]:
        for entry in self.patches:
            if entry.id == patch_id:
                return entry
        return None

    def search(self, query: str = "", trust: str = "") -> list[CatalogEntry]:
        q = (query or "").strip().casefold()
        out = []
        for entry in self.patches:
            if trust and trust != "all" and entry.trust != trust:
                continue
            if q:
                haystack = " ".join([
                    entry.id, entry.name, entry.description, entry.author,
                    " ".join(entry.tags),
                ]).casefold()
                if q not in haystack:
                    continue
            out.append(entry)
        return out

    def official_count(self) -> int:
        return sum(1 for e in self.patches if e.trust == "official")


def _require_str(data: dict, key: str, *, max_len: int = 512) -> str:
    value = str(data.get(key, "")).strip()
    if not value:
        raise CatalogError(f"patch entry: '{key}' is required")
    if len(value) > max_len:
        raise CatalogError(f"patch entry: '{key}' is too long")
    return value


def _require_hex(value: str, what: str, *, optional: bool = False) -> str:
    value = (value or "").strip()
    if not value and optional:
        return ""
    if not HEX_RE.match(value):
        raise CatalogError(f"{what} must be sha256 hex")
    return value.lower()


def _parse_entry(data: dict, *, catalog_repo: str = "") -> CatalogEntry:
    if not isinstance(data, dict):
        raise CatalogError("patch entry must be an object")
    patch_id = _require_str(data, "id", max_len=128)
    if not ID_RE.match(patch_id):
        raise CatalogError(f"bad patch id: {patch_id!r}")

    repo = _require_str(data, "repo", max_len=200)
    if repo.count("/") != 1:
        raise CatalogError(f"repo must be 'owner/name': {repo!r}")

    trust = str(data.get("trust", "unverified")).strip().lower()
    if trust not in TRUST_VALUES:
        raise CatalogError(f"bad trust level: {trust!r}")

    asset_data = data.get("asset")
    if not isinstance(asset_data, dict):
        raise CatalogError(f"{patch_id}: 'asset' object is required")
    url = str(asset_data.get("url", "")).strip()
    if not is_allowed_download_url(url):
        raise CatalogError(f"{patch_id}: asset URL must be https on GitHub")
    parsed = urllib.parse.urlsplit(url)
    if not parsed.path.startswith("/") or "/releases/download/" not in parsed.path:
        raise CatalogError(f"{patch_id}: asset URL must be a GitHub release download")
    sha256 = _require_hex(str(asset_data.get("sha256", "")), f"{patch_id}: asset.sha256",
                          optional=True)

    targets = data.get("targets") or []
    if not isinstance(targets, list):
        raise CatalogError(f"{patch_id}: 'targets' must be a list")
    clean_targets = []
    for target in targets:
        if isinstance(target, dict) and target.get("file"):
            clean_targets.append({
                "file": str(target["file"]),
                "sha256": str(target.get("sha256", "")),
            })

    tags = data.get("tags") or []
    if not isinstance(tags, list):
        tags = []

    try:
        asset_size = int(asset_data.get("size") or 0)
    except (TypeError, ValueError):
        raise CatalogError(f"{patch_id}: asset.size must be an integer")

    return CatalogEntry(
        id=patch_id,
        name=_require_str(data, "name", max_len=200),
        version=_require_str(data, "version", max_len=64),
        author=_require_str(data, "author", max_len=128),
        repo=repo,
        trust=trust,
        asset=Asset(
            url=url,
            sha256=sha256,
            size=asset_size,
        ),
        description=str(data.get("description", ""))[:MAX_DESCRIPTION],
        homepage=str(data.get("homepage", ""))[:512],
        min_patcher_version=str(data.get("min_patcher_version", "4.0.0"))[:32],
        manifest_sha256=_require_hex(
            str(data.get("manifest_sha256", "")), f"{patch_id}: manifest_sha256",
            optional=True,
        ),
        targets=tuple(clean_targets),
        tags=tuple(str(t)[:48] for t in tags[:16]),
        published_at=str(data.get("published_at", ""))[:64],
        icon=_parse_icon(str(data.get("icon", ""))),
        catalog_repo=catalog_repo,
    )


def _parse_icon(value: str) -> str:
    """Validate an optional icon URL. Empty is fine; URLs must be https."""
    value = (value or "").strip()
    if not value:
        return ""
    if len(value) > 512:
        raise CatalogError("patch entry: 'icon' is too long")
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        raise CatalogError("patch entry: 'icon' is not a valid URL")
    if parts.scheme not in ("https",) or not parts.hostname:
        raise CatalogError("patch entry: 'icon' must be an absolute https URL")
    return value


def parse_index(
    data: dict,
    *,
    source_url: str = "",
    fetched_at: str = "",
    stale: bool = False,
    catalog_repo: str = "",
) -> Catalog:
    if not isinstance(data, dict):
        raise CatalogError("index root must be an object")
    try:
        schema = int(data.get("schema", 1))
    except (TypeError, ValueError):
        raise CatalogError("schema must be an integer")
    if schema > 1:
        raise CatalogError(f"index schema v{schema} is newer than supported v1")

    raw_patches = data.get("patches")
    if not isinstance(raw_patches, list):
        raise CatalogError("index 'patches' must be a list")
    if len(raw_patches) > MAX_PATCHES:
        raise CatalogError(f"too many patches (max {MAX_PATCHES})")

    entries = []
    seen = set()
    for raw in raw_patches:
        entry = _parse_entry(raw, catalog_repo=catalog_repo)
        if entry.id in seen:
            raise CatalogError(f"duplicate patch id: {entry.id}")
        seen.add(entry.id)
        entries.append(entry)

    return Catalog(
        schema=schema,
        generated_at=str(data.get("generated_at", ""))[:64],
        patches=tuple(entries),
        source_url=source_url,
        fetched_at=fetched_at,
        stale=stale,
    )


def version_key(version: str) -> tuple:
    """'1.2.3' -> (1, 2, 3); нечисловой хвост игнорируется."""
    parts = []
    for chunk in re.split(r"[._\-+]", str(version)):
        match = re.match(r"(\d+)", chunk)
        if not match:
            break
        parts.append(int(match.group(1)))
    return tuple(parts) or (0,)


def is_newer(candidate: str, current: str) -> bool:
    return version_key(candidate) > version_key(current)


def select(
    entries: Iterable[CatalogEntry],
    *,
    trust: Iterable[str] = (),
    query: str = "",
) -> list[CatalogEntry]:
    allowed = set(trust) if trust else None
    q = query.casefold()
    out = []
    for entry in entries:
        if allowed is not None and entry.trust not in allowed:
            continue
        if q and q not in f"{entry.id} {entry.name} {entry.description}".casefold():
            continue
        out.append(entry)
    return out
