"""Редактор палитр NES: 4 фоновые и 4 спрайтовые палитры, 64 цвета."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ..palette import NES_PALETTE_HEX
from . import theme

SWATCH = 46        # размер ячейки палитры
GRID_SWATCH = 30   # размер ячейки таблицы 64 цветов
GRID_COLS = 16
SELECTED_OUTLINE = theme.SELECTED_OUTLINE


def _hex(color_index: int) -> str:
    return "#" + NES_PALETTE_HEX[color_index & 0x3F]


class PaletteEditor(ttk.Frame):
    """Вкладка «Палитры»: выбираешь ячейку палитры слева и цвет из таблицы справа."""

    def __init__(self, master, app):
        super().__init__(master, padding=10)
        self.app = app
        self.project = None
        self.sel: tuple[str, int, int] = ("bg", 0, 1)   # (группа, палитра, цвет)
        self.bg_cells: list[list[tk.Canvas]] = []
        self.spr_cells: list[list[tk.Canvas]] = []
        self.spr_marks: list[list[int | None]] = []
        self.color_cells: list[tk.Canvas] = []
        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Редактор палитр", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Label(top, text="    Кликните ячейку палитры, затем выберите цвет. "
                            "Изменения попадут в ROM при сборке.").pack(side="left")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(12, 0))

        left = ttk.Frame(body)
        left.pack(side="left", anchor="n")
        self._build_group(left, "bg", "Фон — 4 палитры",
                          "Цвет 0 у фона общий для всего экрана: меняется сразу во всех палитрах.")
        self._build_group(left, "spr", "Спрайты — 4 палитры",
                          "Цвет 0 у спрайтов прозрачный — его выбрать нельзя.")

        right = ttk.Frame(body)
        right.pack(side="left", anchor="n", padx=(26, 0))
        ttk.Label(right, text="Цвета NES (64)", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.sel_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.sel_var, style="Link.TLabel").pack(anchor="w", pady=(2, 8))
        grid = ttk.Frame(right)
        grid.pack(anchor="w")
        for idx in range(64):
            r, c = divmod(idx, GRID_COLS)
            cv = tk.Canvas(grid, width=GRID_SWATCH, height=GRID_SWATCH, bg=_hex(idx),
                           highlightthickness=2, highlightbackground=theme.current["divider"],
                           cursor="hand2")
            cv.grid(row=r, column=c, padx=1, pady=1)
            cv.bind("<Button-1>", lambda e, i=idx: self._apply_color(i))
            self.color_cells.append(cv)
        ttk.Label(right, text="В каждой палитре 4 цвета. Какой палитрой рисовать блок 2×2 тайла,\n"
                              "выбирается в редакторе метатайла на вкладке «Экран».",
                  style="Muted.TLabel", justify="left").pack(anchor="w", pady=(10, 0))

    def _build_group(self, parent, group: str, title: str, note: str) -> None:
        ttk.Label(parent, text=title, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(parent, text=note, style="Muted.TLabel").pack(anchor="w", pady=(0, 6))
        block = ttk.Frame(parent)
        block.pack(anchor="w", pady=(0, 12))
        cells: list[list[tk.Canvas]] = []
        marks: list[list[int | None]] = []
        for p in range(4):
            row = ttk.Frame(block)
            row.pack(anchor="w", pady=2)
            ttk.Label(row, text=f"Палитра {p}", width=10).pack(side="left")
            prow: list[tk.Canvas] = []
            mrow: list[int | None] = []
            for c in range(4):
                transparent = group == "spr" and c == 0
                cv = tk.Canvas(row, width=SWATCH, height=SWATCH, highlightthickness=3,
                               highlightbackground=theme.current["canvas_border"],
                               cursor="arrow" if transparent else "hand2")
                cv.pack(side="left", padx=3)
                if transparent:
                    cv.configure(bg=theme.current["chip_bg"])
                    mark = cv.create_text(SWATCH // 2 + 1, SWATCH // 2 + 1, text="—",
                                          fill=theme.current["chip_fg"], font=("Segoe UI", 14))
                    mrow.append(mark)
                else:
                    mrow.append(None)
                    cv.bind("<Button-1>", lambda e, g=group, pp=p, cc=c: self._select(g, pp, cc))
                prow.append(cv)
            cells.append(prow)
            marks.append(mrow)
        if group == "bg":
            self.bg_cells = cells
        else:
            self.spr_cells = cells
            self.spr_marks = marks

    # ------------------------------------------------------------- данные
    def set_project(self, project) -> None:
        self.project = project
        self.sel = ("bg", 0, 1)
        self._refresh()

    def _selected_cell(self) -> tuple[str, int, int]:
        return self.sel

    def _select(self, group: str, pal: int, col: int) -> None:
        if self.project is None:
            return
        if group == "bg" and col == 0:
            pal = 0                                   # общий цвет фона у всех палитр
        if group == "spr" and col == 0:
            return                                    # прозрачный цвет спрайтов
        self.sel = (group, pal, col)
        self._refresh()

    def _apply_color(self, color_index: int) -> None:
        if self.project is None:
            return
        group, pal, col = self.sel
        color_index &= 0x3F
        if group == "bg":
            if col == 0:
                for p in range(4):
                    self.project.palette_bg[p][0] = color_index
            else:
                self.project.palette_bg[pal][col] = color_index
        else:
            if col == 0:
                return
            self.project.palette_spr[pal][col] = color_index
        self._refresh()
        self.app.on_palette_changed()

    # ---------------------------------------------------------- отрисовка
    def _color_at(self, group: str, pal: int, col: int) -> int:
        if group == "bg":
            if col == 0:
                return self.project.palette_bg[0][0] & 0x3F
            return self.project.palette_bg[pal][col] & 0x3F
        return self.project.palette_spr[pal][col] & 0x3F

    def _is_selected(self, group: str, pal: int, col: int) -> bool:
        if group == "bg" and col == 0:
            return self.sel == ("bg", 0, 0)
        if group == "spr" and col == 0:
            return False
        return self.sel == (group, pal, col)

    def apply_theme(self) -> None:
        """Перекрасить tk-холсты под текущую тему (ttk-стили обновляет App)."""
        self._refresh()

    def _refresh(self) -> None:
        t = theme.current
        for p in range(4):
            cv = self.spr_cells[p][0]
            cv.configure(bg=t["chip_bg"])
            mark = self.spr_marks[p][0]
            if mark is not None:
                cv.itemconfigure(mark, fill=t["chip_fg"])
        if self.project is None:
            return
        for group, cells in (("bg", self.bg_cells), ("spr", self.spr_cells)):
            for p in range(4):
                for c in range(4):
                    if group == "spr" and c == 0:
                        continue
                    cv = cells[p][c]
                    cv.configure(bg=_hex(self._color_at(group, p, c)),
                                 highlightbackground=SELECTED_OUTLINE if self._is_selected(group, p, c)
                                 else t["canvas_border"])
        group, pal, col = self.sel
        cur = self._color_at(group, pal, col)
        group_name = "Фон" if group == "bg" else "Спрайты"
        self.sel_var.set(f"Выбрано: {group_name} · палитра {pal} · цвет {col}   →   сейчас ${cur:02X}")
        for i, cv in enumerate(self.color_cells):
            cv.configure(highlightbackground=SELECTED_OUTLINE if i == cur else t["divider"])
