# -*- coding: utf-8 -*-
"""
Тонкий клиент GitHub без внешних зависимостей.

Зачем отдельный модуль:
  * каталог берётся с raw.githubusercontent.com — там нет лимита REST API
    и работает ETag/304;
  * api.github.com используется только для метаданных релизов (60 req/h
    без токена), поэтому кэш и If-None-Match обязательны;
  * ассеты скачиваются по browser_download_url, а НЕ по
    api.github.com/.../assets/<id> (именно последнее давало JSON вместо tar.gz).

Клиент не знает про GUI и про sfmptlib — только HTTP + кэш.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

USER_AGENT = "SFM-Community-Patcher/4.0"
ACCEPT_JSON = "application/vnd.github+json"
API_VERSION = "2022-11-28"
RAW_BASE = "https://raw.githubusercontent.com"
API_BASE = "https://api.github.com"

# Разрешённые хосты для ссылок из индекса: только GitHub.
ALLOWED_DOWNLOAD_HOSTS = ("github.com", "objects.githubusercontent.com")


class GitHubError(RuntimeError):
    """Сетевая/API-ошибка GitHub."""


class RateLimitError(GitHubError):
    """Исчерпан лимит api.github.com (403 + X-RateLimit-Remaining: 0)."""

    def __init__(self, message: str, reset_at: str = "") -> None:
        super().__init__(message)
        self.reset_at = reset_at


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    url: str                 # api asset url
    download_url: str        # browser_download_url
    size: int = 0
    sha256: str = ""
    content_type: str = ""

    @property
    def is_gzip(self) -> bool:
        return self.content_type == "application/gzip" or self.name.endswith(".gz")


@dataclass(frozen=True)
class Release:
    tag: str
    name: str
    published_at: str
    assets: tuple[ReleaseAsset, ...]

    def asset(self, name: str) -> Optional[ReleaseAsset]:
        for item in self.assets:
            if item.name == name:
                return item
        return None


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _url_host(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def is_allowed_download_url(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and _url_host(url) in ALLOWED_DOWNLOAD_HOSTS


def _default_transport(url: str, headers: dict[str, str], timeout: float):
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), dict(exc.headers or {}), exc.read()
    except urllib.error.URLError as exc:
        raise GitHubError(f"network error for {url}: {exc.reason}") from exc


class GitHubClient:
    def __init__(
        self,
        cache_dir: str,
        *,
        token: Optional[str] = None,
        timeout: float = 15.0,
        transport: Optional[Callable] = None,
    ) -> None:
        self.cache_dir = os.path.abspath(cache_dir)
        self.token = token or None
        self.timeout = float(timeout)
        self._transport = transport or _default_transport
        os.makedirs(self.cache_dir, exist_ok=True)

    # --- низкий уровень ---

    def _headers(self, accept: str) -> dict[str, str]:
        headers = {"User-Agent": USER_AGENT, "Accept": accept}
        if accept == ACCEPT_JSON:
            headers["X-GitHub-Api-Version"] = API_VERSION
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _cache_paths(self, key: str) -> tuple[str, str]:
        safe = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return (
            os.path.join(self.cache_dir, safe + ".body"),
            os.path.join(self.cache_dir, safe + ".etag"),
        )

    def get(
        self,
        url: str,
        *,
        cache_key: str,
        accept: str = ACCEPT_JSON,
    ) -> tuple[bytes, bool]:
        """GET с кэшем и If-None-Match. Возвращает (body, not_modified)."""
        body_path, etag_path = self._cache_paths(cache_key)
        headers = self._headers(accept)
        cached_etag = ""
        if os.path.isfile(etag_path):
            try:
                with open(etag_path, encoding="utf-8") as f:
                    cached_etag = f.read().strip()
            except OSError:
                cached_etag = ""
        if cached_etag:
            headers["If-None-Match"] = cached_etag

        status, resp_headers, body = self._transport(url, headers, self.timeout)

        if status == 304 and os.path.isfile(body_path):
            with open(body_path, "rb") as f:
                return f.read(), True

        if status in (403, 429) and (
            status == 429
            or str(resp_headers.get("X-RateLimit-Remaining", "")) == "0"
        ):
            raise RateLimitError(
                "GitHub API rate limit exceeded",
                reset_at=str(resp_headers.get("X-RateLimit-Reset", "")),
            )

        if status != 200:
            snippet = body[:200].decode("utf-8", errors="replace")
            raise GitHubError(f"GitHub HTTP {status} for {url}: {snippet}")

        self._write_atomic(body_path, body)
        etag = resp_headers.get("ETag") or resp_headers.get("etag") or ""
        if etag:
            self._write_atomic(etag_path, etag.encode("utf-8"))
        return body, False

    @staticmethod
    def _write_atomic(path: str, data: bytes) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".gh-", dir=os.path.dirname(path))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # --- высокий уровень ---

    def fetch_index(self, repo: str, ref: str = "main") -> tuple[dict, bool]:
        """Каталог index.json из ветки репозитория (raw, без лимита API)."""
        repo = repo.strip().strip("/")
        if repo.count("/") != 1:
            raise ValueError(f"repo must be 'owner/name': {repo!r}")
        url = f"{RAW_BASE}/{repo}/{urllib.parse.quote(ref)}/index.json"
        body, not_modified = self.get(
            url, cache_key=f"index:{repo}:{ref}", accept="text/plain"
        )
        try:
            data = json.loads(body.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubError(f"index.json is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise GitHubError("index.json root must be an object")
        return data, not_modified

    def latest_release(self, repo: str) -> Release:
        repo = repo.strip().strip("/")
        url = f"{API_BASE}/repos/{repo}/releases/latest"
        body, _ = self.get(url, cache_key=f"release:{repo}", accept=ACCEPT_JSON)
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GitHubError(f"release JSON is invalid: {exc}") from exc
        return parse_release(data)

    def download_asset(self, url: str, dest: str, sha256: str = "",
                       progress: Optional[Callable[[int, int], None]] = None) -> str:
        """Скачать ассет по browser_download_url, проверить sha256, заменить атомарно."""
        if not is_allowed_download_url(url):
            raise GitHubError(f"download host is not allowed: {url}")
        os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/octet-stream"}
        req = urllib.request.Request(url, headers=headers)
        tmp = dest + ".part"
        digest = hashlib.sha256()
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 60)) as resp, \
                    open(tmp, "wb") as f:
                total = int(resp.headers.get("Content-Length", 0) or 0)
                done = 0
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        except urllib.error.HTTPError as exc:
            raise GitHubError(f"asset download failed: HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise GitHubError(f"asset download failed: {exc.reason}") from exc

        actual = digest.hexdigest()
        if sha256 and actual.lower() != sha256.lower().replace(" ", ""):
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise GitHubError(
                f"sha256 mismatch: expected {sha256[:12]}…, got {actual[:12]}…"
            )
        os.replace(tmp, dest)
        return dest

    def rate_limit(self) -> dict:
        body, _ = self.get(f"{API_BASE}/rate_limit", cache_key="rate_limit")
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    # --- мутирующие вызовы ---
    # Их нет намеренно. Клиент только читает (GET, кэш). Публикация патчей
    # делается в браузере автора без токена (Godot-style, см. core/publisher.py),
    # поэтому пишущий GitHub API (fork/commit/release) здесь не нужен и не
    # реализован — нечему уводить даже из поддельной сборки.


def parse_release(data: dict) -> Release:
    assets = []
    for item in data.get("assets", []) or []:
        if not isinstance(item, dict):
            continue
        digest = str(item.get("digest") or "").strip()
        if digest.startswith("sha256:"):
            digest = digest.split(":", 1)[1]
        assets.append(ReleaseAsset(
            name=str(item.get("name", "")),
            url=str(item.get("url", "")),
            download_url=str(item.get("browser_download_url", "")),
            size=int(item.get("size") or 0),
            sha256=digest,
            content_type=str(item.get("content_type", "")),
        ))
    return Release(
        tag=str(data.get("tag_name", "")),
        name=str(data.get("name", "")),
        published_at=str(data.get("published_at", "")),
        assets=tuple(assets),
    )
