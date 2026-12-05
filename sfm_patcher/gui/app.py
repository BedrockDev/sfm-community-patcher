# -*- coding: utf-8 -*-
"""
SFM Community Patcher v4.0 — Main GUI application.

Layout: brand header -> tab strip (Install / Performance / Community) ->
shared log panel -> status bar. All operations run on a worker thread;
the GUI is updated through root.after only.
"""

from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Optional

from .about import AboutWindow
from .bug_report import BugReportWindow
from .community_tab import CommunityTab
from .log_widget import LogWidget
from .styles import (
    ACCENT, ACCENT_CONTRAST, ACCENT_HOVER, BG, BG_HOVER, BG_INPUT, BG_SECONDARY,
    BORDER, BORDER_STRONG, APP_NAME, APP_VERSION, BUTTON_HEIGHT, ERROR, FG,
    FG_BRIGHT, FG_DIM, FONT_BUTTON, FONT_HERO, FONT_LABEL, FONT_SECTION,
    FONT_SMALL, FONT_TINY, FONT_TITLE, MAUVE, PADDING, CARD_PAD, PEACH,
    SUCCESS, TEAL, WARNING, WINDOW_HEIGHT, WINDOW_WIDTH,
    add_mousewheel, apply_dark_theme, make_button, make_card, make_check,
)

_SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from core.performance import is_applied as perf_is_applied
from core.performance import remove_preset as perf_remove
from core.performance import summary as perf_summary
from core.settings import load_settings, update_section
from core.sfm_detector import detect_sfm_game_dir, validate_game_dir
from core.setup import SetupConfig, SetupResult, restore_backups, run_setup


