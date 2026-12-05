# -*- coding: utf-8 -*-
"""
Community patch orchestration: catalog -> download -> verify -> install.

No code from a package is ever executed: .sfmptex is declarative, trust is
computed from the catalog, integrity from sha256, and installation goes
through sfmptlib with backups and a journal.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .. import settings as app_settings
from .catalog import Catalog, CatalogEntry, parse_index
from .github import GitHubClient
from .trust import (
    OFFICIAL_REPO,
    TrustError,
    TrustLevel,
    TrustPolicy,
    classify,
    ensure_allowed,
    verify_asset,
    verify_manifest,
)

try:
    from sfmptlib import SfmptexPackage, uninstall_package
    from sfmptlib.core import ApplyResult
except ImportError:  # pragma: no cover - при запуске из другого sys.path
    from sfmptlib import SfmptexPackage, uninstall_package  # type: ignore
    from sfmptlib.core import ApplyResult  # type: ignore

LOG = Callable[[str], None]


def _default_log(msg: str) -> None:
    print(msg, flush=True)


@dataclass
class InstallRecord:
    id: str
    version: str
    sha256: str
    trust: str
    source: str
    installed_at: str
    path: str = ""


class InstalledStore:
    """installed.json: what is actually installed, to drive Update/Remove."""

    def __init__(self, path: str) -> None:
        self.path = path

    def load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError
        except (OSError, ValueError, json.JSONDecodeError):
            data = {"schema": 1, "packages": {}}
        if "packages" not in data or not isinstance(data["packages"], dict):
            data["packages"] = {}
        return data

    def _save(self, data: dict) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def get(self, patch_id: str) -> Optional[dict]:
        return self.load()["packages"].get(patch_id)

    def put(self, record: InstallRecord) -> None:
        data = self.load()
        data["packages"][record.id] = {
            "version": record.version,
            "sha256": record.sha256,
            "trust": record.trust,
            "source": record.source,
            "installed_at": record.installed_at,
            "path": record.path,
        }
        self._save(data)

    def remove(self, patch_id: str) -> None:
        data = self.load()
        data["packages"].pop(patch_id, None)
        self._save(data)

    def all(self) -> dict:
        return self.load()["packages"]


class CommunityService:
    def __init__(
        self,
        game_dir: str,
        *,
        cache_dir: Optional[str] = None,
        client: Optional[GitHubClient] = None,
        policy: Optional[TrustPolicy] = None,
        log: Optional[LOG] = None,
        token: Optional[str] = None,
    ) -> None:
        self.game_dir = os.path.abspath(game_dir)
        self.cache_dir = os.path.abspath(cache_dir or app_settings.cache_dir())
        self.packages_dir = os.path.join(self.cache_dir, "packages")
        os.makedirs(self.packages_dir, exist_ok=True)
        self.client = client or GitHubClient(self.cache_dir, token=token)
        self.policy = policy or TrustPolicy()
        self.log = log or _default_log
        self.store = InstalledStore(app_settings.installed_path()
                                    if cache_dir is None
                                    else os.path.join(self.cache_dir, "installed.json"))

    # --- catalog ---

    def refresh(self, repo: str = OFFICIAL_REPO, ref: str = "main") -> Catalog:
        """Fetch index.json from a branch/tag of a catalog repository."""
        data, not_modified = self.client.fetch_index(repo, ref)
        catalog = parse_index(
            data,
            source_url=f"https://github.com/{repo}",
            fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            catalog_repo=repo,
        )
        self.log(
            f"catalog {repo}: {len(catalog.patches)} patch(es)"
            + (" (not modified)" if not_modified else "")
        )
        return catalog

    def refresh_all(self, repos: Optional[list[str]] = None,
                    ref: str = "main") -> Catalog:
        """Official catalog + extra repositories (community extensions).

        `repos[0]` is the trust root: entries from any other repository are
        capped at Unverified even if their index claims higher trust.
        Duplicate ids resolve in favor of the first catalog.
        """
        repo_list = [r.strip() for r in (repos or [OFFICIAL_REPO]) if r.strip()]
        if not repo_list:
            repo_list = [OFFICIAL_REPO]
        merged = []
        seen: set[str] = set()
        errors = []
        official = repo_list[0]
        for repo in repo_list:
            try:
                catalog = self.refresh(repo, ref)
            except Exception as exc:
                if repo == official and len(repo_list) == 1:
                    raise
                errors.append(f"{repo}: {exc}")
                self.log(f"catalog {repo}: {exc}")
                continue
            for entry in catalog.patches:
                if entry.id in seen:
                    self.log(f"catalog {repo}: duplicate id {entry.id} skipped")
                    continue
                seen.add(entry.id)
                merged.append(entry)
        if errors and not merged:
            raise RuntimeError("; ".join(errors))
        return Catalog(
            schema=1,
            generated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            patches=tuple(merged),
            source_url=", ".join(repo_list),
            fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )

    # --- install ---

    def _package_path(self, entry: CatalogEntry) -> str:
        safe = "".join(
            ch if (ch.isalnum() or ch in "-_.") else "_"
            for ch in f"{entry.id}-{entry.version}"
        )
        return os.path.join(self.packages_dir, safe + ".sfmptex")

    def install(self, entry: CatalogEntry,
                progress: Optional[Callable[[int, int], None]] = None) -> ApplyResult:
        level = classify(entry, official_repo=self.policy.official_repo)
        ensure_allowed(level, self.policy)

        dest = self._package_path(entry)
        if not os.path.isfile(dest):
            self.log(f"downloading {entry.id} v{entry.version}…")
            self.client.download_asset(
                entry.asset.url, dest, entry.asset.sha256,
                progress=progress,
            )
        else:
            self.log(f"using cached package: {dest}")

        try:
            verify_asset(entry, dest, policy=self.policy)
        except TrustError:
            # A stale/corrupt cache must not block installation forever.
            if not os.path.isfile(dest):
                raise
            self.log("cached package failed verification — re-downloading")
            try:
                os.remove(dest)
            except OSError:
                pass
            self.client.download_asset(
                entry.asset.url, dest, entry.asset.sha256,
                progress=progress,
            )
            verify_asset(entry, dest, policy=self.policy)

        with SfmptexPackage.open(dest) as pkg:
            verify_manifest(pkg, entry)
            if level is TrustLevel.UNVERIFIED and not self.policy.allow_unverified_binary:
                if any(act.type == "bytes" for act in pkg.actions):
                    raise TrustError(
                        "unverified patch contains binary changes; "
                        "enable community.allow_unverified_binary to install it"
                    )
            preview = pkg.preview(self.game_dir)
            for plan in preview.actions:
                self.log(
                    f"  [{plan.patch_id}] {plan.status}: {plan.file} {plan.message}"
                )
            if preview.problems:
                raise TrustError(
                    "patch does not fit this SFM install:\n  "
                    + "\n  ".join(preview.problems[:8])
                )
            if preview.errors:
                raise TrustError(
                    "patch has unusable actions:\n  "
                    + "\n  ".join(
                        f"[{a.patch_id}] {a.file}: {a.message}"
                        for a in preview.errors[:8]
                    )
                )
            self.log(f"applying {entry.id} v{entry.version}...")
            result = pkg.apply(self.game_dir, log=self.log)

        if result.success:
            self.store.put(InstallRecord(
                id=entry.id,
                version=entry.version,
                sha256=entry.asset.sha256,
                trust=level.value,
                source=entry.repo,
                installed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                path=dest,
            ))
        return result

    def remove(self, patch_id: str) -> ApplyResult:
        result = uninstall_package(self.game_dir, patch_id)
        if result.success:
            self.store.remove(patch_id)
        return result

    def is_installed(self, patch_id: str) -> bool:
        return self.store.get(patch_id) is not None

    def installed_version(self, patch_id: str) -> str:
        record = self.store.get(patch_id)
        return str(record.get("version", "")) if record else ""

    def installed(self) -> dict:
        return self.store.all()

    # --- update check ---

    @staticmethod
    def has_update(entry: CatalogEntry, installed_version: str) -> bool:
        from .catalog import is_newer
        return bool(installed_version) and is_newer(entry.version, installed_version)


def build_policy(settings_data: dict) -> TrustPolicy:
    community = settings_data.get("community", {}) if settings_data else {}
    return TrustPolicy(
        allow_unverified=bool(community.get("allow_unverified", False)),
        allow_unverified_binary=bool(community.get("allow_unverified_binary", False)),
        require_sha256=bool(community.get("require_sha256", True)),
        official_repo=str(community.get("catalog_repo") or OFFICIAL_REPO),
    )
