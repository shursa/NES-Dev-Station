"""Редактор спрайтов и фоновых тайлов 8x8."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ..assets import pixels_to_tile, tile_pixels
from ..palette import rgb
from ..project import MAX_TILES
from . import theme

CELL = 30          # размер одного пикселя тайла на холсте редактирования
COLS = 6           # колонок миниатюр в списке
STEP = 42          # шаг ячейки списка


def _hex(color_index: int) -> str:
    r, g, b = rgb(color_index)
    return f"#{r:02x}{g:02x}{b:02x}"


def _thumb(pixels, colors) -> tk.PhotoImage:
    """Миниатюра 8x8 -> 32x32 (увеличена в 4 раза)."""
    img = tk.PhotoImage(width=8, height=8)
    img.put(" ".join("{" + " ".join(colors[c] for c in row) + "}" for row in pixels))
    return img.zoom(4)


class SpriteEditor(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=10)
        self.app = app
        self.project = None
        self.tileset = "spr"                      # "spr" — спрайты, "bg" — фон
        self.index = 0
        self.color = 1
        self.tool = "pencil"                      # "pencil" | "fill" | "pipette"
        self.pixels = [[0] * 8 for _ in range(8)]
        self._undo: list[tuple[str, int, list[bytes]]] = []
        self._redo: list[tuple[str, int, list[bytes]]] = []
        self._pressing = False
        self._stroke_pushed = False
        self._thumbs: list[tk.PhotoImage] = []
        self._thumb_items: list[int] = []
        self._cell_items = [[0] * 8 for _ in range(8)]
        self._tool_buttons: list[tk.Widget] = []
        self._build_ui()
        self._set_tools_enabled(False)
        self._update_tool_hint()
        self._update_history_buttons()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Редактор спрайтов", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Label(top, text="    Набор тайлов:").pack(side="left")
        self.ts_var = tk.StringVar(value="spr")
        ttk.Radiobutton(top, text="Спрайты ($1000)", value="spr", variable=self.ts_var,
                        command=self._on_tileset).pack(side="left", padx=(8, 2))
        ttk.Radiobutton(top, text="Фон ($0000)", value="bg", variable=self.ts_var,
                        command=self._on_tileset).pack(side="left", padx=(2, 14))
        for text, cmd in (("＋ Новый тайл", self._add_tile), ("Копия", self._copy_tile),
                          ("Очистить", self._clear_tile), ("Отразить ↔", lambda: self._flip("x")),
                          ("Отразить ↕", lambda: self._flip("y"))):
            b = ttk.Button(top, text=text, command=cmd)
            b.pack(side="left", padx=2)
            self._tool_buttons.append(b)

        tools = ttk.Frame(self)
        tools.pack(fill="x", pady=(8, 0))
        ttk.Label(tools, text="Инструмент:").pack(side="left")
        self.tool_var = tk.StringVar(value="pencil")
        for value, text in (("pencil", "Карандаш"), ("fill", "Заливка"), ("pipette", "Пипетка")):
            ttk.Radiobutton(tools, text=text, value=value, variable=self.tool_var,
                            style="Toolbutton", command=self._on_tool).pack(side="left", padx=(6, 0))
        ttk.Separator(tools, orient="vertical").pack(side="left", fill="y", padx=10)
        self._undo_btn = ttk.Button(tools, text="↶ Отменить", command=self.undo)
        self._undo_btn.pack(side="left")
        self._redo_btn = ttk.Button(tools, text="↷ Повторить", command=self.redo)
        self._redo_btn.pack(side="left", padx=(4, 0))
        ttk.Label(tools, text="  Ctrl+Z / Ctrl+Y", style="Muted.TLabel").pack(side="left", padx=(8, 0))

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(10, 0))

        # ---- список тайлов ----
        left = ttk.Frame(body)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Тайлы (клик — выбрать)").pack(anchor="w", pady=(0, 4))
        lf = ttk.Frame(left)
        lf.pack(fill="y", expand=True)
        self.list_canvas = tk.Canvas(lf, width=COLS * STEP + 6, height=440,
                                     bg=theme.current["list_bg"], highlightthickness=1,
                                     highlightbackground=theme.current["canvas_border"])
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.list_canvas.yview)
        self.list_canvas.configure(yscrollcommand=sb.set)
        self.list_canvas.pack(side="left", fill="y")
        sb.pack(side="left", fill="y")
        self.list_canvas.bind("<Button-1>", self._on_list_click)
        self.list_canvas.bind("<MouseWheel>",
                              lambda e: self.list_canvas.yview_scroll(int(-e.delta / 120) * 2, "units"))

        # ---- холст редактирования ----
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True, padx=(18, 0))
        self.info_var = tk.StringVar(value="Проект не открыт")
        ttk.Label(right, textvariable=self.info_var, font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.tool_hint_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.tool_hint_var, wraplength=560, justify="left",
                  style="TLabel").pack(anchor="w", pady=(2, 8))
        row = ttk.Frame(right)
        row.pack(anchor="w")
        side = 8 * CELL
        self.canvas = tk.Canvas(row, width=side, height=side, bg=theme.current["tile_canvas_bg"],
                                highlightthickness=2, highlightbackground=theme.current["tile_grid"],
                                cursor="pencil")
        self.canvas.pack(side="left")
        self.canvas.bind("<Button-1>", lambda e: self._press(e, False))
        self.canvas.bind("<B1-Motion>", lambda e: self._drag(e, False))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._release())
        self.canvas.bind("<Button-3>", lambda e: self._press(e, True))
        self.canvas.bind("<B3-Motion>", lambda e: self._drag(e, True))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._release())

        pal_col = ttk.Frame(row)
        pal_col.pack(side="left", anchor="n", padx=(18, 0))
        ttk.Label(pal_col, text="Цвет пикселя:").pack(anchor="w", pady=(0, 4))
        self.swatches: list[tk.Canvas] = []
        self.swatch_labels: list[tk.Label] = []
        for c in range(4):
            line = ttk.Frame(pal_col)
            line.pack(anchor="w", pady=3)
            sw = tk.Canvas(line, width=44, height=44, highlightthickness=3,
                           highlightbackground=theme.current["canvas_border"], cursor="hand2")
            sw.pack(side="left")
            sw.bind("<Button-1>", lambda e, col=c: self._pick_color(col))
            lbl = ttk.Label(line, text="", width=18)
            lbl.pack(side="left", padx=(8, 0))
            lbl.bind("<Button-1>", lambda e, col=c: self._pick_color(col))
            self.swatches.append(sw)
            self.swatch_labels.append(lbl)
        ttk.Label(pal_col, text="Цвета берутся из палитры 0\nсоответствующего набора.\n"
                                "Менять цвета — во вкладке «Палитры».",
                  style="Muted.TLabel").pack(anchor="w", pady=(10, 0))

        self.hint_var = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.hint_var, style="Muted.TLabel").pack(anchor="w", pady=(8, 0))

    def _set_tools_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for b in self._tool_buttons:
            b.configure(state=state)

    def _update_tool_hint(self) -> None:
        if self.tool == "fill":
            text = ("Заливка: ЛКМ — залить область выбранным цветом, ПКМ — цветом 0. "
                    "Заливается вся связная область одинаковых пикселей.")
        elif self.tool == "pipette":
            text = "Пипетка: клик по пикселю — взять его цвет (он станет выбранным цветом)."
        else:
            text = ("Карандаш: ЛКМ — рисовать выбранным цветом, ПКМ — стереть (цвет 0). "
                    "Тайл 8×8 пикселей.")
        self.tool_hint_var.set(text)

    def _on_tool(self) -> None:
        self.tool = self.tool_var.get()
        self.canvas.configure(cursor={"fill": "spraycan", "pipette": "tcross"}.get(self.tool, "pencil"))
        self._update_tool_hint()

    def _update_history_buttons(self) -> None:
        if not hasattr(self, "_undo_btn"):
            return
        can = self.project is not None
        self._undo_btn.configure(state="normal" if can and self._undo else "disabled")
        self._redo_btn.configure(state="normal" if can and self._redo else "disabled")

    def _record(self) -> None:
        """Запомнить состояние набора перед изменением (для отмены)."""
        self._undo.append((self.tileset, self.index, list(self._target())))
        if len(self._undo) > 100:
            self._undo.pop(0)
        self._redo.clear()
        self._update_history_buttons()

    def undo(self) -> bool:
        if self.project is None or not self._undo:
            return False
        self._redo.append((self.tileset, self.index, list(self._target())))
        tileset, index, tiles = self._undo.pop()
        self._restore(tileset, index, tiles)
        self.hint_var.set("Отменено")
        return True

    def redo(self) -> bool:
        if self.project is None or not self._redo:
            return False
        self._undo.append((self.tileset, self.index, list(self._target())))
        tileset, index, tiles = self._redo.pop()
        self._restore(tileset, index, tiles)
        self.hint_var.set("Повторено")
        return True

    def _restore(self, tileset: str, index: int, tiles: list[bytes]) -> None:
        self.tileset = tileset
        self.ts_var.set(tileset)
        tgt = self._target()
        tgt[:] = tiles
        self.index = max(0, min(index, len(tgt) - 1))
        self._ensure_not_empty()
        self._after_change(full=True)
        self._update_history_buttons()
        self.app.tab_character.invalidate_undo()
        self.app.mark_dirty()

    # ------------------------------------------------------------- данные
    def _target(self) -> list[bytes]:
        return self.project.sprites if self.tileset == "spr" else self.project.tiles

    def _palette(self) -> list[int]:
        return self.project.palette_spr[0] if self.tileset == "spr" else self.project.palette_bg[0]

    def _colors(self) -> list[str]:
        return [_hex(c) for c in self._palette()]

    def set_project(self, project) -> None:
        self.project = project
        self.ts_var.set("spr")
        self.tileset = "spr"
        self.index = 0
        self.tool = "pencil"
        self.tool_var.set("pencil")
        self._undo.clear()
        self._redo.clear()
        self._pressing = False
        self._stroke_pushed = False
        self.hint_var.set("")
        self._set_tools_enabled(True)
        self._on_tool()
        self._ensure_not_empty()
        self._after_change(full=True)
        self._update_history_buttons()

    def refresh_palette(self) -> None:
        """Перерисовать цвета и миниатюры после правки палитры во вкладке «Палитры»."""
        if self.project is None:
            return
        self._load_pixels()
        self._update_swatches()
        self._draw_canvas()
        self._rebuild_list()
        self._update_info()

    def reload_after_characters(self) -> None:
        """Тайлы персонажей изменились — обновить список и сбросить историю отмены.

        История отмены в «Спрайтах» хранит снимок всего набора, поэтому после
        правок во вкладке «Персонажи» её нужно начать заново.
        """
        if self.project is None:
            return
        self._undo.clear()
        self._redo.clear()
        self._ensure_not_empty()
        self._after_change(full=True)
        self._update_history_buttons()

    def _locked(self) -> bool:
        """Выбран тайл, нарисованный персонажем (правится во вкладке «Персонажи»)."""
        return (self.project is not None and self.tileset == "spr"
                and self.index in self.project.character_tiles)

    def _warn_locked(self) -> bool:
        if not self._locked():
            return False
        self.hint_var.set("Этот тайл нарисован персонажем — правьте кадр во вкладке «Персонажи».")
        return True

    def apply_theme(self) -> None:
        """Перекрасить tk-холсты под текущую тему (ttk-стили обновляет App)."""
        t = theme.current
        self.list_canvas.configure(bg=t["list_bg"], highlightbackground=t["canvas_border"])
        self.canvas.configure(bg=t["tile_canvas_bg"], highlightbackground=t["tile_grid"])
        if self.project is not None:
            self._load_pixels()
            self._update_swatches()
            self._draw_canvas()
            self._rebuild_list()
            self._update_info()

    def _ensure_not_empty(self) -> None:
        tgt = self._target()
        if not tgt:
            tgt.append(bytes(16))
        self.index = max(0, min(self.index, len(tgt) - 1))

    def _load_pixels(self) -> None:
        tgt = self._target()
        if 0 <= self.index < len(tgt):
            self.pixels = tile_pixels(tgt[self.index])
        else:
            self.pixels = [[0] * 8 for _ in range(8)]

    # ---------------------------------------------------------- отрисовка
    def _after_change(self, full: bool = False) -> None:
        if self.project is None:
            return
        self._load_pixels()
        self._update_swatches()
        self._draw_canvas()
        if full:
            self._rebuild_list()
        else:
            self._update_thumb(self.index)
            self._mark_selection()
        self._update_info()

    def _update_info(self) -> None:
        tgt = self._target()
        name = "Спрайты" if self.tileset == "spr" else "Фон"
        text = f"{name}: тайл {self.index} (всего {len(tgt)}, максимум {MAX_TILES})"
        if self._locked():
            text += " · тайл персонажа (не редактируется здесь)"
        self.info_var.set(text)

    def _update_swatches(self) -> None:
        pal = self._palette()
        colors = self._colors()
        names = ["фон / прозрачный", "цвет 1", "цвет 2", "цвет 3"]
        for c, (sw, lbl) in enumerate(zip(self.swatches, self.swatch_labels)):
            sw.configure(bg=colors[c],
                         highlightbackground=theme.SELECTED_OUTLINE if c == self.color
                         else theme.current["canvas_border"])
            mark = "● " if c == self.color else "○ "
            lbl.configure(text=f"{mark}{names[c]}  (${pal[c]:02X})")

    def _draw_canvas(self) -> None:
        self.canvas.delete("all")
        colors = self._colors()
        grid_line = theme.current["tile_grid"]
        for r in range(8):
            for c in range(8):
                self._cell_items[r][c] = self.canvas.create_rectangle(
                    c * CELL, r * CELL, (c + 1) * CELL, (r + 1) * CELL,
                    fill=colors[self.pixels[r][c]], outline=grid_line)

    def _rebuild_list(self) -> None:
        self.list_canvas.delete("all")
        self._thumbs = []
        self._thumb_items = []
        colors = self._colors()
        tgt = self._target()
        rows = max(1, (len(tgt) + COLS - 1) // COLS)
        for i, data in enumerate(tgt):
            img = _thumb(tile_pixels(data), colors)
            x = 5 + (i % COLS) * STEP
            y = 5 + (i // COLS) * STEP
            item = self.list_canvas.create_image(x, y, anchor="nw", image=img)
            self._thumbs.append(img)
            self._thumb_items.append(item)
            self.list_canvas.create_text(x + 1, y + 31, anchor="nw", text=str(i),
                                         fill=theme.current["list_fg"], font=("Segoe UI", 7))
        self._list_height = rows * STEP + 8
        self.list_canvas.configure(scrollregion=(0, 0, COLS * STEP + 6, self._list_height))
        self._mark_selection()

    def _update_thumb(self, i: int) -> None:
        tgt = self._target()
        if not (0 <= i < len(tgt)) or i >= len(self._thumb_items):
            return
        img = _thumb(tile_pixels(tgt[i]), self._colors())
        self._thumbs[i] = img
        self.list_canvas.itemconfigure(self._thumb_items[i], image=img)

    def _mark_selection(self) -> None:
        self.list_canvas.delete("sel")
        if not self._thumb_items:
            return
        x = 5 + (self.index % COLS) * STEP
        y = 5 + (self.index // COLS) * STEP
        self.list_canvas.create_rectangle(x - 2, y - 2, x + 33, y + 33, outline=theme.SELECTED_OUTLINE,
                                          width=3, tags="sel")
        # прокручиваем список так, чтобы выбранный тайл был виден
        h = max(1, getattr(self, "_list_height", 1))
        top, bottom = self.list_canvas.yview()
        if bottom - top < 0.999:                     # список не помещается целиком
            if (y - 3) / h < top:
                self.list_canvas.yview_moveto(max(0.0, (y - 3) / h))
            elif (y + STEP) / h > bottom:
                self.list_canvas.yview_moveto(max(0.0, (y + STEP) / h - (bottom - top)))

    # ------------------------------------------------------------ события
    def _on_list_click(self, e) -> None:
        if self.project is None:
            return
        cx = self.list_canvas.canvasx(e.x)
        cy = self.list_canvas.canvasy(e.y)
        col = int((cx - 5) // STEP)
        row = int((cy - 5) // STEP)
        if not (0 <= col < COLS):
            return
        idx = row * COLS + col
        if 0 <= idx < len(self._target()):
            self._select_index(idx)

    def _select_index(self, idx: int) -> None:
        if idx == self.index:
            return
        self.index = idx
        self._load_pixels()
        self._draw_canvas()
        self._mark_selection()
        self._update_info()

    def _on_tileset(self) -> None:
        if self.project is None:
            return
        self.tileset = self.ts_var.get()
        self.index = 0
        self._ensure_not_empty()
        self._after_change(full=True)

    def _pick_color(self, c: int) -> None:
        self.color = c
        if self.project is not None:
            self._update_swatches()

    def _cell_at(self, e) -> tuple[int, int] | None:
        col = int(e.x // CELL)
        row = int(e.y // CELL)
        if 0 <= col < 8 and 0 <= row < 8:
            return row, col
        return None

    def _press(self, e, erase: bool) -> None:
        if self.project is None:
            return
        self._pressing = True
        self._stroke_pushed = False
        self._apply_tool(e, erase)

    def _drag(self, e, erase: bool) -> None:
        if self.project is None:
            return
        if self.tool == "pencil":
            self._apply_tool(e, erase)

    def _release(self) -> None:
        self._pressing = False
        self._stroke_pushed = False

    def _apply_tool(self, e, erase: bool) -> None:
        if self.tool == "pipette":
            self._pick_pixel(e)
        elif self.tool == "fill":
            self._fill(e, 0 if erase else self.color)
        else:
            self._paint(e, erase)

    def _paint(self, e, erase: bool) -> None:
        if self.project is None or self._warn_locked():
            return
        pos = self._cell_at(e)
        if pos is None:
            return
        row, col = pos
        c = 0 if erase else self.color
        if self.pixels[row][col] == c:
            return
        if not self._stroke_pushed:
            self._record()
            self._stroke_pushed = True
        self.pixels[row][col] = c
        self.canvas.itemconfigure(self._cell_items[row][col], fill=self._colors()[c])
        self._commit()
        if not self._pressing:
            self._stroke_pushed = False

    def _fill(self, e, c: int) -> None:
        if self.project is None or self._warn_locked():
            return
        pos = self._cell_at(e)
        if pos is None:
            return
        row, col = pos
        target = self.pixels[row][col]
        if target == c:
            return
        self._record()
        stack = [(row, col)]
        while stack:
            r, k = stack.pop()
            if self.pixels[r][k] != target:
                continue
            self.pixels[r][k] = c
            for nr, nk in ((r - 1, k), (r + 1, k), (r, k - 1), (r, k + 1)):
                if 0 <= nr < 8 and 0 <= nk < 8 and self.pixels[nr][nk] == target:
                    stack.append((nr, nk))
        self._draw_canvas()
        self._commit()
        self.hint_var.set(f"Заливка: цвет {c}")

    def _pick_pixel(self, e) -> None:
        if self.project is None:
            return
        pos = self._cell_at(e)
        if pos is None:
            return
        row, col = pos
        self.color = self.pixels[row][col]
        self._update_swatches()
        self.hint_var.set(f"Взят цвет {self.color} (пиксель {row + 1},{col + 1})")

    def _commit(self) -> None:
        self._target()[self.index] = pixels_to_tile(self.pixels)
        self._update_thumb(self.index)
        self.app.tab_character.invalidate_undo()
        self.app.mark_dirty()

    # ------------------------------------------------------------- кнопки
    def _add_new(self, data: bytes) -> bool:
        tgt = self._target()
        if len(tgt) >= MAX_TILES:
            messagebox.showwarning(
                "Лимит NES",
                "В таблице шаблонов NES не больше 256 тайлов (4 КБ при 16 байтах на тайл).\n"
                "Удалите лишние тайлы или используйте другой набор.",
                parent=self)
            return False
        self._record()
        tgt.append(data)
        self.index = len(tgt) - 1
        self._after_change(full=True)
        self.app.tab_character.invalidate_undo()
        self.app.mark_dirty()
        return True

    def _add_tile(self) -> None:
        if self.project is not None:
            self._add_new(bytes(16))

    def _copy_tile(self) -> None:
        if self.project is not None:
            self._add_new(self._target()[self.index])

    def _clear_tile(self) -> None:
        if self.project is None or self._warn_locked():
            return
        if all(v == 0 for row in self.pixels for v in row):
            return
        self._record()
        self.pixels = [[0] * 8 for _ in range(8)]
        self._draw_canvas()
        self._commit()

    def _flip(self, axis: str) -> None:
        if self.project is None or self._warn_locked():
            return
        self._record()
        if axis == "x":
            self.pixels = [list(reversed(row)) for row in self.pixels]
        else:
            self.pixels = list(reversed(self.pixels))
        self._draw_canvas()
        self._commit()
