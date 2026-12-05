# -*- coding: utf-8 -*-
"""Community patches: GitHub catalogue, trust levels, install service."""

from __future__ import annotations

import os
import sys

# Пакет может импортироваться как core.community (GUI/CLI) или как
# sfm_patcher.core.community (тесты/CI). sfmptlib лежит внутри sfm_patcher,
# поэтому добавляем его каталог в sys.path до импорта service.
_PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if _PACKAGE_ROOT not in sys.path:
    sys.path.insert(0, _PACKAGE_ROOT)

from .catalog import (  # noqa: F401
    Asset,
    Catalog,
    CatalogEntry,
    CatalogError,
    parse_index,
)
from .github import (  # noqa: F401
    GitHubClient,
    GitHubError,
    RateLimitError,
    Release,
    ReleaseAsset,
)
from .service import (  # noqa: F401
    CommunityService,
    InstalledStore,
    build_policy,
)
from .trust import (  # noqa: F401
    OFFICIAL_REPO,
    TrustError,
    TrustLevel,
    TrustPolicy,
    classify,
    verify_asset,
    verify_manifest,
)

__all__ = [
    "Asset", "Catalog", "CatalogEntry", "CatalogError", "parse_index",
    "GitHubClient", "GitHubError", "RateLimitError", "Release", "ReleaseAsset",
    "CommunityService", "InstalledStore", "build_policy",
    "OFFICIAL_REPO", "TrustError", "TrustLevel", "TrustPolicy", "classify",
    "verify_asset", "verify_manifest",
]
