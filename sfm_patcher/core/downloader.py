# -*- coding: utf-8 -*-
"""
Download DXVK and ReShade.

DXVK: GitHub releases (tar.gz, x32 subdirectory)
ReShade: reshade.me direct download
"""

from __future__ import annotations

import json
import os
import re
import tarfile
import tempfile
import urllib.request
import zipfile
from typing import Callable, Optional


CACHE_DIR = os.path.join(tempfile.gettempdir(), "sfm_patcher_cache")

DXVK_REPO = "doitsujin/dxvk"
DXVK_TARGET_NAME = "d3d9_vlk.dll"
RESHADE_URL = "https://reshade.me/downloads/ReShade_Setup_6.7.3.exe"
USER_AGENT = "SFM-Community-Patcher/4.0"


def _log(msg: str) -> None:
    print(msg, flush=True)


def sha256_file(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_download_url(asset: dict) -> str:
    """
    URL для скачивания бинарника ассета.

    GitHub API-URL вида https://api.github.com/repos/.../assets/<id> без заголовка
    Accept: application/octet-stream отдаёт JSON-описание ассета, из-за чего tarfile
    падал с «is not a .gzip file». Правильные варианты: browser_download_url или
    тот же API-URL, но с octet-stream (он добавлен в _download_file).
    """
    burl = str(asset.get("browser_download_url", "")).strip()
    if burl:
        return burl
    return str(asset.get("url", ""))


def _is_gzip(path: str) -> bool:
    """True, если файл действительно gzip (а не JSON/HTML от API)."""
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"\x1f\x8b"
    except OSError:
        return False


def _is_pe(path: str, min_size: int = 1_000_000) -> bool:
    try:
        if not os.path.isfile(path) or os.path.getsize(path) < min_size:
            return False
        with open(path, "rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def _github_api(url: str) -> dict:
    req = urllib.request.Request(url)
    req.add_header("Accept", "application/vnd.github.v3+json")
    req.add_header("User-Agent", USER_AGENT)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def _download_file(url: str, dest: str, progress_cb: Optional[Callable] = None,
                   expected_sha256: str = "") -> str:
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    req = urllib.request.Request(url)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", "application/octet-stream")
    tmp = dest + ".part"
    with urllib.request.urlopen(req, timeout=120) as resp:
        total = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb:
                    progress_cb(downloaded, total)
    digest = sha256_file(tmp)
    if expected_sha256 and digest.lower() != expected_sha256.lower().replace(" ", ""):
        os.remove(tmp)
        raise RuntimeError(
            f"checksum mismatch for {url}: expected {expected_sha256[:12]}…, got {digest[:12]}…"
        )
    if os.path.isfile(dest):
        os.remove(dest)
    os.replace(tmp, dest)
    return dest


def download_dxvk(target_dir: str, progress_cb: Optional[Callable] = None) -> str:
    """Download DXVK x32 d3d9.dll -> target_dir/d3d9_vlk.dll

    Ошибка «is not a gzip file» возникала, когда вместо ассета скачивался
    JSON-ответ GitHub API. Здесь проверяется и URL (browser_download_url),
    и Accept, и магия gzip, и PE-заголовок результата.
    """
    target_path = os.path.join(target_dir, DXVK_TARGET_NAME)
    if _is_pe(target_path):
        return target_path
    if os.path.isfile(target_path):
        _log("existing d3d9_vlk.dll is not a valid PE — replacing")
        try:
            os.remove(target_path)
        except OSError:
            pass

    data = _github_api(f"https://api.github.com/repos/{DXVK_REPO}/releases/latest")
    tag = data["tag_name"]

    tar_asset = None
    for a in data.get("assets", []):
        if a["name"].startswith("dxvk-") and a["name"].endswith(".tar.gz") and "native" not in a["name"]:
            tar_asset = a
            break

    if not tar_asset:
        raise FileNotFoundError(f"DXVK tar.gz not found in release {tag}")

    expected_digest = str(tar_asset.get("digest", "")).strip()
    if expected_digest.startswith("sha256:"):
        expected_digest = expected_digest.split(":", 1)[1]

    cache_path = os.path.join(CACHE_DIR, f"dxvk-{tag}.tar.gz")

    # Старый баг оставлял в кэше JSON — он не gzip, его нельзя переиспользовать
    # даже если GitHub не прислал digest.
    if os.path.isfile(cache_path) and not _is_gzip(cache_path):
        _log("cache is not a gzip archive — discarding: %s" % cache_path)
        try:
            os.remove(cache_path)
        except OSError:
            pass

    cached_digest = sha256_file(cache_path) if os.path.isfile(cache_path) else ""
    if expected_digest and cached_digest == expected_digest:
        _log("cache hit (sha256 ok): %s" % cache_path)
    elif expected_digest and cached_digest:
        _log("cache mismatch, re-downloading DXVK")
        try:
            os.remove(cache_path)
        except OSError:
            pass

    if not os.path.isfile(cache_path):
        _download_file(_asset_download_url(tar_asset), cache_path,
                       progress_cb, expected_digest)
    elif cached_digest:
        _log("using cached download: %s" % cache_path)

    if not _is_gzip(cache_path):
        try:
            os.remove(cache_path)
        except OSError:
            pass
        raise RuntimeError(
            "DXVK download is not a gzip archive — GitHub API returned metadata "
            "instead of the asset (check the Accept header / browser_download_url)"
        )

    try:
        tf = tarfile.open(cache_path, "r:gz")
    except tarfile.TarError as exc:
        raise RuntimeError(f"cannot open DXVK archive: {exc}") from exc

    with tf:
        for member in tf.getmembers():
            if member.name.endswith("/x32/d3d9.dll") or member.name == "x32/d3d9.dll":
                with tf.extractfile(member) as src:
                    payload = src.read()
                if len(payload) < 1_000_000 or payload[:2] != b"MZ":
                    raise RuntimeError("DXVK archive contains an invalid d3d9.dll")
                tmp = target_path + ".part"
                with open(tmp, "wb") as dst:
                    dst.write(payload)
                os.replace(tmp, target_path)
                return target_path

    raise FileNotFoundError("x32/d3d9.dll not found in DXVK archive")


def download_reshade(target_dir: str, progress_cb: Optional[Callable] = None) -> str:
    """Download ReShade setup.exe from reshade.me"""
    os.makedirs(target_dir, exist_ok=True)
    setup_path = os.path.join(target_dir, "ReShade_Setup.exe")

    if os.path.isfile(setup_path) and os.path.getsize(setup_path) > 1_000_000:
        return setup_path

    _download_file(RESHADE_URL, setup_path, progress_cb)
    return setup_path
