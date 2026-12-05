# -*- coding: utf-8 -*-
"""
Token-free publication of a community patch — Godot Asset Library style.

The catalog is a static GitHub repo, and the author confirms the submission in
their browser. The desktop app never sees a GitHub token (there is nothing to
steal even from a forged/repackaged build):

    the app only  ->  prepares files in the exact catalog folder layout
                     generates a ready-to-paste PR title/body ("waiting for check")
                     opens the catalog on github.com
    the author    ->  forks / uploads the prepared files / opens the PR on GitHub.

No server is needed; GitHub hosting is free. No binary or manifest content is
ever executed here — files are written to a local folder and handed to the user.
"""

from __future__ import annotations

import dataclasses
import json
import os
from typing import Optional

# Границы разумного для одного патча.
_MAX_TEXT_BYTES = 2 * 1024 * 1024     # manifest/catalog/icon as text on GitHub
_MAX_BINARY = 200 * 1024 * 1024       # разумный размер .sfmptex


class PublishError(RuntimeError):
    pass


def safe_id(value: str) -> str:
    """Filesystem-safe patch id: only [A-Za-z0-9._-]."""
    value = value.strip()
    out = []
    for ch in value:
        out.append(ch if ch.isalnum() or ch in "-._" else "-")
    return "".join(out)


def safe_filename(value: str) -> str:
    return safe_id(value)


@dataclasses.dataclass(frozen=True)
class Submission:
    catalog_repo: str
    branch_name: str
    base_branch: str
    patch_id: str
    version: str
    out_dir: str           # корень подготовленной подписки (patches/ + dist/ + README)
    manifest_path: str
    catalog_path: str
    icon_path: Optional[str]
    binary_path: Optional[str]     # копия бинарника, если есть
    pr_title: str
    pr_body: str
    compare_url: str               # Compare & pull request (готов к открытию)
    catalog_url: str               # github.com/<catalog_repo>
    fork_url: str                  # github.com/<catalog_repo>/fork


def branch_name(patch_id: str, version: str) -> str:
    pid = safe_id(patch_id).replace(".", "-") or "patch"
    ver = safe_id(version).replace(".", "-") or "0"
    return f"patch-{pid}-v{ver}"


def _pr_body(title: str, patch_id: str, version: str,
             description: str = "", author: str = "") -> str:
    return (
        f"### {title}\n\n"
        f"- **Patch id:** `{patch_id}`\n"
        f"- **Version:** `{version}`\n"
        + (f"- **Author:** `{author}`\n" if author else "")
        + (f"\n{description}\n" if description else "")
        + "\n_Status: waiting for check._"
    )


def prepare_submission(
    catalog_repo: str,
    patch_id: str,
    version: str,
    *,
    out_dir: str,
    manifest: dict,
    icon_path: Optional[str] = None,
    binary_path: Optional[str] = None,
    description: str = "",
    author: str = "",
    catalog_ref: str = "main",
) -> Submission:
    """Write the patch files into `out_dir` in the catalog layout and return
    ready-to-use URLs + PR body. No network, no token."""
    pid = safe_id(patch_id) or "patch"
    ver = safe_id(version) or "0"
    branch = branch_name(pid, version)

    patch_dir = os.path.join(out_dir, "patches", pid)
    dist_dir = os.path.join(out_dir, "dist")
    os.makedirs(patch_dir, exist_ok=True)
    os.makedirs(dist_dir, exist_ok=True)

    man_text = json.dumps(manifest, indent=2, ensure_ascii=False)
    if len(man_text.encode("utf-8")) > _MAX_TEXT_BYTES:
        raise PublishError("manifest.json is too large for a GitHub commit.")
    manifest_path = os.path.join(patch_dir, "manifest.json")
    _write_text(manifest_path, man_text + "\n")

    catalog_path = os.path.join(patch_dir, "catalog.json")
    _write_text(catalog_path, '{\n  "trust": "unverified"\n}\n')

    icon_out: Optional[str] = None
    if icon_path:
        if os.path.getsize(icon_path) > _MAX_TEXT_BYTES:
            raise PublishError("icon is too large.")
        ext = os.path.splitext(icon_path)[1]
        icon_out = os.path.join(patch_dir, f"icon{ext or '.png'}")
        _copy(icon_path, icon_out)

    binary_out: Optional[str] = None
    if binary_path:
        if os.path.getsize(binary_path) > _MAX_BINARY:
            raise PublishError("the .sfmptex package is too large to publish.")
        asset = f"{safe_filename(manifest.get('name') or pid)}-{ver}.sfmptex"
        binary_out = os.path.join(dist_dir, asset)
        _copy(binary_path, binary_out)

    _write_readme(out_dir)

    title = f"Community patch: {manifest.get('name') or pid}"
    body = _pr_body(
        title, pid, ver, description=description,
        author=author or str(manifest.get("author", "")),
    )
    _write_text(os.path.join(out_dir, "PR.md"), f"# {title}\n\n{body}\n")

    compare = (f"https://github.com/{catalog_repo}/compare/"
               f"{urllib_quote(catalog_ref)}...{urllib_quote(branch)}?expand=1&quick_pull=1")

    return Submission(
        catalog_repo=catalog_repo,
        branch_name=branch,
        base_branch=catalog_ref,
        patch_id=pid,
        version=ver,
        out_dir=out_dir,
        manifest_path=manifest_path,
        catalog_path=catalog_path,
        icon_path=icon_out,
        binary_path=binary_out,
        pr_title=title,
        pr_body=body,
        compare_url=compare,
        catalog_url=f"https://github.com/{catalog_repo}",
        fork_url=f"https://github.com/{catalog_repo}/fork",
    )


def urllib_quote(value: str) -> str:
    from urllib.parse import quote
    return quote(value, safe="")


def _write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _copy(src: str, dst: str) -> None:
    import shutil
    shutil.copyfile(src, dst)


def _write_readme(out_dir: str) -> None:
    text = (
        "Community patch submission (ready to publish)\n"
        "=============================================\n"
        "How to publish WITHOUT a token (Godot-style, browser only):\n"
        "\n"
        "1. Open the catalog on GitHub and fork it:\n"
        "     https://github.com/<catalog_repo>/fork\n"
        "2. In your fork, create the folder `patches/<id>/` and upload:\n"
        "     patches/<id>/manifest.json\n"
        "     patches/<id>/catalog.json\n"
        "     patches/<id>/icon.png        (optional)\n"
        "   Use GitHub's 'Add file -> Upload files' on a new branch "
        "`patch-<id>-v<version>`.\n"
        "3. Upload the built package to a GitHub Release tagged "
        "`patch-<id>-v<version>` (or attach it in a draft release).\n"
        "4. From the 'Compare & pull request' page on your branch, open the PR. "
        "Paste PR.md as the description.\n"
        "\n"
        "The PR body carries the status 'waiting for check' until a curator "
        "merges it.\n"
        "\n"
        "Prepared files:\n"
        "  patches/<id>/manifest.json\n"
        "  patches/<id>/catalog.json\n"
        "  dist/<name>-<version>.sfmptex\n"
    )
    _write_text(os.path.join(out_dir, "README.md"), text)
