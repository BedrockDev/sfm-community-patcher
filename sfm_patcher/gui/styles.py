# -*- coding: utf-8 -*-
"""
Design tokens and widget helpers for SFM Community Patcher v4.0.

Palette: Catppuccin Mocha (dark), tuned for a denser "studio tool" look.
All widgets are flat; depth comes from 1px borders and section cards.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# Colors
BG = "#16161e"            # window background (deep)
BG_SECONDARY = "#1e1e2e"  # tabs / header
BG_INPUT = "#232336"      # inputs, cards
BG_HOVER = "#2d2d44"
FG = "#cdd6f4"
FG_DIM = "#7f849c"
FG_BRIGHT = "#f5f5fa"
ACCENT = "#89b4fa"
ACCENT_HOVER = "#74c7ec"
ACCENT_CONTRAST = "#11111b"
SUCCESS = "#a6e3a1"
WARNING = "#f9e2af"
ERROR = "#f38ba8"
MAUVE = "#cba6f7"
TEAL = "#94e2d5"
PEACH = "#fab387"
BORDER = "#313244"
BORDER_STRONG = "#45475a"

# Trust badges
OFFICIAL = "#a6e3a1"
VERIFIED = "#89b4fa"
UNVERIFIED = "#f9e2af"

APP_NAME = "SFM Community Patcher"
APP_VERSION = "4.0"

# Fonts
FONT_HERO = ("Segoe UI", 17, "bold")
FONT_TITLE = ("Segoe UI", 15, "bold")
FONT_SECTION = ("Segoe UI", 10, "bold")
FONT_LABEL = ("Segoe UI", 10)
FONT_BUTTON = ("Segoe UI", 10, "bold")
FONT_LOG = ("Consolas", 9)
FONT_SMALL = ("Segoe UI", 8)
FONT_TINY = ("Segoe UI", 8)

# Dimensions
WINDOW_WIDTH = 1060
WINDOW_HEIGHT = 820
LOG_HEIGHT = 10
PADDING = 14
CARD_PAD = 12
BUTTON_HEIGHT = 2

# Button kinds: (background, foreground, hover background, hover foreground)
_BUTTON_KINDS = {
    "primary": (ACCENT, ACCENT_CONTRAST, ACCENT_HOVER, ACCENT_CONTRAST),
    "success": (SUCCESS, ACCENT_CONTRAST, "#8bd396", ACCENT_CONTRAST),
    "secondary": (BG_HOVER, FG, BORDER_STRONG, FG_BRIGHT),
    "ghost": (BG, FG_DIM, BG_HOVER, FG),
    "danger": (BG_HOVER, ERROR, BORDER_STRONG, ERROR),
}


def make_button(parent, text, command=None, *, kind="secondary",
                small=False, padx=None, pady=None):
    """Flat button with hover feedback, themed by kind."""
    bg, fg, hover_bg, hover_fg = _BUTTON_KINDS[kind]
    btn = tk.Button(
        parent, text=text, command=command,
        font=FONT_SMALL if small else FONT_BUTTON,
        bg=bg, fg=fg, activebackground=hover_bg, activeforeground=hover_fg,
        relief=tk.FLAT, bd=0, cursor="hand2",
        padx=padx if padx is not None else (10 if small else 16),
        pady=pady if pady is not None else (2 if small else 6),
    )
    btn.bind("<Enter>", lambda _e: btn.config(bg=hover_bg, fg=hover_fg), add="+")
    btn.bind("<Leave>", lambda _e: btn.config(bg=bg, fg=fg), add="+")
    return btn


def make_card(parent, title="", *, subtitle=""):
    """A bordered section card. Returns (outer, body): pack widgets into body."""
    outer = tk.Frame(
        parent, bg=BG_SECONDARY,
        highlightbackground=BORDER, highlightcolor=BORDER_STRONG,
        highlightthickness=1,
    )
    header = tk.Frame(outer, bg=BG_SECONDARY)
    if title:
        tk.Label(header, text=title, font=FONT_SECTION,
                 bg=BG_SECONDARY, fg=FG_BRIGHT).pack(anchor=tk.W)
    if subtitle:
        tk.Label(header, text=subtitle, font=FONT_TINY,
                 bg=BG_SECONDARY, fg=FG_DIM, wraplength=560,
                 justify=tk.LEFT).pack(anchor=tk.W, pady=(1, 0))
    if title or subtitle:
        header.pack(fill=tk.X, padx=CARD_PAD, pady=(CARD_PAD, 0))
    body = tk.Frame(outer, bg=BG_SECONDARY)
    body.pack(fill=tk.BOTH, expand=True, padx=CARD_PAD, pady=CARD_PAD)
    return outer, body


def make_check(parent, text, variable, *, hint="", danger=False, command=None):
    """Checkbutton row with an optional dim hint on the same line."""
    row = tk.Frame(parent, bg=parent["bg"])
    cb = tk.Checkbutton(
        row, text=text, variable=variable, command=command,
        font=FONT_LABEL, bg=parent["bg"], fg=FG,
        activebackground=parent["bg"], activeforeground=FG_BRIGHT,
        selectcolor=BG_INPUT, highlightthickness=0, anchor=tk.W,
    )
    cb.pack(side=tk.LEFT)
    if hint:
        tk.Label(row, text=hint, font=FONT_TINY, bg=parent["bg"],
                 fg=ERROR if danger else FG_DIM).pack(side=tk.LEFT, padx=(8, 0))
    return row


def make_field(parent, label, *, show=""):
    """Labelled single-line input. Returns (frame, tk.Entry, StringVar)."""
    frame = tk.Frame(parent, bg=parent["bg"])
    tk.Label(frame, text=label, font=FONT_SMALL, bg=parent["bg"],
             fg=FG_DIM).pack(anchor=tk.W)
    var = tk.StringVar(value=show)
    entry = tk.Entry(
        frame, textvariable=var, font=FONT_LABEL, bg=BG_INPUT, fg=FG,
        insertbackground=FG, relief=tk.FLAT,
        highlightbackground=BORDER, highlightcolor=ACCENT,
        highlightthickness=1,
    )
    entry.pack(fill=tk.X, pady=(3, 0), ipady=4)
    return frame, entry, var


def apply_dark_theme(root: tk.Misc) -> ttk.Style:
    """ttk base theme: notebook, treeview, scrollbars, spinbox."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure("App.TNotebook", background=BG, borderwidth=0,
                    tabmargins=(PADDING, 6, PADDING, 0))
    style.configure(
        "App.TNotebook.Tab", background=BG_SECONDARY, foreground=FG_DIM,
        padding=(18, 7), borderwidth=0, font=FONT_SECTION,
    )
    style.map("App.TNotebook.Tab",
              background=[("selected", BG), ("active", BG_HOVER)],
              foreground=[("selected", ACCENT), ("active", FG)],
              expand=[("selected", (0, 0, 0, 2))])

    style.configure("Vertical.TScrollbar", background=BG_HOVER,
                    troughcolor=BG, bordercolor=BG, arrowcolor=FG_DIM,
                    relief=tk.FLAT)
    style.map("Vertical.TScrollbar",
              background=[("active", BORDER_STRONG)])

    style.configure(
        "App.Treeview", background=BG_INPUT, fieldbackground=BG_INPUT,
        foreground=FG, borderwidth=0, rowheight=26, font=FONT_LABEL,
    )
    style.configure(
        "App.Treeview.Heading", background=BG_SECONDARY, foreground=FG_DIM,
        borderwidth=0, relief=tk.FLAT, font=FONT_SMALL,
    )
    style.map("App.Treeview", background=[("selected", BORDER_STRONG)],
              foreground=[("selected", FG_BRIGHT)])

    for cls in ("TCombobox", "TSpinbox"):
        style.configure(
            f"Dark.{cls}", fieldbackground=BG_INPUT, background=BG_HOVER,
            foreground=FG, arrowcolor=FG_DIM, bordercolor=BORDER,
            lightcolor=BG_INPUT, darkcolor=BG_INPUT, relief=tk.FLAT,
        )
        style.map(f"Dark.{cls}",
                  fieldbackground=[("readonly", BG_INPUT)],
                  foreground=[("readonly", FG)],
                  arrowcolor=[("active", ACCENT)])

    style.configure("TSpinbox", fieldbackground=BG_INPUT, background=BG_HOVER,
                    foreground=FG, arrowcolor=FG_DIM, bordercolor=BORDER,
                    arrowsize=12)
    return style


def add_mousewheel(widget: tk.Misc, canvas: tk.Canvas) -> None:
    """Bind canvas scrolling when the pointer is over `widget`."""
    def _on_wheel(event):
        delta = -1 if event.delta > 0 else 1
        canvas.yview_scroll(delta, "units")

    def _enter(_e):
        canvas.bind_all("<MouseWheel>", _on_wheel)

    def _leave(_e):
        canvas.unbind_all("<MouseWheel>")

    widget.bind("<Enter>", _enter, add="+")
    widget.bind("<Leave>", _leave, add="+")
