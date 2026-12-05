# -*- coding: utf-8 -*-
"""
Community package submission dialog.

This is the "upload a package to the community" editor — deliberately different
from the technical Patch Editor in the header. Here the author configures the
catalog-facing metadata that the browsing list and details pane show:
  * name, nick (author), version, description, homepage
  * the built .sfmptex package file
  * an optional icon image (shows up in the community browser)

The dialog reads the metadata straight out of the chosen .sfmptex (id, name,
version, author, description) so the author does not retype it, then writes the
catalog repo layout:
    patches/<id>/manifest.json
    patches/<id>/catalog.json        (trust: unverified by default)
    patches/<id>/icon.png|icon.jpg    (optional)
    dist/<name>-<version>.sfmptex     (built asset, ready for the GitHub release)

No Python/JS from a patch is executed here; the source .sfmptex is only read for
its manifest metadata and copied verbatim into the submission folder.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional

from .styles import (
    ACCENT, BG, BG_INPUT, BG_SECONDARY, BORDER, ERROR, FG, FG_DIM,
    FONT_LABEL, FONT_SECTION, FONT_SMALL, FONT_TINY, SUCCESS, WARNING,
    make_button,
)

_SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from sfmptlib import (  # noqa: E402
    SfmptexError,
    SfmptexPackage,
    validate_manifest_dict,
)

_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def _safe_id(value: str) -> str:
    value = value.strip().replace("\\", "/").split("/")[-1]
    out = []
    for ch in value:
        if ch.isalnum() or ch in "-._":
            out.append(ch)
    return "".join(out)


class CommunityUploadDialog(tk.Toplevel):
    """Modal "prepare a community package" form."""

    def __init__(self, master, game_dir: str = "") -> None:
        super().__init__(master)
        self.title("Community package")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.game_dir = game_dir
        # Корневое окно для планирования задач (root.after) из фонового потока.
        self._root = self.winfo_toplevel()

        self.package_path = ""
        self.icon_path = ""
        self.meta = {}  # manifest read from the chosen .sfmptex

        self.name_var = tk.StringVar()
        self.author_var = tk.StringVar()
        self.version_var = tk.StringVar()
        self.homepage_var = tk.StringVar()
        self.desc_var = tk.StringVar()
        self.id_lbl = tk.StringVar(value="id: —")

        self._build()
        self.grab_set()
        self.transient(master)

    # ------------------------------------------------------------ UI

    def _field_row(self, parent, label, var):
        frame = tk.Frame(parent, bg=BG)
        tk.Label(frame, text=label, font=FONT_SMALL, bg=BG,
                 fg=FG_DIM, width=13, anchor=tk.W).pack(side=tk.LEFT)
        entry = tk.Entry(
            frame, textvariable=var, font=FONT_LABEL, bg=BG_INPUT, fg=FG,
            insertbackground=FG, relief=tk.FLAT,
            highlightbackground=BORDER, highlightcolor=ACCENT,
            highlightthickness=1,
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
        return frame

    def _build(self) -> None:
        intro = tk.Label(
            self, bg=BG, fg=FG_DIM, font=FONT_TINY, justify=tk.LEFT,
            wraplength=520,
            text="Publish your built patch to the community catalog. Pick the "
                 ".sfmptex file to auto-fill name, nick, version and description, "
                 "add an optional icon, then press Publish — GitHub opens for "
                 "the final confirmation.",
        )
        intro.pack(anchor=tk.W, padx=14, pady=(14, 8))

        tk.Label(self, text="Package file", font=FONT_SECTION,
                 bg=BG, fg=ACCENT).pack(anchor=tk.W, padx=14, pady=(4, 4))
        file_row = tk.Frame(self, bg=BG)
        file_row.pack(fill=tk.X, padx=14)
        self.file_label = tk.Label(file_row, text="no .sfmptex chosen",
                                   font=FONT_SMALL, bg=BG, fg=FG_DIM)
        self.file_label.pack(side=tk.LEFT)
        make_button(file_row, "Choose .sfmptex…", command=self._choose_package,
                    kind="secondary", small=True).pack(side=tk.LEFT, padx=(8, 0))
        make_button(file_row, "Edit / build new…",
                    command=self._open_editor, kind="ghost", small=True,
                    pady=3).pack(side=tk.LEFT, padx=(8, 0))
        self.package_status = tk.Label(self, text="", font=FONT_TINY,
                                       bg=BG, fg=SUCCESS)
        self.package_status.pack(anchor=tk.W, padx=14, pady=(4, 0))

        tk.Label(self, text="Catalog entry", font=FONT_SECTION,
                 bg=BG, fg=ACCENT).pack(anchor=tk.W, padx=14, pady=(10, 4))

        form = tk.Frame(self, bg=BG)
        form.pack(fill=tk.X, padx=14)
        self._field_row(form, "Name", self.name_var).pack(fill=tk.X, pady=2)
        self._field_row(form, "Nick (author)", self.author_var).pack(fill=tk.X, pady=2)
        self._field_row(form, "Version", self.version_var).pack(fill=tk.X, pady=2)
        self._field_row(form, "Homepage", self.homepage_var).pack(fill=tk.X, pady=2)
        self._field_row(form, "Description", self.desc_var).pack(fill=tk.X, pady=2)
        tk.Label(form, textvariable=self.id_lbl, font=FONT_TINY,
                 bg=BG, fg=FG_DIM).pack(anchor=tk.W, pady=(4, 0))

        tk.Label(self, text="Icon (optional)", font=FONT_SECTION,
                 bg=BG, fg=ACCENT).pack(anchor=tk.W, padx=14, pady=(10, 4))
        icon_row = tk.Frame(self, bg=BG)
        icon_row.pack(fill=tk.X, padx=14)
        self.icon_label = tk.Label(icon_row, text="no icon image",
                                   font=FONT_SMALL, bg=BG, fg=FG_DIM)
        self.icon_label.pack(side=tk.LEFT)
        make_button(icon_row, "Choose icon…", command=self._choose_icon,
                    kind="secondary", small=True).pack(side=tk.LEFT, padx=(8, 0))

        buttons = tk.Frame(self, bg=BG)
        buttons.pack(fill=tk.X, padx=14, pady=(12, 12))
        make_button(buttons, "Publish to catalog…", command=self._publish_click,
                    kind="primary").pack(side=tk.LEFT)
        make_button(buttons, "Close", command=self.destroy,
                    kind="ghost").pack(side=tk.LEFT, padx=(8, 0))
        self.status = tk.Label(self, text="", font=FONT_TINY, bg=BG, fg=FG_DIM)
        self.status.pack(anchor=tk.W, padx=14, pady=(0, 10))

        tk.Label(self, text="No token needed — you approve the PR in your browser.",
                 font=FONT_TINY, bg=BG, fg=SUCCESS
                 ).pack(anchor=tk.W, padx=14, pady=(0, 8))
        self._submission = None

    # ------------------------------------------------------------ actions

    def _open_editor(self) -> None:
        from .package_editor import PackageEditor
        editor = PackageEditor(self, game_dir=self.game_dir)
        editor.win.lift()

    def _choose_package(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Choose the built patch package",
            filetypes=[("SFM patch package", "*.sfmptex"), ("All files", "*.*")])
        if not path:
            return
        self._load_package(path)

    def _load_package(self, path: str) -> None:
        try:
            with SfmptexPackage.open(path) as pkg:
                self.meta = dict(pkg.manifest)
        except (SfmptexError, OSError) as exc:
            self.package_status.config(
                text=f"cannot read package: {exc}", fg=ERROR)
            return

        self.package_path = path
        self.package_status.config(
            text=f"loaded: {os.path.basename(path)}", fg=SUCCESS)
        self.file_label.config(text=os.path.basename(path), fg=FG)

        if not self.name_var.get() and self.meta.get("name"):
            self.name_var.set(str(self.meta.get("name")))
        if not self.author_var.get() and self.meta.get("author"):
            self.author_var.set(str(self.meta.get("author")))
        if not self.version_var.get() and self.meta.get("version"):
            self.version_var.set(str(self.meta.get("version")))
        if not self.desc_var.get() and self.meta.get("description"):
            self.desc_var.set(str(self.meta.get("description")))
        if not self.homepage_var.get() and self.meta.get("homepage"):
            self.homepage_var.set(str(self.meta.get("homepage")))

        pid = self.meta.get("id") or ""
        if pid:
            self.id_lbl.set(f"id: {pid}")
        else:
            self.id_lbl.set("id: — (will be derived from package id)")

    def _choose_icon(self) -> None:
        path = filedialog.askopenfilename(
            parent=self, title="Choose an icon image",
            filetypes=[("Image", "*.png *.jpg *.jpeg *.gif *.webp"),
                       ("All files", "*.*")])
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()
        if ext not in _IMAGE_EXTENSIONS:
            messagebox.showwarning("Icon", "Not an image file.", parent=self)
            return
        self.icon_path = path
        self.icon_label.config(text=os.path.basename(path), fg=FG)

    # ------------------------------------------------------------ submit

    def _manifest(self) -> dict:
        """Merge the built package's manifest with the author's catalog metadata."""
        manifest = dict(self.meta)
        if self.name_var.get().strip():
            manifest["name"] = self.name_var.get().strip()
        if self.author_var.get().strip():
            manifest["author"] = self.author_var.get().strip()
        if self.version_var.get().strip():
            manifest["version"] = self.version_var.get().strip()
        if self.desc_var.get().strip():
            manifest["description"] = self.desc_var.get().strip()
        if self.homepage_var.get().strip():
            manifest["homepage"] = self.homepage_var.get().strip()
        if "source" not in manifest:
            manifest["source"] = "community"
        return manifest

    def _validate(self) -> list[str]:
        errors: list[str] = []
        if not self.package_path:
            errors.append("Choose the built .sfmptex package first.")
        if not self.name_var.get().strip():
            errors.append("Name is required.")
        if not self.author_var.get().strip():
            errors.append("Nick (author) is required.")
        if not self.version_var.get().strip():
            errors.append("Version is required.")
        if errors:
            return errors
        manifest = self._manifest()
        try:
            validate_manifest_dict(manifest, strict=True)
        except SfmptexError as exc:
            errors.append(f"Manifest is invalid: {exc}")
        return errors

    def _gather(self) -> Optional[dict]:
        """Validate and build the submission. Returns None on validation error,
        else a dict with manifest, patch_id, asset_name, file map and binary."""
        errors = self._validate()
        if errors:
            self.status.config(text="; ".join(errors), fg=ERROR)
            return None
        manifest = self._manifest()
        patch_id = _safe_id(str(manifest.get("id") or "patch"))
        if not patch_id:
            self.status.config(text="Cannot derive a patch id from the package.",
                               fg=ERROR)
            return None
        asset_name = (f"{_safe_id(manifest.get('name') or patch_id)}-"
                      f"{_safe_id(manifest['version'])}.sfmptex")

        files: dict[str, bytes] = {
            "patches/{id}/manifest.json".format(id=patch_id):
                json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"),
            "patches/{id}/catalog.json".format(id=patch_id):
                b"{\n  \"trust\": \"unverified\"\n}\n",
        }
        icon_name = ""
        if self.icon_path:
            icon_name = "icon" + os.path.splitext(self.icon_path)[1].lower()
            try:
                with open(self.icon_path, "rb") as f:
                    files["patches/{id}/{icon}".format(id=patch_id, icon=icon_name)] = f.read()
            except OSError as exc:
                self.status.config(text=f"cannot read icon: {exc}", fg=ERROR)
                return None
        try:
            with open(self.package_path, "rb") as f:
                binary = f.read()
        except OSError as exc:
            self.status.config(text=f"cannot read package: {exc}", fg=ERROR)
            return None

        return {
            "manifest": manifest,
            "patch_id": patch_id,
            "asset_name": asset_name,
            "files": files,
            "binary": binary,
            "icon_name": icon_name,
        }

    def _publish_click(self) -> None:
        """Publish, Godot-style: prep files and open GitHub in the browser.
        No token required — the author confirms the PR on github.com."""
        self.status.config(text="Validating package…", fg=ACCENT)
        gathered = self._gather()
        if gathered is None:
            return
        try:
            self.lift()
            self.focus_force()
            out_dir = filedialog.askdirectory(
                parent=self, title="Choose where to save the ready-to-publish files")
        except Exception:
            self.status.config(text="Could not open the folder picker.", fg=ERROR)
            return
        if not out_dir:
            self.status.config(text="", fg=ACCENT)
            return
        catalog_repo = "BedrockDev/sfm-community-patcher"
        try:
            from core.settings import DEFAULTS
            catalog_repo = DEFAULTS["community"].get("catalog_repo", catalog_repo)
        except Exception:
            pass
        self.status.config(text="Preparing submission…", fg=ACCENT)
        self.status.configure(fg=ACCENT)
        threading.Thread(
            target=self._publish_worker,
            args=(catalog_repo, out_dir, gathered),
            daemon=True,
        ).start()

    def _publish_worker(self, catalog_repo, out_dir, gathered) -> None:
        from core.publisher import PublishError, prepare_submission
        try:
            submission = prepare_submission(
                catalog_repo=catalog_repo,
                patch_id=gathered["patch_id"],
                version=gathered["manifest"].get("version", "0.0.0"),
                out_dir=out_dir,
                manifest=gathered["manifest"],
                icon_path=self.icon_path or None,
                binary_path=self.package_path if self.package_path else None,
                description=gathered["manifest"].get("description", ""),
                author=gathered["manifest"].get("author", ""),
            )
        except Exception as exc:  # noqa: BLE001 - показываем, а не зависаем молча
            import traceback
            traceback.print_exc()
            self._root.after(0, lambda e=exc: self._on_publish_err(str(e)))
            return
        self._root.after(0, lambda s=submission: self._on_publish_ok(s))

    def _on_publish_ok(self, submission) -> None:
        self._submission = submission
        self.status.config(text="Files ready. Open GitHub to publish.", fg=SUCCESS)
        import webbrowser
        webbrowser.open(submission.fork_url)
        asset = (os.path.basename(submission.binary_path)
                 if submission.binary_path else "your.sfmptex")
        messagebox.showinfo(
            "Publish (browser) · waiting for check",
            "The patch files are prepared — no token was used.\n\n"
            f"Folder:\n{submission.out_dir}\n\n"
            "GitHub opened. To publish:\n"
            f"  1. Fork the catalog (opens now).\n"
            f"  2. Add folder `patches/{submission.patch_id}/` and upload the "
            f"prepared files (manifest.json, catalog.json, icon).\n"
            f"  3. Upload `dist/{asset}` to the release tagged "
            f"`patch-{submission.patch_id}-v{submission.version}`.\n"
            f"  4. Open the 'Compare & pull request' page on your branch and "
            f"paste PR.md as the description.\n\n"
            f"The PR carries the status 'waiting for check' until a curator "
            f"merges it.",
            parent=self,
        )

    def _on_publish_err(self, message: str) -> None:
        self.status.config(text="Preparing failed.", fg=ERROR)
        messagebox.showerror(
            "Publish failed", str(message), parent=self)

    def _write_readme(self, patches_root: str) -> None:
        text = (
            "Community patch submissions\n"
            "===========================\n"
            "Place each patch in patches/<id>/ with:\n"
            "  manifest.json  — the patch manifest (source)\n"
            "  catalog.json   — {\"trust\": \"unverified\"} (curators may change it)\n"
            "  icon.png       — optional icon for the community browser\n"
            "Build the index and assets with scripts/build_index.py, then upload "
            "dist/<name>-<version>.sfmptex to the GitHub release "
            "patch-<id>-v<version>.\n"
        )
        try:
            with open(os.path.join(patches_root, "README.md"), "w",
                      encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError:
            pass
