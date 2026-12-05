# -*- coding: utf-8 -*-
"""
Собрать index.json официального каталога сообщества.

Официальный каталог живёт в этом же репозитории
(BedrockDev/sfm-community-patcher):

    py -3 scripts\\build_index.py

Скрипт:
  1. валидирует patches/<id>/manifest.json (strict-политика sfmptlib);
  2. собирает dist/<id>-<version>.sfmptex;
  3. считает sha256 ассета и канонический sha256 манифеста;
  4. пишет index.json.

trust берётся из patches/<id>/catalog.json:
    {"trust": "official" | "verified" | "unverified"}
По умолчанию — unverified.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
from typing import Any

DEFAULT_REPO = "BedrockDev/sfm-community-patcher"


def _import_sfmptlib() -> None:
    try:
        import sfmptlib  # noqa: F401
    except ImportError:
        here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        candidate = os.path.join(here, "sfm_patcher")
        if os.path.isdir(candidate):
            sys.path.insert(0, candidate)


_import_sfmptlib()

from sfmptlib import create_package, validate_manifest_dict  # noqa: E402


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_manifest_sha256(manifest: dict) -> str:
    payload = json.dumps(
        manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: root must be an object")
    return data


def build(repo: str, patches_dir: str, dist_dir: str, out_path: str) -> int:
    if repo.count("/") != 1:
        raise SystemExit("--repo must be 'owner/name'")

    os.makedirs(dist_dir, exist_ok=True)
    entries: list[dict[str, Any]] = []
    for name in sorted(os.listdir(patches_dir)):
        patch_dir = os.path.join(patches_dir, name)
        manifest_path = os.path.join(patch_dir, "manifest.json")
        if not os.path.isfile(manifest_path):
            continue
        manifest = load_json(manifest_path)
        try:
            validate_manifest_dict(manifest, strict=True)
        except Exception as exc:
            raise SystemExit(f"{manifest_path}: {exc}") from exc

        patch_id = str(manifest["id"])
        version = str(manifest["version"])
        asset_name = f"{name}-{version}.sfmptex"
        asset_path = os.path.join(dist_dir, asset_name)
        create_package(json.dumps(manifest, ensure_ascii=False), patch_dir, asset_path)

        catalog_path = os.path.join(patch_dir, "catalog.json")
        catalog = load_json(catalog_path) if os.path.isfile(catalog_path) else {}
        trust = str(catalog.get("trust", "unverified")).lower()
        if trust not in ("official", "verified", "unverified"):
            raise SystemExit(f"{catalog_path}: bad trust {trust!r}")

        digest = sha256_file(asset_path)
        entries.append({
            "id": patch_id,
            "name": str(manifest.get("name", patch_id)),
            "version": version,
            "author": str(manifest.get("author", "")),
            "repo": repo,
            "trust": trust,
            "description": str(manifest.get("description", "")),
            "homepage": str(manifest.get("homepage", "")),
            "min_patcher_version": str(manifest.get("min_patcher_version", "4.0.0")),
            "manifest_sha256": canonical_manifest_sha256(manifest),
            "targets": manifest.get("targets", []),
            "asset": {
                "url": (
                    f"https://github.com/{repo}/releases/download/"
                    f"patch-{patch_id}-v{version}/{asset_name}"
                ),
                "sha256": digest,
                "size": os.path.getsize(asset_path),
            },
        })
        print(f"{patch_id} v{version}: {asset_path} ({digest[:12]}...)")

    index = {
        "schema": 1,
        "generated_at": datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "patches": sorted(entries, key=lambda e: e["id"]),
    }
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"index: {out_path} ({len(entries)} patch(es))")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=DEFAULT_REPO, help="owner/name каталога")
    parser.add_argument("--patches-dir", default="patches")
    parser.add_argument("--dist", default="dist")
    parser.add_argument("--out", default="index.json")
    args = parser.parse_args()
    return build(args.repo, args.patches_dir, args.dist, args.out)


if __name__ == "__main__":
    sys.exit(main())
