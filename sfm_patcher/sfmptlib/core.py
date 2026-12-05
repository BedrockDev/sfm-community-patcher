# -*- coding: utf-8 -*-
"""
sfmptlib core — чтение, валидация и применение пакетов .sfmptex.

Публичный API:

    pkg = SfmptexPackage.open("my_patch.sfmptex")
    problems = pkg.validate(game_dir, log=print)   # [] — можно ставить
    result = pkg.apply(game_dir, log=print)        # -> ApplyResult
    result2 = pkg.uninstall(game_dir, log=print)   # откат по журналу

Все операции выполняются в «песочнице» правил из sfmptlib.spec:
относительные пути внутри каталога SFM, равная длина байтовых замен,
бэкапы и журналы для каждого действия.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

try:  # запускается и как модуль пакета, и как отдельная библиотека
    from . import spec
    from .spec import (
        ALLOWED_ROOTS,
        BINARY_SUFFIXES,
        DATA_ROOTS,
        INI_SUFFIXES,
        MAX_ACTIONS,
        MAX_BYTES_OCCURRENCES,
        MAX_FILE_ACTION_BYTES,
        MAX_STRING_VALUE,
        MAX_TOTAL_FILE_BYTES,
        ManifestError,
        SfmptexError,
        parse_hex,
        safe_relpath,
    )
except ImportError:  # pragma: no cover - standalone
    import spec
    from spec import (
        ALLOWED_ROOTS,
        BINARY_SUFFIXES,
        DATA_ROOTS,
        INI_SUFFIXES,
        MAX_ACTIONS,
        MAX_BYTES_OCCURRENCES,
        MAX_FILE_ACTION_BYTES,
        MAX_STRING_VALUE,
        MAX_TOTAL_FILE_BYTES,
        ManifestError,
        SfmptexError,
        parse_hex,
        safe_relpath,
    )

LOG = Callable[[str], None]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _default_log(msg: str) -> None:
    print(msg, flush=True)


# --- Валидация манифеста -----------------------------------------------------

def _has_binary_suffix(path: str) -> bool:
    low = path.lower()
    return any(low.endswith(suffix) for suffix in BINARY_SUFFIXES)


def validate_manifest_dict(manifest: dict, *, strict: bool = True) -> None:
    """
    Проверить манифест без файла пакета.

    strict=True (по умолчанию) — политика для community-пакетов:
      * bytes меняет только .dll внутри bin/, game/, tf/, update/;
      * ini пишет только .ini/.cfg/.txt и не трогает bin/;
      * file копирует только в контентные каталоги (DATA_ROOTS)
        и не может создать .dll/.exe/.bat и т.п.
    strict=False оставлен для доверенных/локальных сценариев и старых пакетов.

    Бросает ManifestError.
    """
    if not isinstance(manifest, dict):
        raise ManifestError("manifest must be a JSON object")

    for key in ("id", "name", "version"):
        if not str(manifest.get(key, "")).strip():
            raise ManifestError(f"manifest field '{key}' is required")
    if manifest.get("format", spec.FORMAT_NAME) != spec.FORMAT_NAME:
        raise ManifestError(f"format must be '{spec.FORMAT_NAME}'")
    try:
        fmt_ver = int(manifest.get("format_version", 1))
    except (TypeError, ValueError):
        raise ManifestError("format_version must be an integer")
    if fmt_ver > spec.FORMAT_VERSION:
        raise ManifestError(
            f"package format v{fmt_ver} is newer than supported v{spec.FORMAT_VERSION}"
        )

    actions = manifest.get("actions")
    if not isinstance(actions, list) or not actions:
        raise ManifestError("'actions' must be a non-empty list")
    if len(actions) > MAX_ACTIONS:
        raise ManifestError(f"too many actions (max {MAX_ACTIONS})")

    allowed_types = {"bytes", "ini", "file"}
    for i, item in enumerate(actions):
        if not isinstance(item, dict):
            raise ManifestError(f"action #{i} must be an object")
        atype = str(item.get("type", ""))
        if atype not in allowed_types:
            raise ManifestError(
                f"action #{i}: unknown type '{atype}' (allowed: {sorted(allowed_types)})"
            )
        if atype == "bytes":
            if not item.get("file"):
                raise ManifestError(f"action #{i}: 'file' required")
            if not item.get("find") or not item.get("replace"):
                raise ManifestError(f"action #{i}: 'find'/'replace' required")
            old = parse_hex(str(item["find"]))
            new = parse_hex(str(item["replace"]))
            if len(old) != len(new):
                raise ManifestError(
                    f"action #{i}: len(find)={len(old)} != len(replace)={len(new)} — "
                    "PE size must not change"
                )
            if len(old) > 64:
                raise ManifestError(f"action #{i}: find/replace longer than 64 bytes")
            mx = item.get("max", 1)
            try:
                mx_i = int(mx)
            except (TypeError, ValueError):
                raise ManifestError(f"action #{i}: 'max' must be an integer")
            if not 1 <= mx_i <= MAX_BYTES_OCCURRENCES:
                raise ManifestError(
                    f"action #{i}: 'max' must be 1..{MAX_BYTES_OCCURRENCES}"
                )
            if len(str(item.get("id", ""))) > 64:
                raise ManifestError(f"action #{i}: 'id' too long")
        elif atype == "ini":
            for key in ("file", "section", "key"):
                if not item.get(key):
                    raise ManifestError(f"action #{i}: '{key}' required for ini")
            if len(str(item.get("value", ""))) > MAX_STRING_VALUE:
                raise ManifestError(f"action #{i}: 'value' too long")
        elif atype == "file":
            if not item.get("from") or not item.get("to"):
                raise ManifestError(f"action #{i}: 'from'/'to' required for file")
            fpath = safe_relpath(str(item["from"]))
            if not fpath.startswith(spec.FILES_DIR + "/"):
                raise ManifestError(
                    f"action #{i}: file 'from' must be inside '{spec.FILES_DIR}/'"
                )

    # Пути и расширения
    for i, item in enumerate(actions):
        atype = str(item.get("type", ""))
        if atype == "bytes":
            rp = safe_relpath(str(item["file"]))
            _require_allowed_path(rp, i)
            if strict:
                if not rp.lower().endswith(".dll"):
                    raise ManifestError(
                        f"action #{i}: bytes may target only .dll files (got '{rp}')"
                    )
                if not rp.startswith(("bin/", "game/", "tf/", "update/")):
                    raise ManifestError(
                        f"action #{i}: bytes target '{rp}' is outside patchable DLL roots"
                    )
        elif atype == "ini":
            rp = safe_relpath(str(item["file"]))
            _require_allowed_path(rp, i)
            if strict:
                if not rp.lower().endswith(INI_SUFFIXES):
                    raise ManifestError(
                        f"action #{i}: ini may target only {INI_SUFFIXES} (got '{rp}')"
                    )
                if rp.startswith("bin/"):
                    raise ManifestError(
                        f"action #{i}: ini must not rewrite files under bin/ ('{rp}')"
                    )
        elif atype == "file":
            dst = safe_relpath(str(item["to"]))
            _require_allowed_path(dst, i)
            if strict:
                if not dst.startswith(DATA_ROOTS):
                    raise ManifestError(
                        f"action #{i}: file destination '{dst}' is not a content directory "
                        f"({', '.join(DATA_ROOTS)})"
                    )
                if _has_binary_suffix(dst):
                    raise ManifestError(
                        f"action #{i}: file action may not write executable '{dst}'"
                    )

    targets = manifest.get("targets")
    if targets is not None:
        if not isinstance(targets, list):
            raise ManifestError("'targets' must be a list")
        for t in targets:
            if not isinstance(t, dict) or not t.get("file"):
                raise ManifestError("each target needs a 'file'")
            _require_allowed_path(safe_relpath(str(t["file"])), -1)


# --- Модель пакета -----------------------------------------------------------

@dataclass
class Action:
    index: int
    type: str
    file: str = ""
    find: bytes = b""
    replace: bytes = b""
    max_occurrences: int = 1
    section: str = ""
    key: str = ""
    value: str = ""
    src: str = ""
    dst: str = ""
    description: str = ""
    patch_id: str = ""


@dataclass
class Target:
    file: str
    sha256: str = ""


@dataclass
class PlannedAction:
    """Одно действие в предпросмотре (ничего не записано)."""

    index: int
    type: str
    file: str
    patch_id: str
    status: str = "apply"          # apply | already | error
    message: str = ""
    offsets: List[int] = field(default_factory=list)
    old_value: str = ""


@dataclass
class PreviewResult:
    actions: List[PlannedAction] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return any(a.status == "apply" for a in self.actions)

    @property
    def errors(self) -> List[PlannedAction]:
        return [a for a in self.actions if a.status == "error"]


@dataclass
class SfmptexPackage:
    path: str
    manifest: dict
    _zf: zipfile.ZipFile
    _file_bytes: int = 0
    strict: bool = True

    # --- фабрики ---

    @classmethod
    def open(cls, path: str, *, strict: bool = True) -> "SfmptexPackage":
        if not os.path.isfile(path):
            raise SfmptexError(f"package not found: {path}")
        try:
            zf = zipfile.ZipFile(path, "r")
        except zipfile.BadZipFile as exc:
            raise SfmptexError(f"not a valid .sfmptex (zip) archive: {exc}") from exc

        names = zf.namelist()
        if spec.MANIFEST_NAME not in names:
            zf.close()
            raise ManifestError(
                f"{spec.MANIFEST_NAME} missing — is this a .sfmptex package?"
            )

        total = sum(zi.file_size for zi in zf.infolist())
        if total > MAX_TOTAL_FILE_BYTES:
            zf.close()
            raise SfmptexError(
                f"package payload too large: {total} bytes (max {MAX_TOTAL_FILE_BYTES})"
            )

        try:
            raw = zf.read(spec.MANIFEST_NAME)
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            zf.close()
            raise SfmptexError(f"cannot read manifest: {exc}") from exc
        if len(raw) > spec.MAX_MANIFEST_BYTES:
            zf.close()
            raise ManifestError("manifest.json too large")

        try:
            manifest = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            zf.close()
            raise ManifestError(f"manifest.json is not valid JSON: {exc}") from exc
        if not isinstance(manifest, dict):
            zf.close()
            raise ManifestError("manifest.json must be a JSON object")

        pkg = cls(path=path, manifest=manifest, _zf=zf,
                  _file_bytes=total, strict=strict)
        pkg.validate_manifest()
        return pkg

    def close(self) -> None:
        try:
            self._zf.close()
        except Exception:
            pass

    def __enter__(self) -> "SfmptexPackage":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- метаданные ---

    @property
    def name(self) -> str:
        return str(self.manifest.get("name") or "?")

    @property
    def version(self) -> str:
        return str(self.manifest.get("version") or "0")

    @property
    def author(self) -> str:
        return str(self.manifest.get("author") or "?")

    @property
    def package_id(self) -> str:
        return str(self.manifest.get("id") or "?")

    @property
    def description(self) -> str:
        return str(self.manifest.get("description") or "")

    @property
    def is_official(self) -> bool:
        return str(self.manifest.get("source", "custom")) == "official"

    @property
    def actions(self) -> List[Action]:
        acts: List[Action] = []
        raw = self.manifest.get("actions")
        if not isinstance(raw, list):
            return acts
        for i, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            find = parse_hex(str(item.get("find", ""))) if item.get("find") else b""
            replace = parse_hex(str(item.get("replace", ""))) if item.get("replace") else b""
            acts.append(Action(
                index=i,
                type=str(item.get("type", "")),
                file=str(item.get("file", "")),
                find=find,
                replace=replace,
                max_occurrences=int(item.get("max", 1)),
                section=str(item.get("section", "")),
                key=str(item.get("key", "")),
                value=str(item.get("value", "")),
                src=str(item.get("from", "")),
                dst=str(item.get("to", "")),
                description=str(item.get("description", "")),
                patch_id=str(item.get("id", "")),
            ))
        return acts

    @property
    def targets(self) -> List[Target]:
        out: List[Target] = []
        raw = self.manifest.get("targets")
        if not isinstance(raw, list):
            return out
        for item in raw:
            if isinstance(item, dict) and item.get("file"):
                out.append(Target(
                    file=safe_relpath(str(item["file"])),
                    sha256=str(item.get("sha256", "")),
                ))
        return out

    # --- валидация ---

    def validate_manifest(self) -> None:
        """Валидный манифест — иначе ManifestError (любая SfmptexError маппится сюда)."""
        try:
            validate_manifest_dict(self.manifest, strict=self.strict)
        except ManifestError:
            raise
        except SfmptexError as exc:
            raise ManifestError(str(exc)) from exc

    def _read_member(self, relpath: str) -> bytes:
        try:
            return self._zf.read(relpath)
        except KeyError:
            raise SfmptexError(f"member missing in package: {relpath}")
        except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
            raise SfmptexError(f"cannot read member {relpath}: {exc}") from exc

    def validate(self, game_dir: str, log: Optional[LOG] = None) -> List[str]:
        """Проблемы, из-за которых пакет нельзя применять к этому SFM. [] — всё ок."""
        log = log or _default_log
        problems: List[str] = []
        gd = os.path.abspath(game_dir)

        if not os.path.isdir(gd):
            return [f"SFM directory not found: {gd}"]

        # targets: проверяем файлы и их sha256
        for t in self.targets:
            p = os.path.join(gd, t.file.replace("/", os.sep))
            if not os.path.isfile(p):
                problems.append(f"target missing: {t.file}")
                continue
            if t.sha256:
                actual = sha256_file(p)
                if actual.lower() != t.sha256.lower().replace(" ", ""):
                    problems.append(
                        f"target {t.file}: sha256 mismatch "
                        f"(expected {t.sha256[:12]}…, got {actual[:12]}…)"
                    )

        for act in self.actions:
            label = act.patch_id or f"#{act.index}"
            if act.type == "bytes":
                p = os.path.join(gd, act.file.replace("/", os.sep))
                if not os.path.isfile(p):
                    problems.append(f"[{label}] file missing: {act.file}")
                    continue
                try:
                    with open(p, "rb") as f:
                        data = f.read()
                except OSError as exc:
                    problems.append(f"[{label}] cannot read {act.file}: {exc}")
                    continue
                if act.find not in data and act.replace not in data:
                    problems.append(
                        f"[{label}] signature not found in {act.file} "
                        "(wrong SFM version or already patched differently)"
                    )
                elif act.find not in data and act.replace in data:
                    log(f"  [{label}] already applied")
            elif act.type == "ini":
                d = os.path.dirname(os.path.join(gd, act.file.replace("/", os.sep)))
                # каталог может ещё не существовать — это не ошибка
                del d
            elif act.type == "file":
                src_member = safe_relpath(act.src)
                try:
                    self._read_member(src_member)
                except SfmptexError as exc:
                    problems.append(f"[{label}] {exc}")

        return problems

    # --- предпросмотр (без записи) ---

    def preview(self, game_dir: str) -> "PreviewResult":
        """
        Показать, что будет сделано, ничего не меняя на диске.
        Используется редактором и подтверждением установки community-патча.
        """
        gd = os.path.abspath(game_dir)
        result = PreviewResult(problems=self.validate(gd))
        if not os.path.isdir(gd):
            return result

        for act in self.actions:
            label = act.patch_id or f"#{act.index}"
            plan = PlannedAction(
                index=act.index, type=act.type, file=act.file, patch_id=label
            )
            try:
                if act.type == "bytes":
                    p = os.path.join(gd, act.file.replace("/", os.sep))
                    if not os.path.isfile(p):
                        raise ApplyError(f"file missing: {act.file}")
                    with open(p, "rb") as f:
                        data = f.read()
                    offsets = []
                    start = 0
                    while len(offsets) < act.max_occurrences:
                        off = data.find(act.find, start)
                        if off < 0:
                            break
                        if data[off:off + len(act.replace)] != act.replace:
                            offsets.append(off)
                        start = off + 1
                    if offsets:
                        plan.status = "apply"
                        plan.offsets = offsets
                        plan.message = f"{len(offsets)} replacement(s)"
                    else:
                        plan.status = "already"
                        plan.message = "already applied or signature not found"
                elif act.type == "ini":
                    p = os.path.join(gd, act.file.replace("/", os.sep))
                    old = _read_text(p) if os.path.isfile(p) else ""
                    plan.status = "apply"
                    plan.message = (
                        f"{act.section} {act.key}={act.value}"
                        + ("" if os.path.isfile(p) else " (create file)")
                    )
                    plan.old_value = old and _read_ini_value(
                        old, act.section, act.key
                    )
                elif act.type == "file":
                    payload = self._read_member(safe_relpath(act.src))
                    plan.status = "apply"
                    plan.message = f"{act.src} -> {act.dst} ({len(payload)} bytes)"
                else:
                    plan.status = "error"
                    plan.message = f"unsupported action type: {act.type}"
            except SfmptexError as exc:
                plan.status = "error"
                plan.message = str(exc)
            result.actions.append(plan)

        return result

    # --- применение ---

    def apply(self, game_dir: str, log: Optional[LOG] = None,
              progress: Optional[Callable[[int, int], None]] = None) -> "ApplyResult":
        log = log or _default_log
        gd = os.path.abspath(game_dir)
        if not os.path.isdir(gd):
            raise SfmptexError(f"SFM directory not found: {gd}")

        problems = self.validate(gd, log=lambda _m: None)
        if problems:
            raise SfmptexError(
                "package cannot be applied:\n  " + "\n  ".join(problems[:10])
            )

        state_dir = _package_state_dir(gd, self.package_id)
        journal_path = os.path.join(state_dir, "journal.json")
        journal: dict = {"package": dict(self.manifest), "entries": []}
        if os.path.isfile(journal_path):
            try:
                with open(journal_path, encoding="utf-8") as f:
                    journal = json.load(f)
            except (OSError, json.JSONDecodeError):
                journal = {"package": dict(self.manifest), "entries": []}

        actions = self.actions
        result = ApplyResult(package_id=self.package_id, name=self.name,
                             version=self.version)

        for n, act in enumerate(actions):
            label = act.patch_id or f"#{act.index}"
            try:
                if act.type == "bytes":
                    entry = self._apply_bytes(gd, act, label, state_dir, log)
                elif act.type == "ini":
                    entry = self._apply_ini(gd, act, label, state_dir, log)
                elif act.type == "file":
                    entry = self._apply_file(gd, act, label, state_dir, log)
                else:
                    raise ApplyError(f"unsupported action type: {act.type}")
                journal["entries"].append(entry)
                # Журнал сохраняется после каждого действия: падение в середине
                # больше не оставляет установку без возможности отката.
                _write_journal(state_dir, journal, log)
                result.applied += 1
            except SfmptexError as exc:
                result.errors.append(f"[{label}] {exc}")
                log(f"  ERROR [{label}]: {exc}")
            if progress:
                progress(n + 1, len(actions))

        _write_journal(state_dir, journal, log)
        result.success = not result.errors
        return result

    def _apply_bytes(self, gd: str, act: Action, label: str, state_dir: str,
                     log: LOG) -> dict:
        if len(act.find) != len(act.replace):
            raise ApplyError(
                f"len(find)={len(act.find)} != len(replace)={len(act.replace)} — "
                "PE size must not change"
            )
        p = os.path.join(gd, act.file.replace("/", os.sep))
        with open(p, "rb") as f:
            data = f.read()

        offsets = []
        start = 0
        while True:
            i = data.find(act.find, start)
            if i < 0:
                break
            offsets.append(i)
            start = i + 1

        todo = []
        for off in offsets:
            if data[off: off + len(act.replace)] == act.replace:
                log(f"  [{label}] 0x{off:X}: already applied, skip")
                continue
            todo.append(off)
            if len(todo) >= act.max_occurrences:
                break

        if not todo:
            if act.replace not in data:
                raise ApplyError(
                    f"signature not found in {act.file} (wrong SFM version?)"
                )
            return {"type": "bytes", "file": act.file, "id": label, "done": 0}

        changed = bytearray(data)
        for off in todo:
            changed[off: off + len(act.find)] = act.replace
            log(f"  [{label}] 0x{off:X}: {len(act.find)} bytes -> patched")

        # бэкап оригинального файла в состояние пакета
        _backup_into_state(state_dir, act.file, data)
        _write_same_size(p, bytes(changed), len(data))

        return {
            "type": "bytes", "file": act.file, "id": label,
            "offsets": [hex(o) for o in todo],
            "find": act.find.hex(), "replace": act.replace.hex(),
            "done": len(todo),
        }

    def _apply_ini(self, gd: str, act: Action, label: str, state_dir: str, log: LOG) -> dict:
        if self.strict:
            if not act.file.lower().endswith(INI_SUFFIXES):
                raise ApplyError(
                    f"ini may target only {INI_SUFFIXES}: {act.file}"
                )
            if act.file.startswith("bin/"):
                raise ApplyError(f"ini must not rewrite files under bin/: {act.file}")
        p = os.path.join(gd, act.file.replace("/", os.sep))
        existed = os.path.isfile(p)
        original = _read_text(p) if existed else ""
        _backup_into_state_text(state_dir, act.file, original if existed else None)

        new_content = _upsert_ini_value(original, act.section, act.key, act.value)
        _ensure_parent_dir(p)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_content)
        log(f"  [{label}] {act.file} {act.section} {act.key}={act.value}"
            + (" (created)" if not existed else ""))
        return {"type": "ini", "file": act.file, "id": label,
                "section": act.section, "key": act.key, "value": act.value,
                "created": not existed}

    def _apply_file(self, gd: str, act: Action, label: str, state_dir: str, log: LOG) -> dict:
        if self.strict:
            if not act.dst.startswith(DATA_ROOTS):
                raise ApplyError(
                    f"file destination is not a content directory: {act.dst}"
                )
            if _has_binary_suffix(act.dst):
                raise ApplyError(
                    f"file action may not write executable: {act.dst}"
                )
        payload = self._read_member(safe_relpath(act.src))
        if len(payload) > MAX_FILE_ACTION_BYTES:
            raise ApplyError(
                f"file too large: {act.src} ({len(payload)} > {MAX_FILE_ACTION_BYTES})"
            )
        dst = os.path.join(gd, act.dst.replace("/", os.sep))
        if not _inside_game_dir(dst, gd):
            raise ApplyError(f"destination escapes SFM directory: {act.dst}")

        existed = os.path.isfile(dst)
        original = None
        if existed:
            with open(dst, "rb") as f:
                original = f.read()
            _backup_into_state(state_dir, act.dst, original)
        else:
            _backup_into_state(state_dir, act.dst, None)

        _ensure_parent_dir(dst)
        with open(dst, "wb") as f:
            f.write(payload)
        log(f"  [{label}] wrote {act.dst} ({len(payload)} bytes)"
            + (" (overwritten)" if existed else " (new)"))
        return {"type": "file", "file": act.dst, "id": label,
                "from": act.src, "existed": existed, "sha256": sha256_bytes(payload)}

    # --- откат ---

    def uninstall(self, game_dir: str, log: Optional[LOG] = None) -> "ApplyResult":
        log = log or _default_log
        gd = os.path.abspath(game_dir)
        state_dir = _package_state_dir(gd, self.package_id)
        journal_path = os.path.join(state_dir, "journal.json")

        result = ApplyResult(package_id=self.package_id, name=self.name,
                             version=self.version)
        if not os.path.isfile(journal_path):
            log("No installation journal found — nothing to uninstall.")
            result.success = True
            return result

        try:
            with open(journal_path, encoding="utf-8") as f:
                journal = json.load(f)
        except (OSError, json.JSONDecodeError) as exc:
            raise SfmptexError(f"cannot read journal: {exc}")

        for entry in reversed(journal.get("entries", [])):
            try:
                self._revert_entry(gd, state_dir, entry, log)
                result.applied += 1
            except SfmptexError as exc:
                result.errors.append(str(exc))
                log(f"  ERROR: {exc}")

        if not result.errors:
            try:
                os.remove(journal_path)
                log("Journal removed.")
            except OSError:
                pass
        result.success = not result.errors
        return result

    def _revert_entry(self, gd: str, state_dir: str, entry: dict, log: LOG) -> None:
        etype = entry.get("type")
        rel = str(entry.get("file", ""))
        if not rel:
            return
        p = os.path.join(gd, rel.replace("/", os.sep))
        backup = _state_backup_path(state_dir, rel)

        if etype == "file":
            if os.path.isfile(backup):
                shutil.copy2(backup, p)
                log(f"  restored file {rel}")
            else:
                if os.path.isfile(p):
                    os.remove(p)
                    log(f"  removed file {rel}")
            return

        if etype == "ini":
            if os.path.isfile(backup):
                with open(backup, encoding="utf-8") as f:
                    _write_text(p, f.read())
                log(f"  restored ini {rel}")
            elif entry.get("created") and os.path.isfile(p):
                os.remove(p)
                log(f"  removed created ini {rel}")
            return

        # bytes
        if os.path.isfile(backup):
            with open(backup, "rb") as f:
                _write_same_size(p, f.read(), os.path.getsize(backup))
            log(f"  restored bytes {rel}")
            return

        # бэкапа нет — вернуть по обратной замене
        find_hex = str(entry.get("replace", ""))
        repl_hex = str(entry.get("find", ""))
        if not find_hex or not repl_hex:
            return
        with open(p, "rb") as f:
            data = bytearray(f.read())
        old = bytes.fromhex(find_hex)
        new = bytes.fromhex(repl_hex)
        count = 0
        i = 0
        while True:
            j = data.find(old, i)
            if j < 0:
                break
            data[j: j + len(old)] = new
            i = j + len(new)
            count += 1
        if count:
            _write_same_size(p, bytes(data), len(data))
            log(f"  reverted {count} change(s) in {rel}")


# --- INI ---------------------------------------------------------------------

def _read_ini_value(content: str, section: str, key: str) -> str:
    """Текущее значение ключа в секции (для предпросмотра). '' если нет."""
    sec = section.strip()
    if not sec.startswith("["):
        sec = f"[{sec}"
        if not sec.endswith("]"):
            sec += "]"
    in_section = False
    for raw in (content or "").splitlines():
        stripped = raw.strip()
        if stripped.lower() == sec.lower():
            in_section = True
            continue
        if in_section and stripped.startswith("[") and stripped.endswith("]"):
            return ""
        if in_section and "=" in stripped and not stripped.startswith(";"):
            k, v = stripped.split("=", 1)
            if k.strip().lower() == key.lower():
                return v.strip()
    return ""


def _upsert_ini_value(content: str, section: str, key: str, value: str) -> str:
    sec = section.strip()
    if not sec.startswith("["):
        sec = f"[{sec}"
        if not sec.endswith("]"):
            sec += "]"
    lines = content.splitlines() if content else []
    out: List[str] = []
    in_section = False
    seen_key = False
    section_found = False

    for raw in lines:
        stripped = raw.strip()
        if stripped.lower() == sec.lower():
            in_section = True
            section_found = True
            out.append(raw)
            continue
        if in_section and stripped.startswith("[") and stripped.endswith("]"):
            if not seen_key:
                out.append(f"{key}={value}")
                seen_key = True
            in_section = False
            out.append(raw)
            continue
        if in_section and "=" in stripped and not stripped.startswith(";"):
            k = stripped.split("=", 1)[0].strip()
            if k.lower() == key.lower():
                if not seen_key:
                    out.append(f"{key}={value}")
                    seen_key = True
                continue
        out.append(raw)

    if in_section and not seen_key:
        out.append(f"{key}={value}")
        seen_key = True
    if not section_found:
        if out and out[-1].strip():
            out.append("")
        out.append(sec)
        out.append(f"{key}={value}")
    return "\n".join(out) + "\n"


# --- файловые утилиты --------------------------------------------------------

def _package_state_dir(game_dir: str, package_id: str) -> str:
    safe_id = "".join(
        ch if (ch.isalnum() or ch in "-_.") else "_" for ch in package_id
    ) or "unknown"
    return os.path.join(game_dir, "bin", "backups", "sfmptlib", safe_id)


def _write_journal(state_dir: str, journal: dict, log: Optional[LOG] = None) -> None:
    """Атомарно сохранить журнал установки (tmp + replace)."""
    try:
        os.makedirs(state_dir, exist_ok=True)
        path = os.path.join(state_dir, "journal.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(journal, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        if log:
            log(f"  WARNING: cannot write journal: {exc}")


def _require_allowed_path(relpath: str, action_index: int) -> None:
    """
    Путь внутри каталога SFM: либо под одним из ALLOWED_ROOTS (bin/, game/, ...),
    либо файл прямо в корне (ReShade.ini, autoexec.cfg и т.п.).
    Категорически запрещены: вне корня SFM, .. и т.п. уже отсечены safe_relpath.
    """
    if relpath.startswith(ALLOWED_ROOTS):
        return
    if "/" not in relpath:  # файл в корне каталога game — ок
        return
    who = f"action #{action_index}" if action_index >= 0 else "targets"
    raise ManifestError(
        f"{who}: path '{relpath}' outside allowed roots {list(ALLOWED_ROOTS)}"
    )


def _state_backup_path(state_dir: str, relpath: str) -> str:
    rel = relpath.replace("/", os.sep).lstrip("\\/")
    p = os.path.normpath(os.path.join(state_dir, "files", rel))
    base = os.path.normpath(state_dir)
    if not p.startswith(base + os.sep) and p != base:
        raise SfmptexError(f"bad backup path: {relpath}")
    return p


def _ensure_parent_dir(path: str) -> None:
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)


def _backup_into_state(state_dir: str, relpath: str, data: Optional[bytes]) -> None:
    """Сохраняет оригинальное содержимое (None = файла не было)."""
    b = _state_backup_path(state_dir, relpath)
    if os.path.isfile(b):
        return  # самый первый оригинал важнее
    _ensure_parent_dir(b)
    if data is None:
        with open(b + ".absent", "w", encoding="utf-8") as f:
            f.write("this file did not exist before package install\n")
    else:
        with open(b, "wb") as f:
            f.write(data)


def _backup_into_state_text(state_dir: str, relpath: str, text: Optional[str]) -> None:
    b = _state_backup_path(state_dir, relpath)
    if os.path.isfile(b):
        return
    _ensure_parent_dir(b)
    if text is None:
        with open(b + ".absent", "w", encoding="utf-8") as f:
            f.write("this file did not exist before package install\n")
    else:
        with open(b, "w", encoding="utf-8", newline="") as f:
            f.write(text)


def _write_same_size(path: str, data: bytes, expected_size: int) -> None:
    if len(data) != expected_size:
        raise ApplyError(
            f"internal error: buffer size {len(data)} != expected {expected_size} for {path}"
        )
    with open(path, "rb+") as f:
        f.seek(0)
        f.write(data)
        f.truncate(expected_size)
    if os.path.getsize(path) != expected_size:
        raise ApplyError(f"file size changed after write: {path}")


def _read_text(path: str) -> str:
    # utf-8-sig: не тащим BOM в значение ключа при перезаписи.
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def _write_text(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _inside_game_dir(abs_path: str, game_dir: str) -> bool:
    try:
        ap = os.path.realpath(abs_path)
        gd = os.path.realpath(game_dir)
    except Exception:
        return False
    gd = gd.rstrip("\\/")
    return ap == gd or ap.startswith(gd + os.sep)


def uninstall_package(game_dir: str, package_id: str) -> ApplyResult:
    """Откат пакета по его id без открытия .sfmptex-файла."""
    safe_id = "".join(
        ch if (ch.isalnum() or ch in "-_.") else "_" for ch in package_id
    ) or "unknown"
    state_dir = _package_state_dir(game_dir, safe_id)
    journal_path = os.path.join(state_dir, "journal.json")
    result = ApplyResult(package_id=package_id)
    if not os.path.isfile(journal_path):
        result.errors.append(f"no journal for package id '{package_id}'")
        return result
    try:
        with open(journal_path, encoding="utf-8") as f:
            journal = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        result.errors.append(f"cannot read journal: {exc}")
        return result
    for entry in reversed(journal.get("entries", [])):
        try:
            _revert_entry_standalone(gd=game_dir, state_dir=state_dir, entry=entry)
            result.applied += 1
        except SfmptexError as exc:
            result.errors.append(str(exc))
    if not result.errors:
        try:
            os.remove(journal_path)
        except OSError:
            pass
    result.success = not result.errors
    return result


def _revert_entry_standalone(gd: str, state_dir: str, entry: dict) -> None:
    """Откат одной записи журнала без объекта пакета."""
    etype = str(entry.get("type", ""))
    rel = str(entry.get("file", ""))
    if not rel:
        return
    p = os.path.join(gd, rel.replace("/", os.sep))
    backup = _state_backup_path(state_dir, rel)

    if etype == "file":
        if os.path.isfile(backup):
            shutil.copy2(backup, p)
        elif os.path.isfile(p):
            os.remove(p)
        return

    if etype == "ini":
        if os.path.isfile(backup):
            with open(backup, encoding="utf-8") as f:
                _write_text(p, f.read())
        elif entry.get("created") and os.path.isfile(p):
            os.remove(p)
        return

    if os.path.isfile(backup):
        with open(backup, "rb") as f:
            data = f.read()
        _write_same_size(p, data, len(data))
        return

    find_hex = str(entry.get("replace", ""))
    repl_hex = str(entry.get("find", ""))
    if not find_hex or not repl_hex:
        return
    with open(p, "rb") as f:
        data = bytearray(f.read())
    old = bytes.fromhex(find_hex)
    new = bytes.fromhex(repl_hex)
    i = 0
    while True:
        j = data.find(old, i)
        if j < 0:
            break
        data[j: j + len(old)] = new
        i = j + len(new)
    _write_same_size(p, bytes(data), len(data))


@dataclass
class ApplyResult:
    package_id: str = ""
    name: str = ""
    version: str = ""
    applied: int = 0
    errors: List[str] = field(default_factory=list)
    success: bool = False


# --- сборка пакета -----------------------------------------------------------

def create_package(manifest_text: str, base_dir: str, out_path: str) -> int:
    """
    Собирает .sfmptex из текста manifest.json и каталога с файлами.
    Все файлы из actions типа "file" берутся из base_dir/<from>.
    Возвращает число запакованных файлов. Проверяет манифест перед упаковкой.
    """
    try:
        manifest = json.loads(manifest_text)
    except json.JSONDecodeError as exc:
        raise SfmptexError(f"manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict):
        raise SfmptexError("manifest.json must be a JSON object")

    # Валидируем до упаковки: битый манифест не должен попасть в .sfmptex.
    validate_manifest_dict(manifest, strict=True)

    members: List[Tuple[str, bytes]] = []
    members.append((spec.MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False,
                                                    indent=2).encode("utf-8")))

    actions = manifest.get("actions")
    if not isinstance(actions, list):
        raise SfmptexError("'actions' must be a list")
    seen: set = set()
    for item in actions:
        if not isinstance(item, dict):
            continue
        if str(item.get("type", "")) == "file":
            rel = safe_relpath(str(item.get("from", "")))
            if rel in seen:
                continue
            seen.add(rel)
            src = os.path.join(base_dir, rel.replace("/", os.sep))
            if not os.path.isfile(src):
                raise SfmptexError(f"file action source missing: {src}")
            with open(src, "rb") as f:
                members.append((rel, f.read()))

    total = sum(len(d) for _, d in members)
    if total > MAX_TOTAL_FILE_BYTES:
        raise SfmptexError("package payload too large")

    _ensure_parent_dir(out_path)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members:
            zf.writestr(name, data)
    return len(members) - 1

