# -*- coding: utf-8 -*-
"""
Community tab: GitHub catalog, trust badges, install/update/remove.

Network and file work runs on a background thread; the GUI is updated
only through root.after. No code from a package is ever executed.
"""

from __future__ import annotations

import os
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
from tkinter import messagebox, ttk
from typing import Optional

from .styles import (
    ACCENT, BG, BG_INPUT, BG_SECONDARY, BORDER, ERROR, FG, FG_DIM, FONT_BUTTON,
    FONT_LABEL, FONT_SMALL, OFFICIAL, PADDING, SUCCESS, UNVERIFIED,
    VERIFIED, WARNING,
)

_SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from core.community.catalog import Catalog, CatalogEntry  # noqa: E402
from core.community.service import CommunityService, build_policy  # noqa: E402
from core.community.trust import (  # noqa: E402
    OFFICIAL_REPO,
    TrustError,
    TrustLevel,
    classify,
)
from core.settings import cache_dir, load_settings, update_section  # noqa: E402


def _safe_name(value: str) -> str:
    out = []
    for ch in value:
        if ch.isalnum() or ch in "-._":
            out.append(ch)
        elif len(out) and out[-1] != "_":
            out.append("_")
    result = "".join(out).strip("_")
    return result or "icon"


class CommunityTab:
    def __init__(self, parent: tk.Widget, app) -> None:
        self.app = app
        self.catalog: Optional[Catalog] = None
        self._entries: dict[str, CatalogEntry] = {}
        self._installed: dict[str, dict] = {}
        self._updates: set[str] = set()
        self._icon: dict[str, tk.PhotoImage] = {}
        self._selected_id: str = ""
        self.extra_repos: list[str] = []
        self.catalog_repo = OFFICIAL_REPO
        self.catalog_ref = "main"
        self._build(parent)
        self._load_settings()
        self._reload_installed()
        self._last_refresh: float = 0.0
        self._auto_refresh_id: Optional[str] = None
        self._schedule_auto_refresh()

    # --- construction ---

    def _build(self, parent: tk.Widget) -> None:
        self.frame = tk.Frame(parent, bg=BG, padx=PADDING, pady=PADDING)

        header = tk.Frame(self.frame, bg=BG)
        header.pack(fill=tk.X, pady=(0, PADDING))
        tk.Label(
            header, text="Community patches", font=("Segoe UI", 14, "bold"),
            bg=BG, fg=FG,
        ).pack(side=tk.LEFT)
        self.source_label = tk.Label(
            header, text=f"catalog: github.com/{OFFICIAL_REPO}",
            font=FONT_SMALL, bg=BG, fg=FG_DIM,
        )
        self.source_label.pack(side=tk.LEFT, padx=(8, 0))

        self.refresh_btn = tk.Button(
            header, text="Refresh", font=FONT_SMALL,
            bg=BG_SECONDARY, fg=FG, activebackground=BORDER, activeforeground=FG,
            relief=tk.FLAT, padx=10, pady=3, cursor="hand2",
            command=self.refresh,
        )
        self.refresh_btn.pack(side=tk.RIGHT)

        self.check_btn = tk.Button(
            header, text="Check updates", font=FONT_SMALL,
            bg=BG_SECONDARY, fg=SUCCESS, activebackground=BORDER,
            activeforeground=SUCCESS, relief=tk.FLAT, padx=10, pady=3,
            cursor="hand2", command=self.check_updates,
        )
        self.check_btn.pack(side=tk.RIGHT, padx=(0, 8))

        # search + filter
        controls = tk.Frame(self.frame, bg=BG)
        controls.pack(fill=tk.X, pady=(0, 8))
        tk.Label(controls, text="Search:", font=FONT_LABEL, bg=BG, fg=FG_DIM).pack(side=tk.LEFT)
        self.query_var = tk.StringVar()
        self.query_var.trace_add("write", lambda *_: self._render_list())
        tk.Entry(
            controls, textvariable=self.query_var, font=FONT_LABEL,
            bg=BG_INPUT, fg=FG, insertbackground=FG, relief=tk.FLAT,
            highlightbackground=BORDER, highlightthickness=1,
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(6, 12), ipady=3)

        tk.Label(controls, text="Trust:", font=FONT_LABEL, bg=BG, fg=FG_DIM).pack(side=tk.LEFT)
        self.trust_var = tk.StringVar(value="all")
        menu = tk.OptionMenu(
            controls, self.trust_var, "all", "official", "verified", "unverified",
            command=lambda *_: self._render_list(),
        )
        menu.config(
            bg=BG_INPUT, fg=FG, activebackground=BORDER, activeforeground=FG,
            highlightthickness=0, relief=tk.FLAT, font=FONT_LABEL,
        )
        menu["menu"].config(bg=BG_INPUT, fg=FG, font=FONT_LABEL)
        menu.pack(side=tk.LEFT, padx=(6, 0))

        # verification policy
        policy_row = tk.Frame(self.frame, bg=BG)
        policy_row.pack(fill=tk.X, pady=(0, 8))
        self.allow_unverified_var = tk.BooleanVar(value=False)
        self.allow_unverified_binary_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            policy_row, text="Allow Unverified patches",
            variable=self.allow_unverified_var, font=FONT_SMALL,
            bg=BG, fg=FG, selectcolor=BG_INPUT, activebackground=BG,
            activeforeground=FG, highlightthickness=0,
            command=self._save_policy,
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            policy_row, text="Allow binary changes in Unverified",
            variable=self.allow_unverified_binary_var, font=FONT_SMALL,
            bg=BG, fg=WARNING, selectcolor=BG_INPUT, activebackground=BG,
            activeforeground=FG, highlightthickness=0,
            command=self._save_policy,
        ).pack(side=tk.LEFT, padx=(16, 0))
        tk.Label(
            policy_row, text="Official/Verified are curated by the catalog; Unverified — at your own risk.",
            font=("Segoe UI", 7), bg=BG, fg=FG_DIM,
        ).pack(side=tk.LEFT, padx=(16, 0))

        # official catalog repository (trust root), changeable for forks/mirrors
        repo_row = tk.Frame(self.frame, bg=BG)
        repo_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(repo_row, text="Catalog repo:", font=FONT_SMALL,
                 bg=BG, fg=FG_DIM).pack(side=tk.LEFT)
        self.repo_var = tk.StringVar(value=OFFICIAL_REPO)
        tk.Entry(
            repo_row,
            textvariable=self.repo_var, font=FONT_SMALL,
            bg=BG_INPUT, fg=FG, insertbackground=FG, relief=tk.FLAT,
            highlightbackground=BORDER, highlightthickness=1,
            width=34,
        ).pack(side=tk.LEFT, padx=(6, 6), ipady=2)
        tk.Label(repo_row, text="ref:", font=FONT_SMALL, bg=BG,
                 fg=FG_DIM).pack(side=tk.LEFT)
        self.ref_var = tk.StringVar(value="main")
        tk.Entry(
            repo_row, textvariable=self.ref_var, font=FONT_SMALL,
            bg=BG_INPUT, fg=FG, insertbackground=FG, relief=tk.FLAT,
            highlightbackground=BORDER, highlightthickness=1, width=8,
        ).pack(side=tk.LEFT, padx=(4, 6), ipady=2)
        tk.Button(
            repo_row, text="Apply", font=FONT_SMALL, bg=BG_SECONDARY, fg=ACCENT,
            activebackground=BORDER, activeforeground=ACCENT, relief=tk.FLAT,
            padx=8, pady=2, cursor="hand2", command=self._apply_repo,
        ).pack(side=tk.LEFT)

        # additional catalogs (community extensions)
        extra_row = tk.Frame(self.frame, bg=BG)
        extra_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(extra_row, text="Extra catalog:", font=FONT_SMALL,
                 bg=BG, fg=FG_DIM).pack(side=tk.LEFT)
        self.extra_var = tk.StringVar()
        tk.Entry(
            extra_row, textvariable=self.extra_var, font=FONT_SMALL,
            bg=BG_INPUT, fg=FG, insertbackground=FG, relief=tk.FLAT,
            highlightbackground=BORDER, highlightthickness=1,
        ).pack(side=tk.LEFT, padx=(6, 6), ipady=2, fill=tk.X, expand=True)
        tk.Button(
            extra_row, text="Add", font=FONT_SMALL, bg=BG_SECONDARY, fg=FG,
            activebackground=BORDER, activeforeground=FG, relief=tk.FLAT,
            padx=8, pady=2, cursor="hand2", command=self._add_extra,
        ).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(
            extra_row, text="Clear", font=FONT_SMALL, bg=BG_SECONDARY, fg=FG_DIM,
            activebackground=BORDER, activeforeground=FG, relief=tk.FLAT,
            padx=8, pady=2, cursor="hand2", command=self._clear_extra,
        ).pack(side=tk.LEFT)
        self.extra_label = tk.Label(
            extra_row, text="", font=("Segoe UI", 7), bg=BG, fg=FG_DIM,
        )
        self.extra_label.pack(side=tk.LEFT, padx=(10, 0))

        # list + details
        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill=tk.BOTH, expand=True)

        style = ttk.Style()
        style.configure(
            "Community.Treeview", background=BG_INPUT, fieldbackground=BG_INPUT,
            foreground=FG, borderwidth=0, rowheight=24,
        )
        style.configure(
            "Community.Treeview.Heading", background=BG_SECONDARY,
            foreground=FG_DIM, borderwidth=0, relief=tk.FLAT,
        )
        style.map("Community.Treeview", background=[("selected", BORDER)])

        left = tk.Frame(body, bg=BG)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(
            left, columns=("name", "version", "trust", "installed"),
            show="headings", style="Community.Treeview", selectmode="browse",
        )
        for column, text, width in (
            ("name", "Name", 230), ("version", "Version", 70),
            ("trust", "Trust", 95), ("installed", "Installed", 80),
        ):
            self.tree.heading(column, text=text)
            self.tree.column(column, width=width, anchor=tk.W)
        self.tree.tag_configure("official", foreground=OFFICIAL)
        self.tree.tag_configure("verified", foreground=VERIFIED)
        self.tree.tag_configure("unverified", foreground=UNVERIFIED)
        self.tree.tag_configure("update", foreground=WARNING)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_selected())
        scroll = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        right = tk.Frame(body, bg=BG_INPUT, highlightbackground=BORDER,
                         highlightthickness=1, padx=10, pady=8)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(PADDING, 0))
        self.details = tk.Text(
            right, wrap=tk.WORD, state=tk.DISABLED, bg=BG_INPUT, fg=FG,
            font=("Segoe UI", 9), relief=tk.FLAT, padx=4, pady=4,
        )
        self.details.pack(fill=tk.BOTH, expand=True)
        for tag, color in (("h", FG), ("dim", FG_DIM), ("ok", SUCCESS),
                           ("warn", WARNING), ("err", ERROR), ("update", WARNING)):
            self.details.tag_config(tag, foreground=color)
        self.details.tag_config("h", font=("Segoe UI", 12, "bold"))

        # action buttons
        actions = tk.Frame(self.frame, bg=BG)
        actions.pack(fill=tk.X, pady=(PADDING, 0))
        self.install_btn = self._button(actions, "Install", self.install, ACCENT)
        self.update_btn = self._button(actions, "Update", self.update, SUCCESS)
        self.remove_btn = self._button(actions, "Remove", self.remove, WARNING)
        self.github_btn = self._button(actions, "GitHub", self.open_homepage, FG)
        self.submit_btn = self._button(actions, "Submit package…", self.open_submit, FG)
        for btn in (self.install_btn, self.update_btn, self.remove_btn,
                    self.github_btn):
            btn.config(state=tk.DISABLED)
        self.updates_label = tk.Label(
            actions, text="", font=FONT_SMALL, bg=BG, fg=WARNING, anchor=tk.E,
        )
        self.updates_label.pack(side=tk.RIGHT, padx=(8, 0))
        self.status = tk.Label(
            actions, text="Ready", font=FONT_SMALL, bg=BG, fg=FG_DIM, anchor=tk.E,
        )
        self.status.pack(side=tk.RIGHT)

    def _button(self, parent, text, command, color) -> tk.Button:
        btn = tk.Button(
            parent, text=text, font=FONT_BUTTON, bg=BG_SECONDARY, fg=color,
            activebackground=BORDER, activeforeground=color, relief=tk.FLAT,
            padx=14, pady=5, cursor="hand2", command=command,
        )
        btn.pack(side=tk.LEFT, padx=(0, 8))
        return btn

    # --- settings ---

    def _load_settings(self) -> None:
        data = load_settings()
        community = data.get("community", {})
        self.allow_unverified_var.set(bool(community.get("allow_unverified", False)))
        self.allow_unverified_binary_var.set(
            bool(community.get("allow_unverified_binary", False))
        )
        self.catalog_repo = str(
            community.get("catalog_repo") or OFFICIAL_REPO).strip()
        self.catalog_ref = str(community.get("catalog_ref") or "main").strip()
        self.repo_var.set(self.catalog_repo)
        self.ref_var.set(self.catalog_ref)
        self._update_source_label()
        self.extra_repos = [
            str(repo).strip() for repo in community.get("extra_repos", [])
            if str(repo).strip()
        ]
        self._update_extra_label()
        try:
            self.refresh_hours = max(0, float(community.get("refresh_hours") or 0))
        except (TypeError, ValueError):
            self.refresh_hours = 0.0

    def _update_source_label(self) -> None:
        self.source_label.config(
            text=f"catalog: github.com/{self.catalog_repo} @ {self.catalog_ref}")

    def _apply_repo(self) -> None:
        repo = self.repo_var.get().strip().strip("/")
        ref = self.ref_var.get().strip() or "main"
        if repo.count("/") != 1:
            messagebox.showwarning(
                "Catalog repo", "Enter the repository as owner/name.")
            return
        self.catalog_repo = repo
        self.catalog_ref = ref
        self._update_source_label()
        try:
            update_section("community", {
                "catalog_repo": repo,
                "catalog_ref": ref,
            })
        except OSError as exc:
            self.app.log_widget.append(
                f"WARNING: cannot save catalog repo: {exc}", "warning")
        self.refresh()

    def _update_extra_label(self) -> None:
        if not hasattr(self, "extra_label"):
            return
        text = ", ".join(self.extra_repos) if self.extra_repos else "none"
        self.extra_label.config(text=text)

    def _save_extra_repos(self) -> None:
        try:
            update_section("community", {"extra_repos": list(self.extra_repos)})
        except OSError as exc:
            self.app.log_widget.append(
                f"WARNING: cannot save catalogs: {exc}", "warning"
            )
        self._update_extra_label()

    def _add_extra(self) -> None:
        repo = self.extra_var.get().strip().strip("/")
        if repo.count("/") != 1:
            messagebox.showwarning(
                "Extra catalog", "Enter the repository as owner/name."
            )
            return
        if repo in self.extra_repos or repo == self.catalog_repo:
            return
        self.extra_repos.append(repo)
        self.extra_var.set("")
        self._save_extra_repos()
        self.refresh()

    def _clear_extra(self) -> None:
        self.extra_repos = []
        self._save_extra_repos()
        self.refresh()

    def _save_policy(self) -> None:
        try:
            update_section("community", {
                "allow_unverified": self.allow_unverified_var.get(),
                "allow_unverified_binary": self.allow_unverified_binary_var.get(),
            })
        except OSError as exc:
            self.app.log_widget.append(
                f"WARNING: cannot save verification settings: {exc}", "warning"
            )

    def _service(self) -> CommunityService:
        game_dir = self.app.path_var.get().strip()
        if not game_dir:
            raise RuntimeError("SFM path is not set")
        data = load_settings()
        return CommunityService(
            game_dir,
            policy=build_policy(data),
            token=None,
            log=self.app.log_widget.log,
        )

    def _reload_installed(self) -> None:
        try:
            self._installed = self._service().installed()
        except Exception:
            self._installed = {}
        self._recompute_updates()
        self._render_list()
        self._update_updates_badge()

    def _recompute_updates(self) -> None:
        """Find installed packages with a newer version in the current catalog."""
        updates: set[str] = set()
        for patch_id, record in self._installed.items():
            entry = self._entries.get(patch_id)
            if not entry:
                continue
            installed_version = str(record.get("version", ""))
            try:
                if self._service().has_update(entry, installed_version):
                    updates.add(patch_id)
            except Exception:
                continue
        self._updates = updates

    def _update_updates_badge(self) -> None:
        if not hasattr(self, "updates_label"):
            return
        count = len(self._updates)
        if count:
            self.updates_label.config(
                text=f"{count} update(s) available", fg=WARNING)
        else:
            self.updates_label.config(text="", fg=WARNING)

    # --- auto-update tracking ---

    def _schedule_auto_refresh(self) -> None:
        self._start_auto_refresh()

    def _auto_refresh(self) -> None:
        self._auto_refresh_id = None
        try:
            if not self.app.path_var.get().strip():
                return
            if self.catalog is None:
                return
            min_interval = getattr(self, "refresh_hours", 0) or 0
            if min_interval > 0 and time.monotonic() - self._last_refresh < min_interval * 3600 * 0.8:
                return
            self.refresh()
        finally:
            self._schedule_auto_refresh()

    # --- catalog ---

    def refresh(self) -> None:
        if not self.app.path_var.get().strip():
            messagebox.showwarning("No path", "Set the SFM game directory first.")
            return
        self.refresh_btn.config(state=tk.DISABLED)
        self.status.config(text="Loading catalog…", fg=ACCENT)
        self._last_refresh = time.monotonic()

        def worker():
            try:
                repos = [self.catalog_repo] + list(self.extra_repos)
                catalog = self._service().refresh_all(repos, ref=self.catalog_ref)
                self.app.root.after(0, lambda: self._on_catalog(catalog))
            except Exception as exc:
                self.app.root.after(0, lambda: self._on_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def check_updates(self) -> None:
        """Manual check: refresh the catalog and report available updates."""
        if not self.app.path_var.get().strip():
            messagebox.showwarning(
                "No path", "Set the SFM game directory, then check updates again.")
            return
        self._reported_check = True
        self.refresh()

    def _on_catalog(self, catalog: Catalog) -> None:
        self.catalog = catalog
        self._entries = {entry.id: entry for entry in catalog.patches}
        if getattr(self, "_last_check_expected", False):
            self._last_check_expected = False
        self.refresh_btn.config(state=tk.NORMAL)
        official = sum(
            1 for entry in catalog.patches
            if classify(entry, official_repo=self.catalog_repo) is TrustLevel.OFFICIAL
        )
        self.status.config(
            text=f"{len(catalog.patches)} patch(es), official: {official}",
            fg=SUCCESS,
        )
        self.app.log_widget.append(
            f"Community catalog loaded: {len(catalog.patches)} patch(es)", "success"
        )
        self._reload_installed()
        self._start_auto_refresh()
        if getattr(self, "_reported_check", False):
            self._reported_check = False
            count = len(self._updates)
            if count:
                messagebox.showinfo(
                    "Check updates",
                    f"{count} update(s) available for your installed patches.",
                )
            else:
                messagebox.showinfo("Check updates",
                                    "All your installed patches are up to date.")

    def _start_auto_refresh(self) -> None:
        hours = getattr(self, "refresh_hours", 0) or 0
        if hours <= 0 or self._auto_refresh_id is not None or self.catalog is None:
            return
        if getattr(self.app, "root", None) is None:
            return
        self._auto_refresh_id = self.app.root.after(
            int(hours * 3600 * 1000), self._auto_refresh)

    def _on_error(self, message: str) -> None:
        self.refresh_btn.config(state=tk.NORMAL)
        self.status.config(text="Catalog load failed", fg=ERROR)
        self.app.log_widget.append(f"Community: {message}", "error")
        messagebox.showerror("Community", message)

    def _render_list(self) -> None:
        if not hasattr(self, "tree"):
            return
        for item in self.tree.get_children():
            self.tree.delete(item)
        if self.catalog is None:
            return
        trust = self.trust_var.get()
        try:
            entries = self.catalog.search(self.query_var.get(), "")
            if trust != "all":
                entries = [
                    entry for entry in entries
                    if classify(entry, official_repo=self.catalog_repo).value == trust
                ]
        except Exception:
            entries = list(self.catalog.patches)
        for entry in entries:
            installed = self._installed.get(entry.id)
            installed_text = f"v{installed['version']}" if installed else ""
            level = classify(entry, official_repo=self.catalog_repo)
            tags = [level.value]
            if entry.id in self._updates:
                tags.append("update")
                if installed_text:
                    installed_text += "  ⬆"
            self.tree.insert(
                "", tk.END, iid=entry.id,
                values=(entry.name, entry.version, level.label, installed_text),
                tags=tuple(tags),
            )
        if self._selected_id and self._selected_id in self.tree.get_children():
            self.tree.selection_set(self._selected_id)

    def _selected_entry(self) -> Optional[CatalogEntry]:
        selection = self.tree.selection()
        if not selection:
            return None
        return self._entries.get(selection[0])

    def _show_selected(self) -> None:
        entry = self._selected_entry()
        if not entry:
            return
        self._selected_id = entry.id
        for btn in (self.install_btn, self.update_btn, self.remove_btn,
                    self.github_btn):
            btn.config(state=tk.NORMAL)

        level = classify(entry, official_repo=self.catalog_repo)
        installed = self._installed.get(entry.id)
        installed_text = "not installed"
        if installed:
            installed_version = str(installed.get("version", "?"))
            installed_text = f"v{installed_version}"
            try:
                if self._service().has_update(entry, installed_version):
                    installed_text += "  (update available)"
            except Exception:
                pass

        self.details.config(state=tk.NORMAL)
        self.details.delete("1.0", tk.END)
        self.details.insert(tk.END, entry.name + "  ", "h")
        if entry.id in self._updates:
            self.details.insert(tk.END, "[update available]", "update")
        self.details.insert(tk.END, "\n")
        self.details.insert(tk.END, "Last version: ", "dim")
        self.details.insert(tk.END, f"v{entry.version}\n", "ok")
        self.details.insert(tk.END, f"Nick: {entry.author}\n", "dim")
        self.details.insert(tk.END, f"Trust: {level.label}\n",
                            "ok" if level is TrustLevel.OFFICIAL else
                            "dim" if level is TrustLevel.VERIFIED else "warn")
        self.details.insert(tk.END, f"Repo: {entry.repo}\n", "dim")
        self.details.insert(tk.END, f"Installed: {installed_text}\n\n", "dim")
        if entry.description:
            self.details.insert(tk.END, entry.description + "\n\n")
        if entry.targets:
            self.details.insert(tk.END, "Targets:\n", "dim")
            for target in entry.targets:
                self.details.insert(tk.END, f"  {target.get('file', '?')}\n", "dim")
        if entry.asset.sha256:
            self.details.insert(tk.END, f"\nsha256: {entry.asset.sha256}\n", "dim")
        self.details.config(state=tk.DISABLED)
        self._load_icon(entry)

        self.update_btn.config(state=tk.NORMAL if installed else tk.DISABLED)
        self.remove_btn.config(state=tk.NORMAL if installed else tk.DISABLED)

    # --- icons ---

    def _load_icon(self, entry: CatalogEntry) -> None:
        """Fetch the patch icon in the background and show it in the details."""
        if not entry.icon or entry.id in self._icon:
            return
        try:
            ext = os.path.splitext(urllib.request.urlsplit(entry.icon).path)[1].lower()
        except Exception:
            ext = ".png"
        if ext not in (".png", ".jpg", ".jpeg", ".gif"):
            ext = ".png"

        def worker():
            target = os.path.join(cache_dir(), "icons",
                                  f"{_safe_name(entry.id)}{ext}")
            try:
                if not os.path.isfile(target):
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    req = urllib.request.Request(
                        entry.icon,
                        headers={"User-Agent": "SFMCommunityPatcher/4"},
                    )
                    with urllib.request.urlopen(req, timeout=15) as resp:
                        if resp.status != 200:
                            return
                        with open(target, "wb") as f:
                            f.write(resp.read())
                self.app.root.after(0, lambda: self._display_icon(entry.id, target))
            except (urllib.error.URLError, OSError):
                return

        threading.Thread(target=worker, daemon=True).start()

    def _display_icon(self, patch_id: str, path: str) -> None:
        if patch_id != self._selected_id or not path or not os.path.isfile(path):
            return
        try:
            img = tk.PhotoImage(file=path)
        except tk.TclError:
            return
        self._icon[patch_id] = img
        self.details.config(state=tk.NORMAL)
        self.details.image_create("1.0", image=img)
        self.details.insert("1.0", "  ")
        self.details.config(state=tk.DISABLED)


    # --- actions ---

    def _guard_unverified(self, entry: CatalogEntry) -> bool:
        if classify(entry, official_repo=self.catalog_repo) is not TrustLevel.UNVERIFIED:
            return True
        if not self.allow_unverified_var.get():
            messagebox.showwarning(
                "Unverified patch",
                "This patch is not curated by the catalog. Enable "
                '"Allow Unverified patches" on this tab if you trust the source.',
            )
            return False
        return messagebox.askyesno(
            "Unverified patch",
            f'"{entry.name}" by {entry.author} is not curated by the catalog.\n\n'
            "Install only if you trust the source. Continue?",
        )

    def install(self) -> None:
        entry = self._selected_entry()
        if not entry or not self._guard_unverified(entry):
            return
        self._run_package_operation(
            lambda service: service.install(entry),
            f"Installing {entry.name}…",
        )

    def update(self) -> None:
        self.install()

    def remove(self) -> None:
        entry = self._selected_entry()
        if not entry:
            return
        if not messagebox.askyesno("Remove", f"Remove \"{entry.name}\" and roll back its changes?"):
            return
        self._run_package_operation(
            lambda service: service.remove(entry.id),
            f"Removing {entry.name}…",
        )

    def _run_package_operation(self, operation, busy_text: str) -> None:
        self.status.config(text=busy_text, fg=ACCENT)
        for btn in (self.install_btn, self.update_btn, self.remove_btn,
                    self.refresh_btn):
            btn.config(state=tk.DISABLED)

        def worker():
            try:
                result = operation(self._service())
                self.app.root.after(0, lambda: self._on_operation_done(result))
            except Exception as exc:
                self.app.root.after(0, lambda: self._on_operation_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _on_operation_done(self, result) -> None:
        self.refresh_btn.config(state=tk.NORMAL)
        self._reload_installed()
        if getattr(result, "success", False):
            self.status.config(text="Done", fg=SUCCESS)
            self.app.log_widget.append("Community patch applied.", "success")
        else:
            errors = getattr(result, "errors", []) or ["unknown error"]
            self.status.config(text="Completed with errors", fg=WARNING)
            self.app.log_widget.append("Community: " + "; ".join(errors), "error")
            messagebox.showwarning("Community", "\n".join(errors[:6]))
        self._show_selected()

    def _on_operation_error(self, message: str) -> None:
        self.refresh_btn.config(state=tk.NORMAL)
        for btn in (self.install_btn, self.update_btn, self.remove_btn):
            btn.config(state=tk.NORMAL)
        self.status.config(text="Error", fg=ERROR)
        self.app.log_widget.append(f"Community: {message}", "error")
        messagebox.showerror("Community", message)

    def open_homepage(self) -> None:
        entry = self._selected_entry()
        if not entry:
            return
        webbrowser.open(entry.homepage or f"https://github.com/{entry.repo}")

    def open_submit(self) -> None:
        from .community_upload import CommunityUploadDialog
        CommunityUploadDialog(self.app.root,
                              game_dir=self.app.path_var.get().strip())
