# -*- coding: utf-8 -*-
"""
Custom patch editor: forms + manifest.json -> validate -> preview -> .sfmptex.

This is not a runtime: the editor only assembles declarative packages through
sfmptlib. No Python/JS from a patch is ever executed.

Features:
  * Metadata / Actions / JSON / Preview tabs
  * Structured action forms (bytes, ini, file) with live hex validation
  * Built-in templates for the bundled engine patches
  * Fill target sha256 from the current SFM installation
  * Preview against the real SFM files without writing anything
  * Open/save manifest.json, build .sfmptex with payload files
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from .styles import (
    ACCENT, BG, BG_HOVER, BG_INPUT, BG_SECONDARY, BORDER, ERROR, FG, FG_DIM,
    FONT_BUTTON, FONT_LABEL, FONT_SECTION, FONT_SMALL, FONT_TINY, PADDING,
    SUCCESS, WARNING, apply_dark_theme, make_button,
)

_SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from sfmptlib import (  # noqa: E402
    SfmptexError,
    SfmptexPackage,
    create_package,
    validate_manifest_dict,
)

# (type, file, summary) per action row for the list widget
TEMPLATE_SIGNATURES: dict[str, dict] = {
    "Shadowed lights 8 -> 70 (ifm.dll)": {
        "type": "bytes",
        "file": "bin/tools/ifm.dll",
        "id": "shadowed_lights_70",
        "find": "83 F8 08 7E 2C 6A 08",
        "replace": "83 F8 46 7E 2C 6A 46",
        "max": 1,
        "description": "Raise the SFM shadowed-lights limit to 70",
    },
    "Hunk cap 512 MB -> 2 GB (engine.dll)": {
        "type": "bytes",
        "file": "bin/engine.dll",
        "id": "hunk_map_cap",
        "find": "3D 00 00 00 20",
        "replace": "3D 00 00 00 80",
        "max": 1,
        "description": "Engine hunk cap for map loads",
    },
    "FCVAR_CHEAT bypass (engine.dll)": {
        "type": "bytes",
        "file": "bin/engine.dll",
        "id": "fcvar_cheat",
        "find": "F7 46 0C 00 40 00 00 74 14",
        "replace": "B8 01 00 00 00 EB 18 90 90",
        "max": 1,
        "description": "Allow cheat-flagged concommands in SFM",
    },
    "ReShade proxy ini": {
        "type": "ini",
        "file": "ReShade.ini",
        "section": "[PROXY]",
        "key": "EnableProxyLibrary",
        "value": "1",
        "id": "reshade_proxy",
        "description": "Enable the ReShade -> DXVK proxy chain",
    },
}


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm(rel: str) -> str:
    return rel.replace("\\", "/").strip("/")


def _hex_len_error(find: str, replace: str) -> str:
    def clean(v: str) -> bytes:
        s = "".join(ch for ch in v if ch not in " ,\t\r\n-")
        return bytes.fromhex(s)

    try:
        a = clean(find)
    except ValueError:
        return "find: invalid hex"
    try:
        b = clean(replace)
    except ValueError:
        return "replace: invalid hex"
    if not a:
        return "find: empty"
    if len(a) != len(b):
        return f"length mismatch: {len(a)} vs {len(b)} bytes"
    return ""


class ActionForm(tk.Toplevel):
    """Modal editor for a single manifest action."""

    def __init__(self, master, action: Optional[dict], on_save) -> None:
        super().__init__(master)
        self.title("Edit action" if action else "New action")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.grab_set()
        self._on_save = on_save
        self._action = dict(action) if action else {"type": "bytes"}
        self._build()

    def _row(self, label: str, value: str = "", width: int = 60):
        f = tk.Frame(self, bg=BG)
        f.pack(fill=tk.X, padx=12, pady=4)
        tk.Label(f, text=label, font=FONT_SMALL, bg=BG, fg=FG_DIM,
                 width=14, anchor=tk.W).pack(side=tk.LEFT)
        var = tk.StringVar(value=value)
        entry = tk.Entry(f, textvariable=var, font=FONT_LABEL, bg=BG_INPUT,
                         fg=FG, insertbackground=FG, relief=tk.FLAT, width=width,
                         highlightbackground=BORDER, highlightthickness=1)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        return var

    def _build(self) -> None:
        a = self._action
        tk.Label(self, text=f"{a.get('type', 'bytes')} action",
                 font=FONT_SECTION, bg=BG, fg=ACCENT).pack(anchor=tk.W,
                                                           padx=12, pady=(10, 0))
        self.id_var = self._row("id", a.get("id", ""))
        self.desc_var = self._row("description", a.get("description", ""))
        atype = a.get("type", "bytes")

        if atype == "bytes":
            self.file_var = self._row("file", a.get("file", "bin/engine.dll"))
            self.find_var = self._row("find (hex)", a.get("find", ""))
            self.repl_var = self._row("replace (hex)", a.get("replace", ""))
            self.max_var = self._row("max", str(a.get("max", 1)), width=6)
            self.hint = tk.Label(self, text="", font=FONT_TINY, bg=BG, fg=FG_DIM)
            self.hint.pack(anchor=tk.W, padx=12, pady=(0, 4))
            for v in (self.find_var, self.repl_var):
                v.trace_add("write", lambda *_: self._check_lens())
            self._check_lens()
        elif atype == "ini":
            self.file_var = self._row("file", a.get("file", "game/cfg/file.cfg"))
            self.section_var = self._row("section", a.get("section", "[MAIN]"))
            self.key_var = self._row("key", a.get("key", ""))
            self.value_var = self._row("value", a.get("value", ""))
        else:  # file
            self.from_var = self._row("from", a.get("from", "files/name.ext"))
            self.to_var = self._row("to", a.get("to", "platform/cfg/name.ext"))

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill=tk.X, padx=12, pady=10)
        make_button(buttons, "Save", command=self._save, kind="primary",
                    pady=3).pack(side=tk.LEFT)
        make_button(buttons, "Cancel", command=self.destroy, kind="ghost",
                    pady=3).pack(side=tk.LEFT, padx=(8, 0))

    def _check_lens(self) -> None:
        err = _hex_len_error(self.find_var.get(), self.repl_var.get())
        self.hint.config(text=err or "ok: equal-length in-place replacement",
                         fg=ERROR if err else SUCCESS)

    def _save(self) -> None:
        a = {"type": self._action.get("type", "bytes"),
             "id": self.id_var.get().strip(),
             "description": self.desc_var.get().strip()}
        atype = a["type"]
        if atype == "bytes":
            err = _hex_len_error(self.find_var.get(), self.repl_var.get())
            if err:
                messagebox.showerror("Action", err, parent=self)
                return
            a.update(file=self.file_var.get().strip(),
                     find=self.find_var.get().strip(),
                     replace=self.repl_var.get().strip())
            try:
                a["max"] = max(1, min(64, int(self.max_var.get())))
            except ValueError:
                a["max"] = 1
        elif atype == "ini":
            a.update(file=self.file_var.get().strip(),
                     section=self.section_var.get().strip(),
                     key=self.key_var.get().strip(),
                     value=self.value_var.get())
        else:
            a.update(_from=self.from_var.get().strip(),
                     to=self.to_var.get().strip())
            a["from"] = a.pop("_from")
        self._on_save(a)
        self.destroy()


class PackageEditor:
    def __init__(self, parent: tk.Widget, game_dir: str = "") -> None:
        self.game_dir = game_dir
        self.base_dir = ""
        self.win = tk.Toplevel(parent)
        self.win.title("SFM patch package editor")
        self.win.geometry("980x720")
        self.win.configure(bg=BG)
        try:
            apply_dark_theme(self.win)
        except tk.TclError:
            pass
        self._actions: list[dict] = []
        self._build()
        self._sync_from_forms()

    # ------------------------------------------------------------------ ui

    def _build(self) -> None:
        header = tk.Frame(self.win, bg=BG)
        header.pack(fill=tk.X, padx=PADDING, pady=(PADDING, 4))
        tk.Label(header, text="Custom patch editor", font=("Segoe UI", 14, "bold"),
                 bg=BG, fg=FG).pack(side=tk.LEFT)
        tk.Label(header, text="manifest.json · bytes / ini / file · .sfmptex",
                 font=FONT_SMALL, bg=BG, fg=FG_DIM).pack(side=tk.LEFT, padx=(10, 0))

        self.notebook = ttk.Notebook(self.win, style="App.TNotebook")
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=PADDING, pady=6)

        meta_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(meta_tab, text="  Metadata  ")
        self._build_meta(meta_tab)

        actions_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(actions_tab, text="  Actions  ")
        self._build_actions(actions_tab)

        json_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(json_tab, text="  Manifest JSON  ")
        self._build_json(json_tab)

        preview_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(preview_tab, text="  Preview  ")
        self._build_preview(preview_tab)

        footer = tk.Frame(self.win, bg=BG, padx=PADDING, pady=PADDING)
        footer.pack(fill=tk.X)
        self.status = tk.Label(footer, text="Ready", font=FONT_SMALL, bg=BG,
                               fg=FG_DIM)
        self.status.pack(side=tk.RIGHT)
        make_button(footer, "Build .sfmptex", self.build, kind="primary").pack(
            side=tk.RIGHT, padx=(0, 8))
        make_button(footer, "Validate", self.validate, kind="secondary").pack(
            side=tk.RIGHT, padx=(0, 8))
        make_button(footer, "Close", self.win.destroy, kind="ghost").pack(
            side=tk.LEFT)

    def _build_meta(self, tab: tk.Frame) -> None:
        grid = tk.Frame(tab, bg=BG)
        grid.pack(fill=tk.X, pady=PADDING)
        self.meta_vars: dict[str, tk.StringVar] = {}
        defaults = {
            "id": "com.yourname.my-patch",
            "name": "My Patch",
            "version": "1.0.0",
            "author": "yourname",
            "homepage": "https://github.com/yourname/your-repo",
            "min_patcher_version": "4.0.0",
        }
        for i, (key, value) in enumerate(defaults.items()):
            r, c = divmod(i, 2)
            cell = tk.Frame(grid, bg=BG)
            cell.grid(row=r, column=c, sticky="ew", padx=6, pady=4)
            grid.grid_columnconfigure(c, weight=1)
            tk.Label(cell, text=key, font=FONT_SMALL, bg=BG,
                     fg=FG_DIM).pack(anchor=tk.W)
            var = tk.StringVar(value=value)
            tk.Entry(cell, textvariable=var, font=FONT_LABEL, bg=BG_INPUT,
                     fg=FG, insertbackground=FG, relief=tk.FLAT,
                     highlightbackground=BORDER, highlightthickness=1
                     ).pack(fill=tk.X, pady=(2, 0), ipady=3)
            self.meta_vars[key] = var
        cell = tk.Frame(grid, bg=BG)
        cell.grid(row=3, column=0, columnspan=2, sticky="ew", padx=6, pady=4)
        tk.Label(cell, text="description", font=FONT_SMALL, bg=BG,
                 fg=FG_DIM).pack(anchor=tk.W)
        self.desc_text = tk.Text(cell, height=3, font=FONT_LABEL, bg=BG_INPUT,
                                 fg=FG, insertbackground=FG, relief=tk.FLAT, wrap=tk.WORD,
                                 highlightbackground=BORDER, highlightthickness=1)
        self.desc_text.insert("1.0", "What this patch changes")
        self.desc_text.pack(fill=tk.X, pady=(2, 0))

    def _build_actions(self, tab: tk.Frame) -> None:
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill=tk.X, pady=(PADDING, 4))
        make_button(bar, "+ bytes", lambda: self._edit("bytes"), kind="secondary",
                    small=True).pack(side=tk.LEFT)
        make_button(bar, "+ ini", lambda: self._edit("ini"), kind="secondary",
                    small=True).pack(side=tk.LEFT, padx=(4, 0))
        make_button(bar, "+ file", lambda: self._edit("file"), kind="secondary",
                    small=True).pack(side=tk.LEFT, padx=(4, 0))
        tk.Label(bar, text="Templates:", font=FONT_SMALL, bg=BG,
                 fg=FG_DIM).pack(side=tk.LEFT, padx=(14, 4))
        self.template_var = tk.StringVar()
        menu = ttk.Combobox(bar, textvariable=self.template_var, state="readonly",
                            width=34, values=list(TEMPLATE_SIGNATURES))
        menu.pack(side=tk.LEFT)
        make_button(bar, "Insert", self._insert_template, kind="secondary",
                    small=True).pack(side=tk.LEFT, padx=(4, 0))
        make_button(bar, "Fill target sha256 from SFM", self._fill_hashes,
                    kind="secondary", small=True).pack(side=tk.RIGHT)

        self.tree = ttk.Treeview(
            tab, columns=("type", "target", "info"), show="headings",
            style="App.Treeview", selectmode="browse")
        for col, text, width in (("type", "Type", 70), ("target", "File", 280),
                                 ("info", "Details", 420)):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=tk.W)
        self.tree.pack(fill=tk.BOTH, expand=True, pady=4)
        self.tree.bind("<Double-1>", lambda _e: self._edit_selected())

        row = tk.Frame(tab, bg=BG)
        row.pack(fill=tk.X, pady=(0, PADDING))
        make_button(row, "Edit", self._edit_selected, kind="secondary",
                    small=True).pack(side=tk.LEFT)
        make_button(row, "Remove", self._remove_selected, kind="danger",
                    small=True).pack(side=tk.LEFT, padx=(4, 0))
        make_button(row, "Move up", lambda: self._move(-1), kind="ghost",
                    small=True).pack(side=tk.LEFT, padx=(10, 0))
        make_button(row, "Move down", lambda: self._move(1), kind="ghost",
                    small=True).pack(side=tk.LEFT)
        self.files_btn = make_button(row, "Files folder…", self._choose_base,
                                     kind="ghost", small=True)
        self.files_btn.pack(side=tk.RIGHT)
        self.base_label = tk.Label(row, text="payload folder: not selected",
                                   font=FONT_TINY, bg=BG, fg=FG_DIM)
        self.base_label.pack(side=tk.RIGHT, padx=(0, 8))

    def _build_json(self, tab: tk.Frame) -> None:
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill=tk.X, pady=(PADDING, 4))
        make_button(bar, "Regenerate from forms", self._sync_from_forms,
                    kind="secondary", small=True).pack(side=tk.LEFT)
        make_button(bar, "Apply JSON -> forms", self._sync_from_text,
                    kind="secondary", small=True).pack(side=tk.LEFT, padx=(6, 0))
        make_button(bar, "Open manifest.json…", self._open_manifest,
                    kind="ghost", small=True).pack(side=tk.LEFT, padx=(6, 0))
        make_button(bar, "Save manifest.json…", self._save_manifest,
                    kind="ghost", small=True).pack(side=tk.LEFT, padx=(6, 0))
        self.json_text = tk.Text(tab, font=("Consolas", 9), bg=BG_INPUT, fg=FG,
                                 insertbackground=FG, relief=tk.FLAT, wrap=tk.NONE,
                                 undo=True,
                                 highlightbackground=BORDER, highlightthickness=1)
        self.json_text.pack(fill=tk.BOTH, expand=True, pady=(0, PADDING))
        # back-compat alias (tests / external code used .text)
        self.text = self.json_text

    def _build_preview(self, tab: tk.Frame) -> None:
        bar = tk.Frame(tab, bg=BG)
        bar.pack(fill=tk.X, pady=(PADDING, 4))
        make_button(bar, "Preview against SFM", self.preview, kind="primary",
                    small=True).pack(side=tk.LEFT)
        tk.Label(bar, text=f"SFM: {self.game_dir or 'not detected'}",
                 font=FONT_TINY, bg=BG, fg=FG_DIM).pack(side=tk.LEFT, padx=(10, 0))
        self.preview_text = tk.Text(tab, font=("Consolas", 9), bg=BG_INPUT,
                                    fg=FG, relief=tk.FLAT, state=tk.DISABLED,
                                    highlightbackground=BORDER, highlightthickness=1)
        self.preview_text.pack(fill=tk.BOTH, expand=True, pady=(0, PADDING))
        for tag, color in (("ok", SUCCESS), ("warn", WARNING), ("err", ERROR),
                           ("dim", FG_DIM)):
            self.preview_text.tag_config(tag, foreground=color)

    # ------------------------------------------------------------- model

    def _manifest(self) -> dict:
        description = self.desc_text.get("1.0", tk.END).strip()
        manifest = {
            "format": "sfmptex",
            "format_version": 1,
            "min_patcher_version": "4.0.0",
            "description": description,
            "targets": [],
            "actions": [dict(a) for a in self._actions],
        }
        for key, var in self.meta_vars.items():
            manifest[key] = var.get().strip()
        seen = set()
        for action in self._actions:
            file = _norm(action.get("file") or action.get("to") or "")
            if file and file not in seen and action.get("type") in ("bytes", "ini", "file"):
                seen.add(file)
        manifest["targets"] = [{"file": f} for f in sorted(seen)]
        return manifest

    def _sync_from_forms(self) -> None:
        text = json.dumps(self._manifest(), indent=2, ensure_ascii=False)
        self.json_text.delete("1.0", tk.END)
        self.json_text.insert("1.0", text + "\n")
        self._render_action_rows()

    def _sync_from_text(self) -> bool:
        raw = self.json_text.get("1.0", tk.END)
        try:
            manifest = json.loads(raw)
            validate_manifest_dict(manifest, strict=True)
        except (json.JSONDecodeError, SfmptexError) as exc:
            messagebox.showerror("Manifest", str(exc), parent=self.win)
            return False
        for key in self.meta_vars:
            self.meta_vars[key].set(str(manifest.get(key, "")))
        self.desc_text.delete("1.0", tk.END)
        self.desc_text.insert("1.0", str(manifest.get("description", "")))
        self._actions = [dict(a) for a in manifest.get("actions", [])]
        self._render_action_rows()
        self.status.config(text="JSON applied to forms", fg=SUCCESS)
        return True

    def _render_action_rows(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        for i, a in enumerate(self._actions):
            atype = a.get("type", "?")
            if atype == "bytes":
                info = f'{a.get("find", "")} -> {a.get("replace", "")} (max {a.get("max", 1)})'
                target = _norm(a.get("file", ""))
            elif atype == "ini":
                info = f'{a.get("section", "")} {a.get("key", "")} = {a.get("value", "")}'
                target = _norm(a.get("file", ""))
            else:
                info = f'{a.get("from", "")} -> {a.get("to", "")}'
                target = _norm(a.get("to", ""))
            self.tree.insert("", tk.END, iid=str(i),
                             values=(atype, target, info))

    # ------------------------------------------------------------ actions

    def _edit(self, atype: str, index: Optional[int] = None) -> None:
        action = self._actions[index] if index is not None else {"type": atype}

        def _save(new_action: dict) -> None:
            if index is None:
                self._actions.append(new_action)
            else:
                self._actions[index] = new_action
            self._sync_from_forms()

        ActionForm(self.win, action, _save)

    def _selected_index(self) -> Optional[int]:
        sel = self.tree.selection()
        if not sel:
            return None
        try:
            return int(sel[0])
        except ValueError:
            return None

    def _edit_selected(self) -> None:
        i = self._selected_index()
        if i is None:
            return
        self._edit(self._actions[i].get("type", "bytes"), index=i)

    def _remove_selected(self) -> None:
        i = self._selected_index()
        if i is None:
            return
        self._actions.pop(i)
        self._sync_from_forms()

    def _move(self, delta: int) -> None:
        i = self._selected_index()
        if i is None:
            return
        j = i + delta
        if 0 <= j < len(self._actions):
            self._actions[i], self._actions[j] = self._actions[j], self._actions[i]
            self._sync_from_forms()
            self.tree.selection_set(str(j))

    def _insert_template(self) -> None:
        name = self.template_var.get()
        if name not in TEMPLATE_SIGNATURES:
            return
        self._actions.append(dict(TEMPLATE_SIGNATURES[name]))
        self._sync_from_forms()
        self.status.config(text=f"template inserted: {name}", fg=SUCCESS)

    def _choose_base(self) -> None:
        path = filedialog.askdirectory(
            title="Select folder containing payload files (files/...)")
        if path:
            self.base_dir = path
            self.base_label.config(text=f"payload folder: {path}")

    def _fill_hashes(self) -> None:
        if not self.game_dir:
            messagebox.showwarning("SFM", "SFM directory is not set.",
                                   parent=self.win)
            return
        manifest = self._manifest()
        targets = []
        missing = []
        for t in manifest.get("targets", []):
            file = _norm(t.get("file", ""))
            path = os.path.join(self.game_dir, *file.split("/"))
            if os.path.isfile(path):
                targets.append({"file": file, "sha256": _sha256_file(path)})
            else:
                targets.append({"file": file, "sha256": ""})
                missing.append(file)
        manifest["targets"] = targets
        text = json.dumps(manifest, indent=2, ensure_ascii=False)
        self.json_text.delete("1.0", tk.END)
        self.json_text.insert("1.0", text + "\n")
        self.status.config(
            text=f"targets: {len(targets) - len(missing)} hashed, {len(missing)} missing",
            fg=SUCCESS if not missing else WARNING)

    # ------------------------------------------------------------ outputs

    def _parse(self) -> dict:
        raw = self.json_text.get("1.0", tk.END)
        try:
            manifest = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SfmptexError(
                f"JSON error at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc
        validate_manifest_dict(manifest, strict=True)
        return manifest

    def validate(self) -> bool:
        try:
            manifest = self._parse()
        except SfmptexError as exc:
            self.status.config(text="INVALID", fg=ERROR)
            messagebox.showerror("Manifest", str(exc), parent=self.win)
            return False
        self.status.config(
            text=f"OK · {len(manifest.get('actions', []))} action(s)", fg=SUCCESS)
        return True

    def preview(self) -> None:
        out = self.preview_text
        out.config(state=tk.NORMAL)
        out.delete("1.0", tk.END)

        def line(text: str, tag: str = "dim") -> None:
            out.insert(tk.END, text + "\n", tag)

        if not self.game_dir:
            line("SFM directory is not set.", "err")
            out.config(state=tk.DISABLED)
            return
        try:
            manifest = self._parse()
        except SfmptexError as exc:
            line(f"Manifest invalid: {exc}", "err")
            out.config(state=tk.DISABLED)
            return

        tmp_dir = tempfile.mkdtemp(prefix="sfmptex_preview_")
        try:
            pkg_path = os.path.join(tmp_dir, "preview.sfmptex")
            create_package(json.dumps(manifest), self.base_dir or tmp_dir,
                           pkg_path)
            with SfmptexPackage.open(pkg_path) as pkg:
                plan = pkg.preview(self.game_dir)
                line(f"Package: {pkg.package_id} v{pkg.version}", "ok")
                line("")
                for action in plan.actions:
                    tag = {"planned": "ok", "already": "dim",
                           "skipped": "warn", "error": "err"}.get(
                               action.status, "warn")
                    line(f"[{action.patch_id}] {action.status}: "
                         f"{action.file} — {action.message}", tag)
                if plan.problems:
                    line("")
                    line("Problems:", "warn")
                    for problem in plan.problems:
                        line(f"  - {problem}", "warn")
                if not plan.actions and not plan.problems:
                    line("(no actions to preview)")
        except (SfmptexError, OSError) as exc:
            line(f"Preview failed: {exc}", "err")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        out.config(state=tk.DISABLED)

    def _open_manifest(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.win, title="Open manifest.json",
            filetypes=[("JSON", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig") as f:
                self.json_text.delete("1.0", tk.END)
                self.json_text.insert("1.0", json.dumps(json.load(f), indent=2,
                                                        ensure_ascii=False) + "\n")
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror("Open", str(exc), parent=self.win)
            return
        self.base_dir = os.path.dirname(os.path.abspath(path))
        self.base_label.config(text=f"payload folder: {self.base_dir}")
        self._sync_from_text()

    def _save_manifest(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.win, title="Save manifest.json",
            defaultextension=".json", filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(self.json_text.get("1.0", tk.END))
            self.status.config(text=f"saved: {path}", fg=SUCCESS)
        except OSError as exc:
            messagebox.showerror("Save", str(exc), parent=self.win)

    def build(self) -> None:
        if not self.validate():
            return
        out_path = filedialog.asksaveasfilename(
            parent=self.win, title="Save .sfmptex",
            defaultextension=".sfmptex",
            filetypes=[("SFM patch package", "*.sfmptex"), ("All files", "*.*")])
        if not out_path:
            return
        try:
            base = self.base_dir or os.getcwd()
            count = create_package(self.json_text.get("1.0", tk.END), base,
                                   out_path)
        except (SfmptexError, OSError) as exc:
            self.status.config(text="BUILD FAILED", fg=ERROR)
            messagebox.showerror("Build", str(exc), parent=self.win)
            return
        self.status.config(text=f"Built: {out_path}", fg=SUCCESS)
        messagebox.showinfo(
            "Built",
            f"Package created:\n{out_path}\n\nPayload files: {count}",
            parent=self.win,
        )
