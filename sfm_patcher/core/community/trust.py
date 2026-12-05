# -*- coding: utf-8 -*-
"""
Trust-модель community-патчей без собственного сервера.

Trust root — the catalog repository + HTTPS GitHub:
  * Official   — published by the catalog repository itself;
  * Verified   — curated index entry with asset + manifest sha256;
  * Unverified — everything else (local file, third-party repository).

Манифестное поле "source": "official" НЕ является доверием: его пишет автор
пакета, поэтому оно игнорируется. Уровень вычисляется только здесь.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.parse
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .catalog import CatalogEntry


class TrustLevel(str, Enum):
    OFFICIAL = "official"
    VERIFIED = "verified"
    UNVERIFIED = "unverified"

    @property
    def label(self) -> str:
        return {
            "official": "Official",
            "verified": "Verified",
            "unverified": "Unverified",
        }[self.value]


class TrustError(RuntimeError):
    """Patch failed trust/integrity verification."""


# Compiled-in trust root: the patcher's own repository, which hosts the
# curated index.json and the patches/ directory. The GUI/settings may point
# at a different catalog repo (fork/mirror) via community.catalog_repo.
OFFICIAL_REPO = "BedrockDev/sfm-community-patcher"


@dataclass(frozen=True)
class TrustPolicy:
    allow_unverified: bool = False
    allow_unverified_binary: bool = False
    require_sha256: bool = True
    # trust root; configurable so forks/mirrors can curate their own catalog,
    # but the compiled-in OFFICIAL_REPO is the default
    official_repo: str = OFFICIAL_REPO


def canonical_manifest_sha256(manifest: dict) -> str:
    """Stable manifest hash: same algorithm as build_index.py in CI."""
    payload = json.dumps(
        manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def asset_url_matches_repo(entry: CatalogEntry) -> bool:
    """Ссылка на ассет должна вести в релизы именно этого репозитория."""
    if not entry.repo or entry.repo.count("/") != 1:
        return False
    prefix = f"https://github.com/{entry.repo}/releases/download/"
    return entry.asset.url.startswith(prefix)


def classify(
    entry: CatalogEntry,
    *,
    official_repo: str = OFFICIAL_REPO,
) -> TrustLevel:
    """Вычислить метку по данным записи каталога, не по манифесту.

    Сторонний каталог (catalog_repo != official_repo) всегда Unverified:
    он не является trust root, даже если его index.json объявляет verified.
    """
    if entry.catalog_repo != official_repo:
        return TrustLevel.UNVERIFIED

    if entry.repo == official_repo and entry.trust in ("official", "verified"):
        if asset_url_matches_repo(entry):
            return TrustLevel.OFFICIAL
        return TrustLevel.UNVERIFIED

    if entry.trust == "verified":
        if (
            entry.asset.sha256
            and entry.manifest_sha256
            and asset_url_matches_repo(entry)
        ):
            return TrustLevel.VERIFIED
        # заявлено verified, но нет hash/правильного URL — не доверяем
        return TrustLevel.UNVERIFIED

    return TrustLevel.UNVERIFIED


def ensure_allowed(level: TrustLevel, policy: TrustPolicy) -> None:
    if level is TrustLevel.UNVERIFIED and not policy.allow_unverified:
        raise TrustError(
            "unverified patch is blocked by settings "
            "(community.allow_unverified = false)"
        )


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_asset(
    entry: CatalogEntry,
    path: str,
    *,
    policy: Optional[TrustPolicy] = None,
) -> TrustLevel:
    """Verify the downloaded asset; return the computed TrustLevel."""
    policy = policy or TrustPolicy()
    level = classify(entry, official_repo=policy.official_repo)

    if policy.require_sha256 and not entry.asset.sha256:
        raise TrustError(f"{entry.id}: asset has no sha256")
    if not os.path.isfile(path):
        raise TrustError(f"{entry.id}: downloaded file is missing: {path}")

    if entry.asset.size and os.path.getsize(path) != entry.asset.size:
        raise TrustError(
            f"{entry.id}: size mismatch "
            f"({os.path.getsize(path)} != {entry.asset.size})"
        )
    if entry.asset.sha256:
        actual = _sha256_file(path)
        if actual.lower() != entry.asset.sha256.lower():
            raise TrustError(
                f"{entry.id}: sha256 mismatch "
                f"(expected {entry.asset.sha256[:12]}…, got {actual[:12]}…)"
            )
    return level


def verify_manifest(pkg, entry: CatalogEntry) -> None:
    """Compare the opened .sfmptex against the catalog entry."""
    if pkg.package_id != entry.id:
        raise TrustError(
            f"package id mismatch: manifest '{pkg.package_id}' != catalog '{entry.id}'"
        )
    if pkg.version != entry.version:
        raise TrustError(
            f"package version mismatch: {pkg.version} != {entry.version}"
        )
    if entry.manifest_sha256:
        actual = canonical_manifest_sha256(pkg.manifest)
        if actual != entry.manifest_sha256:
            raise TrustError(
                f"{entry.id}: manifest sha256 mismatch "
                f"(expected {entry.manifest_sha256[:12]}…, got {actual[:12]}…)"
            )
    if entry.targets:
        pkg_targets = {t.file: t.sha256 for t in pkg.targets}
        for target in entry.targets:
            rel = str(target.get("file", ""))
            expected = str(target.get("sha256", ""))
            if expected and pkg_targets.get(rel) != expected:
                raise TrustError(
                    f"{entry.id}: target '{rel}' sha256 differs between "
                    "catalog and manifest"
                )


def trust_summary(entry: CatalogEntry) -> str:
    level = classify(entry)
    host = urllib.parse.urlsplit(entry.asset.url).hostname or "?"
    return f"{level.label} · {entry.repo} · {host}"