class App:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        self.root.configure(bg=BG)
        self.root.resizable(True, True)
        self.root.minsize(920, 700)
        try:
            icon = os.path.join(os.path.dirname(_SCRIPT_DIR), "logotype.ico")
            if os.path.isfile(icon):
                self.root.iconbitmap(icon)
        except tk.TclError:
            pass

        self._settings = load_settings()
        self._center_window()
        apply_dark_theme(self.root)
        # Surface any Tk callback error (button commands, dialogs) in the log
        # instead of silently leaving a half-drawn window.
        self.root.report_callback_exception = self._on_gui_error
        self._build_header()
        self._build_body()
        self._pending_update = None
        self._build_footer()
        self._detect_sfm()
        # Show an always-visible update line next to the version chip and run
        # the check in the background (never blocks the UI).
        self.check_updates_now()

    def _on_gui_error(self, exc_type, exc, tb) -> None:
        import traceback
        text = "".join(traceback.format_exception(exc_type, exc, tb)).strip()
        try:
            self.log_widget.append("GUI ERROR: " + text, "error")
        except Exception:
            pass
        try:
            from core.settings import settings_dir
            os.makedirs(settings_dir(), exist_ok=True)
            log_path = os.path.join(settings_dir(), "gui_error.log")
            with open(log_path, "a", encoding="utf-8") as f:
                f.write("\n=== " + traceback.format_exception_only(exc_type, exc)[0].strip() + " ===\n")
                f.write(text + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------------ shell

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        x = (self.root.winfo_screenwidth() // 2) - (w // 2)
        y = (self.root.winfo_screenheight() // 2) - (h // 2)
        self.root.geometry(f"+{x}+{y}")

    def _build_header(self) -> None:
        header = tk.Frame(self.root, bg=BG_SECONDARY)
        header.pack(fill=tk.X)

        brand = tk.Frame(header, bg=BG_SECONDARY)
        brand.pack(side=tk.LEFT, padx=PADDING)
        title_row = tk.Frame(brand, bg=BG_SECONDARY)
        title_row.pack(anchor=tk.W)
        tk.Label(title_row, text=APP_NAME, font=FONT_TITLE,
                 bg=BG_SECONDARY, fg=FG_BRIGHT).pack(side=tk.LEFT)
        chip = tk.Label(
            title_row, text=f" v{APP_VERSION} ", font=FONT_SMALL,
            bg=ACCENT, fg=ACCENT_CONTRAST,
        )
        chip.pack(side=tk.LEFT, padx=(8, 0))
        tk.Label(brand, text="Engine stability · Vulkan graphics · community patches",
                 font=FONT_TINY, bg=BG_SECONDARY, fg=FG_DIM).pack(anchor=tk.W)

        update_row = tk.Frame(brand, bg=BG_SECONDARY)
        update_row.pack(anchor=tk.W)
        self.update_status = tk.Label(
            update_row, text="Checking for updates…", font=FONT_TINY,
            bg=BG_SECONDARY, fg=FG_DIM, padx=0,
        )
        self.update_status.pack(side=tk.LEFT)
        self.check_updates_btn = make_button(
            update_row, "Check Updates", command=self.check_updates_now,
            kind="ghost", small=True, padx=8)
        self.check_updates_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.update_download_btn = make_button(
            update_row, "", command=self._start_update_download,
            kind="primary", small=True, padx=8)
        self.update_download_btn.pack_forget()

        links = tk.Frame(header, bg=BG_SECONDARY)
        links.pack(side=tk.RIGHT, padx=PADDING)
        make_button(links, "Patch Editor", command=self._open_editor,
                    kind="ghost", small=True).pack(side=tk.LEFT, padx=(8, 0))
        make_button(links, "Diagnostics", command=self._show_diagnostics,
                    kind="ghost", small=True).pack(side=tk.LEFT, padx=(8, 0))
        make_button(links, "Bug Report", command=self._show_bug_report,
                    kind="danger", small=True).pack(side=tk.LEFT, padx=(8, 0))
        make_button(links, "About", command=self._show_about,
                    kind="ghost", small=True).pack(side=tk.LEFT, padx=(8, 0))

        tk.Frame(self.root, bg=BORDER, height=1).pack(fill=tk.X)

    def _build_body(self) -> None:
        self.notebook = ttk.Notebook(self.root, style="App.TNotebook")
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=PADDING, pady=(6, 0))

        self.install_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(self.install_tab, text="  Install  ")
        self._build_install_tab(self.install_tab)

        self.performance_tab = tk.Frame(self.notebook, bg=BG)
        self.notebook.add(self.performance_tab, text="  Performance  ")
        self._build_performance_tab(self.performance_tab)

        self.community_tab = CommunityTab(self.notebook, app=self)
        self.notebook.add(self.community_tab.frame, text="  Community  ")

    def _build_footer(self) -> None:
        frame = tk.Frame(self.root, bg=BG)
        frame.pack(fill=tk.BOTH, padx=PADDING, pady=(6, 6))
        tk.Label(frame, text="ACTIVITY LOG", font=FONT_SMALL, bg=BG,
                 fg=FG_DIM).pack(anchor=tk.W, pady=(0, 2))
        self.log_widget = LogWidget(frame)
        self.log_widget.pack(fill=tk.BOTH, expand=True)

        bar = tk.Frame(self.root, bg=BG_SECONDARY, padx=PADDING, pady=3)
        bar.pack(fill=tk.X, side=tk.BOTTOM)
        tk.Frame(self.root, bg=BORDER, height=1).pack(fill=tk.X, side=tk.BOTTOM)
        self.status_bottom = tk.Label(bar, text="Ready", font=FONT_SMALL,
                                      bg=BG_SECONDARY, fg=SUCCESS)
        self.status_bottom.pack(side=tk.RIGHT)
        self.status_path = tk.Label(bar, text="", font=FONT_TINY,
                                    bg=BG_SECONDARY, fg=FG_DIM)
        self.status_path.pack(side=tk.LEFT)

    # ------------------------------------------------------------- self-update

    def check_updates_now(self) -> None:
        """Manual/startup check: always updates the visible status line."""
        self.update_status.config(text="Checking for updates…", fg=FG_DIM)
        threading.Thread(target=self._check_for_update, daemon=True).start()

    def _check_for_update(self) -> None:
        """Worker thread: resolve the latest release, then report to the UI."""
        try:
            from core.updater import check_patcher_update
            update = check_patcher_update(client=self._github_client())
        except Exception as exc:
            self.root.after(0, lambda: self._report_update_result(None, exc))
            return
        self.root.after(0, lambda: self._report_update_result(update, None))

    def _report_update_result(self, update, error) -> None:
        from core.updater import CURRENT_VERSION
        if error is not None:
            self.update_status.config(
                text=f"Update check failed ({error})", fg=ERROR)
            self.update_download_btn.pack_forget()
            return
        if update is None:
            self.update_status.config(
                text="This is the latest version", fg=SUCCESS)
            self.update_download_btn.pack_forget()
            return
        self.update_status.config(
            text=f"New update available: v{update.new_version}", fg=ACCENT)
        self.update_download_btn.config(
            text="Download · v" + update.new_version)
        self.update_download_btn.pack(side=tk.LEFT, padx=(8, 0))
        self._pending_update = update
        self.log_widget.append(
            f"New patcher version available: v{update.new_version}.", "warn")

    def _github_client(self):
        try:
            from core.community.github import GitHubClient
            from core.settings import cache_dir
            return GitHubClient(os.path.join(cache_dir(), "github"))
        except Exception:
            client = object()
            try:
                from core.community.github import GitHubClient
                client = GitHubClient(os.path.join(os.path.expanduser("~"),
                                                   ".sfm_community_patcher"))
            except Exception:
                pass
            return client

    def _start_update_download(self) -> None:
        update = getattr(self, "_pending_update", None)
        if not update:
            return
        if not messagebox.askyesno(
                "Update available",
                f"Version v{update.new_version} of SFM Community Patcher is out\n"
                f"({update.release_name}).\n\n"
                "Download the new build now?"):
            return
        self.update_status.config(text="Downloading…", fg=FG_DIM)
        self.update_download_btn.config(state=tk.DISABLED)
        threading.Thread(target=self._download_update, daemon=True).start()

    def _download_update(self) -> None:
        update = getattr(self, "_pending_update", None)
        try:
            from core.updater import new_exe_path
            dest = new_exe_path()
            self._github_client().download_asset(
                update.asset.download_url, dest, sha256=update.asset.sha256
            )
        except Exception as exc:
            self.root.after(0, lambda: self._on_update_error(str(exc)))
            return
        self.root.after(0, lambda: self._on_update_done(dest))

    def _on_update_done(self, dest: str) -> None:
        self.update_status.config(text="Downloaded — restart to update", fg=SUCCESS)
        self.update_download_btn.config(
            state=tk.NORMAL, text="Restart to update")
        self.log_widget.append(
            f"New build saved to {dest}", "success")
        messagebox.showinfo(
            "Download complete",
            f"The new build is saved to:\n{dest}\n\n"
            "Close this app and launch the new file to switch versions.",
        )

    def _on_update_error(self, message: str) -> None:
        self.update_status.config(text=f"Download failed: {message}", fg=ERROR)
        self.update_download_btn.config(state=tk.NORMAL, text="Download again")
        self.log_widget.append(f"Update download failed: {message}", "error")

    # ------------------------------------------------------------- install tab

    def _scrollable_tab(self, parent: tk.Frame) -> tk.Frame:
        canvas = tk.Canvas(parent, bg=BG, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=canvas.yview)
        inner = tk.Frame(canvas, bg=BG)
        inner.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        window = canvas.create_window((0, 0), window=inner, anchor=tk.NW)
        canvas.bind("<Configure>",
                    lambda e: canvas.itemconfigure(window, width=e.width))
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        add_mousewheel(inner, canvas)
        return inner

    def _build_install_tab(self, parent: tk.Frame) -> None:
        content = self._scrollable_tab(parent)
        pad = tk.Frame(content, bg=BG)
        pad.pack(fill=tk.BOTH, expand=True, padx=6, pady=PADDING)

        # --- SFM location ---
        loc_card, loc = make_card(
            pad, "SOURCE FILMMAKER LOCATION",
            subtitle="Auto-detected from Steam libraries; override if needed.",
        )
        loc_card.pack(fill=tk.X, pady=(0, PADDING))
        row = tk.Frame(loc, bg=BG_SECONDARY)
        row.pack(fill=tk.X)
        self.path_var = tk.StringVar()
        entry = tk.Entry(
            row, textvariable=self.path_var, font=FONT_LABEL, bg=BG_INPUT,
            fg=FG, insertbackground=FG, relief=tk.FLAT,
            highlightbackground=BORDER, highlightcolor=ACCENT,
            highlightthickness=1,
        )
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)
        make_button(row, "Browse", command=self._browse, kind="secondary",
                    padx=12, pady=4).pack(side=tk.RIGHT, padx=(8, 0))
        self.status_label = tk.Label(loc, text="", font=FONT_SMALL,
                                     bg=BG_SECONDARY, fg=FG_DIM)
        self.status_label.pack(anchor=tk.W, pady=(5, 0))

        # --- graphics pipeline ---
        gfx_card, gfx = make_card(
            pad, "GRAPHICS PIPELINE",
            subtitle="DXVK renders Direct3D 9 through Vulkan; ReShade adds post-processing. "
                     "The proxy chains them: sfm.exe → d3d9.dll (ReShade) → d3d9_vlk.dll (DXVK).",
        )
        gfx_card.pack(fill=tk.X, pady=(0, PADDING))
        inst = self._settings.get("install", {})
        self.dxvk_var = tk.BooleanVar(value=bool(inst.get("dxvk", True)))
        self.reshade_var = tk.BooleanVar(value=bool(inst.get("reshade", True)))
        self.proxy_var = tk.BooleanVar(value=bool(inst.get("proxy", True)))
        self.dxvk_step_var = tk.BooleanVar(
            value=bool(inst.get("patch_dxvk_loadlibrary", False)))

        make_check(gfx, "Install DXVK (Vulkan renderer)", self.dxvk_var,
                   hint="downloads the latest x32 release automatically").pack(anchor=tk.W, pady=2)
        make_check(gfx, "Install ReShade (post-processing)", self.reshade_var,
                   hint="headless installer, D3D9 32-bit").pack(anchor=tk.W, pady=2)
        self.proxy_cb = make_check(
            gfx, "Configure ReShade → DXVK proxy ([PROXY])", self.proxy_var,
            hint="writes EnableProxyLibrary=1 + ProxyLibrary=d3d9_vlk.dll to ReShade.ini",
        )
        self.proxy_cb.pack(anchor=tk.W, pady=2)
        self.dxvk_step_cb = make_check(
            gfx, "Patch shaderapidx9.dll for DXVK (advanced)", self.dxvk_step_var,
            hint="only needed when ReShade is NOT installed",
        )
        self.dxvk_step_cb.pack(anchor=tk.W, pady=2)
        self.dxvk_var.trace_add("write", lambda *_: self._sync_option_states())
        self.reshade_var.trace_add("write", lambda *_: self._sync_option_states())
        self._sync_option_states()

        # --- engine patches ---
        eng_card, eng = make_card(
            pad, "ENGINE PATCHES",
            subtitle="Byte-level, in-place signatures. Originals are backed up to bin\\backups\\ on first run.",
        )
        eng_card.pack(fill=tk.X, pady=(0, PADDING))
        self.hunk_var = tk.BooleanVar(value=bool(inst.get("hunk", True)))
        self.rbtree_var = tk.BooleanVar(value=bool(inst.get("rbtree", True)))
        self.fcvar_var = tk.BooleanVar(value=bool(inst.get("fcvar", True)))
        self.keyvalues_var = tk.BooleanVar(value=bool(inst.get("keyvalues", True)))
        self.brushes_var = tk.BooleanVar(value=bool(inst.get("brushes", True)))
        self.planes_var = tk.BooleanVar(value=bool(inst.get("planes", True)))
        self.edicts_var = tk.BooleanVar(value=bool(inst.get("edicts", False)))
        self.shadowed_var = tk.BooleanVar(
            value=bool(inst.get("shadowed_lights", False)))
        self.shadowed_limit_var = tk.IntVar(
            value=int(inst.get("shadowed_lights_limit", 70)))

        make_check(eng, "Hunk memory (256 MB / 2 GB)", self.hunk_var,
                   hint="fixes 'Engine hunk overflow' — safe").pack(anchor=tk.W, pady=2)
        make_check(eng, "RBTree index limit", self.rbtree_var,
                   hint="fixes 'CUtlRBTree overflow' — may cause random crashes").pack(anchor=tk.W, pady=2)
        make_check(eng, "FCVAR_CHEAT bypass", self.fcvar_var,
                   hint="unlocks cheat-flagged commands — safe").pack(anchor=tk.W, pady=2)
        make_check(eng, "KeyValues string pool", self.keyvalues_var,
                   hint="fixes 'Out of keyvalue string space' — safe").pack(anchor=tk.W, pady=2)
        make_check(eng, "Map brushes (8192 → 16384)", self.brushes_var,
                   hint="safe").pack(anchor=tk.W, pady=2)
        make_check(eng, "Map planes (65536 → 131072)", self.planes_var,
                   hint="safe").pack(anchor=tk.W, pady=2)
        make_check(eng, "Edict limit (2048 → 4096)", self.edicts_var,
                   hint="EXPERIMENTAL: can break lightmaps", danger=True).pack(anchor=tk.W, pady=2)

        # shadowed lights row: checkbox + limit spinbox
        sl_row = tk.Frame(eng, bg=BG_SECONDARY)
        sl_row.pack(fill=tk.X, pady=2)
        cb = tk.Checkbutton(
            sl_row, text="Shadowed lights limit", variable=self.shadowed_var,
            font=FONT_LABEL, bg=BG_SECONDARY, fg=FG,
            activebackground=BG_SECONDARY, activeforeground=FG_BRIGHT,
            selectcolor=BG_INPUT, highlightthickness=0,
            command=self._sync_shadowed_state,
        )
        cb.pack(side=tk.LEFT)
        self.shadowed_spin = ttk.Spinbox(
            sl_row, from_=9, to=127, width=4, textvariable=self.shadowed_limit_var,
            font=FONT_LABEL, justify=tk.CENTER,
        )
        self.shadowed_spin.pack(side=tk.LEFT, padx=(10, 6))
        tk.Label(sl_row, text="/ engine max 127 — raises the hard cap in bin\\tools\\ifm.dll "
                              "(default 8 → 70)",
                 font=FONT_TINY, bg=BG_SECONDARY, fg=PEACH).pack(side=tk.LEFT)
        self._sync_shadowed_state()

        # --- actions ---
        actions = tk.Frame(pad, bg=BG)
        actions.pack(fill=tk.X, pady=(4, 0))
        self.install_btn = make_button(actions, "Install All",
                                       command=self._run_install, kind="primary")
        self.install_btn.pack(side=tk.LEFT)
        self.dryrun_btn = make_button(actions, "Dry Run",
                                      command=self._run_dryrun, kind="secondary")
        self.dryrun_btn.pack(side=tk.LEFT, padx=(8, 0))
        self.restore_btn = make_button(actions, "Restore",
                                       command=self._run_restore, kind="danger")
        self.restore_btn.pack(side=tk.LEFT, padx=(8, 0))

    def _sync_option_states(self) -> None:
        """PROXY needs DXVK+ReShade; the DXVK DLL step needs DXVK."""
        proxy_ok = self.dxvk_var.get() and self.reshade_var.get()
        self._set_row_state(self.proxy_cb, proxy_ok)
        self._set_row_state(self.dxvk_step_cb, self.dxvk_var.get())

    def _sync_shadowed_state(self) -> None:
        self._set_row_state(self.shadowed_spin, self.shadowed_var.get())

    @staticmethod
    def _set_row_state(row: tk.Misc, enabled: bool) -> None:
        state = tk.NORMAL if enabled else tk.DISABLED
        for child in (row.winfo_children() if isinstance(row, tk.Frame) else [row]):
            try:
                child.config(state=state)
            except tk.TclError:
                pass
        if isinstance(row, tk.Frame):
            for deep in row.winfo_children():
                for lbl in deep.winfo_children() if isinstance(deep, tk.Frame) else []:
                    try:
                        if isinstance(lbl, tk.Label):
                            lbl.config(fg=FG_DIM if not enabled else FG)
                    except tk.TclError:
                        pass

    # --------------------------------------------------------- performance tab

    def _build_performance_tab(self, parent: tk.Frame) -> None:
        content = self._scrollable_tab(parent)
        pad = tk.Frame(content, bg=BG)
        pad.pack(fill=tk.BOTH, expand=True, padx=6, pady=PADDING)

        card, body = make_card(
            pad, "VIEWPORT PERFORMANCE PRESET",
            subtitle="Writes usermod\\cfg\\sfm_community_patcher.cfg and hooks it into "
                     "autoexec.cfg (backed up). Final renders are NOT affected. "
                     "Fully reversible with Restore or the button below.",
        )
        card.pack(fill=tk.X, pady=(0, PADDING))

        listbox = tk.Listbox(
            body, height=len(perf_summary()) + 1, font=("Consolas", 9),
            bg=BG_INPUT, fg=FG, relief=tk.FLAT, highlightthickness=1,
            highlightbackground=BORDER, activestyle="none",
            selectmode="single", exportselection=False,
        )
        for line in perf_summary():
            listbox.insert(tk.END, "  " + line)
        listbox.config(state=tk.DISABLED)
        listbox.pack(fill=tk.X)

        self.perf_status = tk.Label(body, text="", font=FONT_SMALL,
                                    bg=BG_SECONDARY, fg=FG_DIM)
        self.perf_status.pack(anchor=tk.W, pady=(8, 4))

        btns = tk.Frame(body, bg=BG_SECONDARY)
        btns.pack(fill=tk.X)
        self.perf_apply_btn = make_button(btns, "Apply Preset",
                                          command=self._perf_apply, kind="primary")
        self.perf_apply_btn.pack(side=tk.LEFT)
        self.perf_remove_btn = make_button(btns, "Remove Preset",
                                           command=self._perf_remove, kind="secondary")
        self.perf_remove_btn.pack(side=tk.LEFT, padx=(8, 0))

        tips_card, tips = make_card(
            pad, "MORE OPTIMIZATION METHODS",
            subtitle="Things the patcher cannot safely automate:",
        )
        tips_card.pack(fill=tk.X, pady=(0, PADDING))
        tips_text = (
            "• Launch options:  -vulkan -novid -console  (with DXVK)\n"
            "• Keep SFM content on an SSD; move unused workshop addons out of usermod.\n"
            "• Reduce viewport quality (View → Settings) instead of post-FX when animating.\n"
            "• Disable shadowed lights in dense scenes — each shadowed light adds a\n"
            "  full shadow-map pass; the new limit (70) is a capability, not a target.\n"
            "• Bake static lighting with vrad for large sets; use fewer dynamic lights.\n"
            "• Split huge scenes: fewer brushes/edicts per map still loads faster, even\n"
            "  after the 16k/128k/4096 patches.\n"
            "• Close the Animation manager/Graph editor windows when rendering\n"
            "  (each keeps a duplicate scene graph in the 2 GB address space).\n"
            "• Full guide: docs/optimization.md in the repository."
        )
        tk.Label(tips, text=tips_text, font=FONT_LABEL, bg=BG_SECONDARY,
                 fg=FG, justify=tk.LEFT, anchor=tk.W).pack(anchor=tk.W)

    def _refresh_perf_status(self) -> None:
        path = self.path_var.get().strip()
        if path and perf_is_applied(path):
            self.perf_status.config(text="Preset is applied.", fg=SUCCESS)
        else:
            self.perf_status.config(text="Preset is not applied.", fg=FG_DIM)

    def _perf_apply(self) -> None:
        path = self.path_var.get().strip()
        if not path or not validate_game_dir(path)[0]:
            messagebox.showwarning("No path", "Set a valid SFM game directory first.")
            return

        def _worker():
            performance_apply(path, self.log_widget.log)
            self.root.after(0, self._refresh_perf_status)

        self._run_in_thread(_worker)

    def _perf_remove(self) -> None:
        path = self.path_var.get().strip()
        if not path:
            messagebox.showwarning("No path", "Set a valid SFM game directory first.")
            return
        if not messagebox.askyesno(
            "Remove preset",
            "Delete sfm_community_patcher.cfg and unhook autoexec.cfg?",
        ):
            return
        perf_remove(path, log=self.log_widget.append)
        self._refresh_perf_status()

    # ------------------------------------------------------------- path / run

    def _browse(self) -> None:
        path = filedialog.askdirectory(title="Select SFM game directory")
        if path:
            self.path_var.set(path)
            self._validate_path(path)

    def _detect_sfm(self) -> None:
        self.log_widget.append("Searching for Source Filmmaker...", "dim")
        detected = detect_sfm_game_dir()
        if detected:
            self.path_var.set(detected)
            self._validate_path(detected)
        else:
            self.status_label.config(text="SFM not found — click Browse", fg=WARNING)
            self.log_widget.append("Source Filmmaker not found automatically.", "warning")
        self._refresh_perf_status()
        self.path_var.trace_add("write", lambda *_: self._refresh_perf_status())

    def _validate_path(self, path: str) -> None:
        valid, msg = validate_game_dir(path)
        if valid:
            self.status_label.config(text=f"Found: {path}", fg=SUCCESS)
            self.status_path.config(text=path)
            self.log_widget.clear()
            self.log_widget.append(f"SFM found: {path}", "success")
        else:
            self.status_label.config(text=msg, fg=ERROR)
            self.status_path.config(text="")

    def _sync_option_states_public(self) -> None:
        self._sync_option_states()

    def _make_config(self, dry_run: bool = False) -> Optional[SetupConfig]:
        path = self.path_var.get().strip()
        if not path:
            messagebox.showwarning("No path", "Please specify the SFM game directory.")
            return None

        valid, msg = validate_game_dir(path)
        if not valid:
            messagebox.showerror("Invalid path", msg)
            return None

        try:
            limit = int(self.shadowed_limit_var.get())
        except (tk.TclError, ValueError):
            limit = 70
        limit = max(9, min(127, limit))
        self.shadowed_limit_var.set(limit)

        apply_dxvk = self.dxvk_var.get()
        apply_reshade = self.reshade_var.get()
        try:
            update_section("install", {
                "dxvk": apply_dxvk,
                "reshade": apply_reshade,
                "proxy": self.proxy_var.get(),
                "patch_dxvk_loadlibrary": self.dxvk_step_var.get(),
                "hunk": self.hunk_var.get(),
                "rbtree": self.rbtree_var.get(),
                "fcvar": self.fcvar_var.get(),
                "keyvalues": self.keyvalues_var.get(),
                "brushes": self.brushes_var.get(),
                "planes": self.planes_var.get(),
                "edicts": self.edicts_var.get(),
                "shadowed_lights": self.shadowed_var.get(),
                "shadowed_lights_limit": limit,
            })
        except OSError as exc:
            self.log_widget.append(f"WARNING: cannot save settings: {exc}", "warning")

        return SetupConfig(
            game_dir=path,
            install_dxvk=apply_dxvk,
            install_reshade=apply_reshade,
            configure_proxy=(self.proxy_var.get() and apply_dxvk and apply_reshade),
            patch_dxvk_loadlibrary=(self.dxvk_step_var.get() and apply_dxvk),
            apply_hunk=self.hunk_var.get(),
            apply_rbtree=self.rbtree_var.get(),
            apply_fcvar=self.fcvar_var.get(),
            apply_keyvalues=self.keyvalues_var.get(),
            apply_brushes=self.brushes_var.get(),
            apply_planes=self.planes_var.get(),
            apply_edicts=self.edicts_var.get(),
            apply_shadowed_lights=self.shadowed_var.get(),
            shadowed_lights_limit=limit,
            apply_performance=False,  # applied from the Performance tab
            dry_run=dry_run,
        )

    def _set_buttons_state(self, state: str) -> None:
        for btn in [self.install_btn, self.dryrun_btn, self.restore_btn,
                    self.perf_apply_btn, self.perf_remove_btn]:
            try:
                btn.config(state=state)
            except tk.TclError:
                pass

    def _run_in_thread(self, func) -> None:
        self._set_buttons_state(tk.DISABLED)
        self.status_bottom.config(text="Running...", fg=ACCENT)

        def _wrap():
            try:
                func()
            finally:
                self.root.after(0, lambda: self._set_buttons_state(tk.NORMAL))

        threading.Thread(target=_wrap, daemon=True).start()

    def _on_done(self, result: Optional[SetupResult] = None) -> None:
        self._set_buttons_state(tk.NORMAL)
        if result and result.success:
            self.status_bottom.config(text="Done", fg=SUCCESS)
        elif result:
            self.status_bottom.config(text="Completed with errors", fg=WARNING)
        else:
            self.status_bottom.config(text="Ready", fg=SUCCESS)

    def _run_install(self) -> None:
        config = self._make_config(dry_run=False)
        if not config:
            return
        self.log_widget.clear()
        self.log_widget.append("Starting installation...", "accent")

        def _worker():
            result = run_setup(config, log_cb=self.log_widget.log)
            self.root.after(0, self._on_done, result)

        self._run_in_thread(_worker)

    def _run_dryrun(self) -> None:
        config = self._make_config(dry_run=True)
        if not config:
            return
        self.log_widget.clear()
        self.log_widget.append("Starting dry run (no files modified)...", "accent")

        def _worker():
            result = run_setup(config, log_cb=self.log_widget.log)
            self.root.after(0, self._on_done, result)

        self._run_in_thread(_worker)

    def _run_restore(self) -> None:
        path = self.path_var.get().strip()
        if not path:
            messagebox.showwarning("No path", "Please specify the SFM game directory.")
            return
        bin_dir = os.path.join(path, "bin")
        has_backups = any(
            os.path.isdir(os.path.join(base, "backups"))
            for base in (bin_dir, os.path.join(bin_dir, "tools"))
        )
        if not has_backups and not perf_is_applied(path):
            messagebox.showinfo("Nothing to restore",
                                "No backups and no performance preset found.")
            return
        if not messagebox.askyesno(
            "Restore",
            "Restore all DLLs from backups\\ folders and remove the performance preset?",
        ):
            return

        self.log_widget.clear()
        self.log_widget.append("Restoring from backups...", "accent")
        restore_backups(path, log=self.log_widget.append)
        self._refresh_perf_status()
        self._on_done(None)

    # ---------------------------------------------------------------- dialogs

    def _open_editor(self) -> None:
        from .package_editor import PackageEditor
        PackageEditor(self.root, game_dir=self.path_var.get().strip())

    def _show_about(self) -> None:
        AboutWindow(self.root)

    def _show_diagnostics(self) -> None:
        self.log_widget.clear()
        self.log_widget.append("Collecting diagnostics...", "accent")

        def _worker():
            try:
                from core.diagnostics import collect_diagnostics, format_diagnostics
                info = collect_diagnostics(self.path_var.get().strip())
                report = format_diagnostics(info)
                self.root.after(0, lambda: self._show_diag_report(report))
            except Exception as import_exc:
                self.root.after(
                    0, lambda: self.log_widget.append("ERROR: " + str(import_exc), "error"))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_diag_report(self, report: str) -> None:
        self.log_widget.clear()
        for line in report.split("\n"):
            if not line.strip():
                continue
            if line.startswith("==="):
                self.log_widget.append(line, "accent")
            elif line.startswith("  "):
                self.log_widget.append(line, "dim")
            elif "?" in line or "NOT FOUND" in line or "No" in line or "unknown" in line:
                self.log_widget.append(line, "warning")
            elif "Yes" in line or "Patches:" in line or "patched" in line:
                self.log_widget.append(line, "success")
            else:
                self.log_widget.append(line, "info")
        self.log_widget.append(
            "\nSelect all and copy (Ctrl+A, Ctrl+C) for bug reports.", "dim")

    def _show_bug_report(self) -> None:
        BugReportWindow(self.root, self.path_var.get().strip())

    def run(self) -> None:
        self.root.mainloop()


def performance_apply(game_dir: str, log) -> None:
    from core.performance import apply_preset
    apply_preset(game_dir, log=log)
