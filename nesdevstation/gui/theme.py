"""Оформление GUI: светлая и тёмная темы в духе палитры NES.

Тёмная тема — это те же цвета NES-палитры на тёмном фоне; акценты (выбранная
вкладка, рамка выбранной кисти) — янтарный и красно-оранжевый из палитры NES.
"""

from __future__ import annotations

from tkinter import ttk

AMBER = "#f2b134"
AMBER_DARK = "#e0a020"
TEAL = "#2a9d8f"
TEAL_DARK = "#238579"
RED = "#e76f51"
RED_DARK = "#d05c40"
SELECTED_OUTLINE = "#f4a300"

# Несколько ярких цветов из NES-палитры для полоски-акцента на приветствии.
NES_STRIPE = ("#f83800", "#f2b134", "#00a800", "#3cbcfc", "#0078f8", "#b8f818", "#f878f8", "#ffffff")

LIGHT = {
    "name": "light",
    "bg": "#f7f8fa",              # фон окна и вкладок
    "panel": "#ffffff",           # фон кнопок и полей
    "fg": "#1b1b1b",
    "muted": "#555555",           # пояснения, подписи
    "link": "#2a6f97",            # акцентный текст (инфо, выбранный цвет)
    "list_bg": "#eef1f6",         # фон списков тайлов и метатайлов
    "list_fg": "#333333",
    "canvas_border": "#9aa3b2",
    "divider": "#b8bec9",
    "log_bg": "#f4f6f9",
    "chip_bg": "#e3e7ee",         # прозрачная клетка палитры спрайтов
    "chip_fg": "#8a93a5",
    "tab_bg": "#dfe4ee",
    "tab_fg": "#1b1b1b",
    "tab_sel_bg": AMBER,
    "tab_sel_fg": "#1b1b1b",
    "tile_canvas_bg": "#1c1c1c",
    "tile_grid": "#3c3c3c",
    "preview_bg": "#101010",
    "toolbar": {
        None: ("#e6e9ef", "#d5dae3", "#1b1b1b"),
        "amber": (AMBER, AMBER_DARK, "#1b1b1b"),
        "teal": (TEAL, TEAL_DARK, "#ffffff"),
        "red": (RED, RED_DARK, "#ffffff"),
    },
}

DARK = {
    "name": "dark",
    "bg": "#12141d",
    "panel": "#232a3d",
    "fg": "#e8ebf5",
    "muted": "#9aa3b8",
    "link": "#7fc4f0",
    "list_bg": "#1f2535",
    "list_fg": "#c9d1e6",
    "canvas_border": "#3a4460",
    "divider": "#39425c",
    "log_bg": "#1b1f2b",
    "chip_bg": "#2a3145",
    "chip_fg": "#7d88a3",
    "tab_bg": "#232a3d",
    "tab_fg": "#b9c2dc",
    "tab_sel_bg": AMBER,
    "tab_sel_fg": "#1b1b1b",
    "tile_canvas_bg": "#0c0e14",
    "tile_grid": "#2a3145",
    "preview_bg": "#000000",
    "toolbar": {
        None: ("#2a3145", "#363f5a", "#e8ebf5"),
        "amber": (AMBER, AMBER_DARK, "#1b1b1b"),
        "teal": (TEAL, TEAL_DARK, "#ffffff"),
        "red": (RED, RED_DARK, "#ffffff"),
    },
}

current = LIGHT


def toggle() -> dict:
    """Переключить тему и вернуть новую палитру цветов."""
    global current
    current = DARK if current is LIGHT else LIGHT
    return current


def apply_ttk(root, t: dict) -> None:
    """Настроить ttk-стили под выбранную тему (тема clam легко перекрашивается)."""
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    root.configure(bg=t["bg"])
    style.configure(".", background=t["bg"], foreground=t["fg"], fieldbackground=t["panel"],
                    bordercolor=t["canvas_border"], lightcolor=t["bg"], darkcolor=t["bg"],
                    troughcolor=t["bg"], focuscolor=t["link"])
    style.configure("TFrame", background=t["bg"])
    style.configure("TLabel", background=t["bg"], foreground=t["fg"])
    style.configure("Muted.TLabel", background=t["bg"], foreground=t["muted"])
    style.configure("Link.TLabel", background=t["bg"], foreground=t["link"])
    style.configure("TButton", background=t["panel"], foreground=t["fg"], padding=(10, 4),
                    relief="flat", borderwidth=1)
    style.map("TButton",
              background=[("disabled", t["list_bg"]), ("pressed", t["tab_sel_bg"]), ("active", t["chip_bg"])],
              foreground=[("disabled", t["chip_fg"]), ("active", t["fg"])],
              bordercolor=[("active", SELECTED_OUTLINE)])
    style.configure("Toolbutton", background=t["panel"], foreground=t["fg"], padding=(10, 4),
                    relief="flat", borderwidth=1)
    style.map("Toolbutton",
              background=[("disabled", t["list_bg"]), ("selected", t["tab_sel_bg"]), ("active", t["chip_bg"])],
              foreground=[("disabled", t["chip_fg"]), ("selected", t["tab_sel_fg"]), ("active", t["fg"])],
              bordercolor=[("selected", AMBER_DARK), ("active", SELECTED_OUTLINE)])
    style.configure("TRadiobutton", background=t["bg"], foreground=t["fg"],
                    indicatorcolor=t["panel"], indicatorbackground=t["panel"])
    style.map("TRadiobutton",
              background=[("active", t["bg"])],
              foreground=[("active", t["fg"])],
              indicatorcolor=[("selected", AMBER)])
    style.configure("TNotebook", background=t["bg"], borderwidth=0, tabmargins=(4, 4, 4, 0))
    style.configure("TNotebook.Tab", background=t["tab_bg"], foreground=t["tab_fg"],
                    padding=(16, 7), font=("Segoe UI", 10, "bold"), borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", t["tab_sel_bg"]), ("active", t["chip_bg"])],
              foreground=[("selected", t["tab_sel_fg"]), ("active", t["fg"])],
              padding=[("selected", (16, 7))])
    for name in ("TScrollbar", "Vertical.TScrollbar", "Horizontal.TScrollbar"):
        style.configure(name, background=t["chip_bg"], troughcolor=t["bg"], bordercolor=t["bg"],
                        lightcolor=t["chip_bg"], darkcolor=t["chip_bg"], arrowcolor=t["fg"],
                        gripcount=0, arrowsize=11)
        style.map(name,
                  background=[("active", t["canvas_border"]), ("pressed", t["canvas_border"])],
                  arrowcolor=[("active", AMBER)])
    style.configure("TSeparator", background=t["divider"])
