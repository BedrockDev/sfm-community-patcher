# -*- coding: utf-8 -*-
"""
About window for SFM Community Patcher v4.0.

Built hidden first (withdraw -> populate -> deiconify): a Toplevel shown
before its widgets exist can paint as an empty frame, which was reported
for the frozen EXE (same class of failure as the old Diagnostics window).
Asset loading is fully guarded so missing/broken images can never blank it.
"""

from __future__ import annotations

import os
import random
import sys
import tkinter as tk
import webbrowser

from .styles import (
    ACCENT, APP_NAME, APP_VERSION, BG, BG_INPUT, BG_SECONDARY, BORDER, ERROR,
    FG, FG_DIM, FONT_LABEL, FONT_SECTION, FONT_SMALL,
)

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except Exception:  # ImportError AND native-load failures (frozen builds)
    HAS_PIL = False

YOUTUBE_BEDROCK = "https://www.youtube.com/@bedrock_official"
YOUTUBE_STUDIO = "https://www.youtube.com/@liminaflowstudio"
GITHUB_REPO = "https://github.com/BedrockDev/sfm-community-patcher"

JOKES = (
    "If this tool saved your scene from crashing — you're welcome.",
    "No DLLs were harmed in the making of this patcher.",
    "Powered by binary patching and an unreasonable amount of coffee.",
    "Engine hunk overflow? Not on my watch.",
    "Made with love, panic, and hex editors.",
    "This patcher runs on hopes, dreams, and unsigned int32.",
    "If you're reading this, the patches probably applied. Probably.",
    "I'm not saying I fixed all crashes, but I definitely blamed Valve.",
    "CUtlRBTree? More like CUtlRBTryAgain.",
    "Warning: This patcher may cause sudden bursts of productivity.",
    "If it works, don't ask how. If it breaks, send screenshots.",
    "Engine hunk overflow? I hunk it's fixed.",
)


def _assets_dirs() -> list[str]:
    """Where bundled images may live: exe folder, _MEIPASS, repo root."""
    out: list[str] = []
    if getattr(sys, "frozen", False):
        out.append(os.path.dirname(sys.executable))
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            out.append(meipass)
    out.append(os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "..")))
    return out


