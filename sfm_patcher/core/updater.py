# -*- coding: utf-8 -*-
"""
Self-update check for the patcher binary itself.

Unlike the community catalog (patch *content* updates), this checks the GitHub
release channel of the patcher project and tells the user when a newer build of
SFM_Patcher_v4 is available, offering to download it.

No code from the release is executed; the new exe is downloaded, verified
(sha256) by the shared GitHubClient, and written *next to* the installed one
under a `_new` suffix. The user closes the app and launches the new file —
this never overwrites a running exe in place.
"""

from __future__ import annotations

import dataclasses
import os
import re
import sys
from typing import Optional

from core.community.catalog import version_key
from core.community.github import GitHubClient, Release, ReleaseAsset

# Версия патчера, который её собирает. Апдейтер сравнивает её с тегом релиза.
CURRENT_VERSION = "4.0.0"

# Официальный репозиторий патчера (здесь же выкладывают релизы самого exe).
PATCHER_REPO = "BedrockDev/sfm-community-patcher"

_TAG_RE = re.compile(r"^[vV]?(\d+(?:[._\-+]\d+)*)")


@dataclasses.dataclass(frozen=True)
class PatcherUpdate:
    new_version: str
    release_name: str
    tag: str
    asset: ReleaseAsset
    note: str = ""


def release_version_from_tag(tag: str) -> str:
    """Extract a comparable version from a release tag, e.g. v4.1.0 -> 4.1.0."""
    match = _TAG_RE.match((tag or "").strip())
    if not match:
        return ""
    raw = match.group(1)
    # Keep only numeric dot-separated chunks for a clean comparison.
    chunks = [c for c in re.split(r"[._\-+]+", raw) if c.isdigit()]
    return ".".join(chunks) if chunks else ""


def find_exe_asset(release: Release) -> Optional[ReleaseAsset]:
    """Pick the portable/self-contained exe asset of the release."""
    skip_keys = ("debug", "dbg", "symbols", "pdb", "setup", "installer")
    for asset in release.assets:
        name = asset.name.lower()
        if name.endswith(".exe") and not any(key in name for key in skip_keys):
            return asset
    return None


def check_patcher_update(
    client: GitHubClient,
    repo: str = PATCHER_REPO,
    current_version: str = CURRENT_VERSION,
) -> Optional[PatcherUpdate]:
    """Return an update if the latest release tag is newer than current_version."""
    try:
        release = client.latest_release(repo)
    except Exception:
        return None
    new_version = release_version_from_tag(release.tag)
    if not new_version:
        return None
    if not version_key(new_version) > version_key(current_version):
        return None
    asset = find_exe_asset(release)
    if asset is None:
        return None
    return PatcherUpdate(
        new_version=new_version,
        release_name=release.name or release.tag,
        tag=release.tag,
        asset=asset,
    )


def new_exe_path() -> str:
    """Path where the fresh build should be saved (next to the running exe)."""
    base = os.path.dirname(os.path.abspath(sys.executable))
    return os.path.join(base, "SFM_Patcher_v4_new.exe")