class AboutWindow:
    def __init__(self, parent: tk.Misc) -> None:
        self._photos: list = []  # keep PhotoImage refs alive (Tk drops them otherwise)
        self.win = tk.Toplevel(parent)
        self.win.title(f"About — {APP_NAME}")
        self.win.configure(bg=BG)
        self.win.resizable(False, False)
        self.win.withdraw()
        try:
            self.win.transient(parent)
        except tk.TclError:
            pass
        try:
            self._build()
        except Exception as exc:  # never leave a blank dialog behind
            self._fallback(f"{type(exc).__name__}: {exc}")
        self._show_centered()

    # ------------------------------------------------------------------ ui

    def _build(self) -> None:
        root = tk.Frame(self.win, bg=BG, padx=26, pady=18)
        root.pack(fill=tk.BOTH, expand=True)

        logos = tk.Frame(root, bg=BG)
        logos.pack(pady=(0, 10))
        self._logo(logos, "StudioLogo.jpg")
        self._logo(logos, "channel_profile.jpg")

        tk.Label(root, text=APP_NAME, font=("Segoe UI", 15, "bold"),
                 bg=BG, fg=FG).pack()
        tk.Label(root, text=f"Version {APP_VERSION}", font=("Segoe UI", 10),
                 bg=BG, fg=ACCENT).pack(pady=(1, 8))
        self._divider(root)

        tk.Label(root, text="BedrockSFM  &  Limina Flow", font=FONT_SECTION,
                 bg=BG, fg=FG).pack()
        tk.Label(root, text="Copyright © 2026 · By creators, for creators.",
                 font=FONT_SMALL, bg=BG, fg=FG_DIM).pack(pady=(1, 8))
        self._divider(root)

        tk.Label(root, text="Official channels:", font=FONT_SMALL, bg=BG,
                 fg=FG_DIM).pack(anchor=tk.W, pady=(0, 3))
        self._link(root, "\U0001f3ac  BedrockSFM", YOUTUBE_BEDROCK)
        self._link(root, "\U0001f3ac  Limina Flow Studio", YOUTUBE_STUDIO)
        self._link(root, "\U0001f4e6  GitHub — patches & catalog", GITHUB_REPO)

        self._divider(root, pady=(10, 10))
        tk.Button(
            root, text="Close", command=self.win.destroy, font=FONT_LABEL,
            bg=BG_SECONDARY, fg=FG, activebackground=BORDER,
            activeforeground=FG, relief=tk.FLAT, padx=22, pady=4, cursor="hand2",
        ).pack()
        tk.Label(root, text=random.choice(JOKES), font=FONT_SMALL, bg=BG,
                 fg=FG_DIM, wraplength=340, justify=tk.CENTER).pack(pady=(10, 0))

    def _logo(self, parent: tk.Frame, filename: str) -> tk.Label:
        label = tk.Label(parent, bg=BG, width=92, height=92)
        label.pack(side=tk.LEFT, padx=10)
        if not HAS_PIL:
            label.config(width=1, height=1, text=filename.split(".")[0],
                         font=FONT_SMALL, fg=FG_DIM)
            return label
        for directory in _assets_dirs():
            path = os.path.join(directory, filename)
            if not os.path.isfile(path):
                continue
            try:
                img = Image.open(path)
                img.thumbnail((92, 92), Image.Resampling.LANCZOS)
                photo = ImageTk.PhotoImage(img)
                label.config(image=photo, width="", height="")
                self._photos.append(photo)
                return label
            except Exception:
                continue
        label.config(width=1, height=1, text="")
        return label

    def _link(self, parent: tk.Frame, text: str, url: str) -> None:
        label = tk.Label(parent, text=text, font=("Segoe UI", 10), bg=BG,
                         fg=ACCENT, cursor="hand2", anchor=tk.W)
        label.pack(fill=tk.X, pady=1, padx=(12, 0))
        label.bind("<Button-1>", lambda _e: webbrowser.open(url))
        label.bind("<Enter>", lambda _e: label.config(fg="#89dceb"), add="+")
        label.bind("<Leave>", lambda _e: label.config(fg=ACCENT), add="+")

    @staticmethod
    def _divider(parent: tk.Frame, pady=(0, 10)) -> None:
        tk.Frame(parent, bg=BORDER, height=1).pack(fill=tk.X, pady=pady)

    def _fallback(self, error: str) -> None:
        for child in self.win.winfo_children():
            try:
                child.destroy()
            except tk.TclError:
                pass
        frame = tk.Frame(self.win, bg=BG, padx=24, pady=24)
        frame.pack(fill=tk.BOTH, expand=True)
        tk.Label(frame, text=f"{APP_NAME} v{APP_VERSION}", font=FONT_SECTION,
                 bg=BG, fg=FG).pack(pady=(0, 6))
        tk.Label(frame, text="About panel failed to render:", font=FONT_SMALL,
                 bg=BG, fg=ERROR).pack()
        tk.Label(frame, text=error, font=("Consolas", 9), bg=BG_INPUT,
                 fg=FG_DIM, wraplength=330, justify=tk.LEFT, padx=8,
                 pady=6).pack(pady=(6, 10))
        tk.Button(frame, text="Close", command=self.win.destroy,
                  relief=tk.FLAT, padx=18).pack()

    def _show_centered(self) -> None:
        # Size-to-content BEFORE mapping (no repaint flash), with sane minimums
        # so the window is never 1x1 even if the parent is withdrawn at build
        # time. grab/focus happen only after the window is visible.
        try:
            self.win.update_idletasks()
            w = max(self.win.winfo_reqwidth(), 380)
            h = max(self.win.winfo_reqheight(), 420)
            x = (self.win.winfo_screenwidth() - w) // 2
            y = (self.win.winfo_screenheight() - h) // 3
            self.win.geometry(f"{w}x{h}+{x}+{y}")
            self.win.deiconify()
            self.win.focus_force()
            self.win.grab_set()
        except tk.TclError:
            try:
                self.win.geometry("400x480")
                self.win.deiconify()
            except tk.TclError:
                pass
