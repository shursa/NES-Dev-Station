"""Редактор экрана: карта метатайлов 16×16 (4 тайла + палитра), сетка 16×15."""

from __future__ import annotations

import base64
import tkinter as tk
from tkinter import messagebox, ttk

from ..assets import tile_pixels
from ..builder import SCREEN_H, SCREEN_W
from ..palette import rgb
from ..png import encode_png
from ..project import MAX_METATILES, META_COLS, META_ROWS, Metatile
from . import theme

ZOOM = 2
CELL = 16 * ZOOM                 # 32 px на метатайл
LIST_COLS = 4
LIST_STEP = 46
TILE_COLS = 6
TILE_STEP = 46
DIALOG_ZOOM = 8
DIALOG_CELL = 16 * DIALOG_ZOOM   # 128 px


def _pixels_to_photo(pixels, width: int, height: int, zoom: int = 1) -> tk.PhotoImage:
    data = base64.b64encode(encode_png(width, height, pixels))
    img = tk.PhotoImage(data=data)
    return img.zoom(zoom, zoom) if zoom != 1 else img


def _palette_colors(project, pal_index: int) -> list[tuple[int, int, int]]:
    """4 RGB-цвета фоновой палитры; цвет 0 — общий фон экрана ($3F00)."""
    pal = project.palette_bg[pal_index & 3]
    return [rgb(project.palette_bg[0][0]), rgb(pal[1]), rgb(pal[2]), rgb(pal[3])]


def _tile_grid(project, tile_index: int, cache: dict) -> list[list[int]]:
    if tile_index not in cache:
        data = project.tiles[tile_index] if 0 <= tile_index < len(project.tiles) else bytes(16)
        cache[tile_index] = tile_pixels(data)
    return cache[tile_index]


def render_metatile(project, meta: Metatile, cache: dict | None = None) -> list[tuple[int, int, int]]:
    """Метатайл 16×16 -> плоский список RGB-пикселей (256 штук)."""
    cache = {} if cache is None else cache
    colors = _palette_colors(project, meta.palette)
    out = [colors[0]] * 256
    for slot, tile_index in enumerate(meta.tiles[:4]):
        grid = _tile_grid(project, tile_index, cache)
        ox = 8 if slot in (1, 3) else 0
        oy = 8 if slot in (2, 3) else 0
        for y in range(8):
            base = (oy + y) * 16 + ox
            row = grid[y]
            for x in range(8):
                out[base + x] = colors[row[x]]
    return out


def render_screen(project) -> list[tuple[int, int, int]]:
    """Экран 256×240 по screen_tiles/screen_palettes (как его покажет NES)."""
    backdrop = rgb(project.palette_bg[0][0])
    out = [backdrop] * (SCREEN_W * SCREEN_H)
    cache: dict = {}
    pal_colors = [_palette_colors(project, p) for p in range(4)]
    for row in range(SCREEN_H // 8):
        for col in range(SCREEN_W // 8):
            grid = _tile_grid(project, project.screen_tiles[row][col], cache)
            colors = pal_colors[project.screen_palettes[row >> 1][col >> 1] & 3]
            x0, y0 = col * 8, row * 8
            for y in range(8):
                base = (y0 + y) * SCREEN_W + x0
                src = grid[y]
                for x in range(8):
                    out[base + x] = colors[src[x]]
    return out


class ScreenEditor(ttk.Frame):
    """Вкладка «Экран»: рисуем карту метатайлов мышкой."""

    def __init__(self, master, app):
        super().__init__(master, padding=10)
        self.app = app
        self.project = None
        self.meta_index = 0
        self._screen_photo = None
        self._thumbs: list[tk.PhotoImage] = []
        self._thumb_items: list[int] = []
        self._undo: list[tuple[int, list[list[int]], list[Metatile]]] = []
        self._redo: list[tuple[int, list[list[int]], list[Metatile]]] = []
        self._pressing = False
        self._stroke_pushed = False
        self._build_ui()
        self._set_tools_enabled(False)
        self._update_history_buttons()

    def _build_ui(self) -> None:
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Редактор экрана", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Label(top, text="    Экран 32×30 тайлов = 16×15 метатайлов 16×16. "
                            "ЛКМ — поставить выбранный метатайл, ПКМ — стереть.").pack(side="left")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(10, 0))

        left = ttk.Frame(body)
        left.pack(side="left", anchor="n")
        self.canvas = tk.Canvas(left, width=SCREEN_W * ZOOM, height=SCREEN_H * ZOOM,
                                bg=theme.current["preview_bg"], highlightthickness=1,
                                highlightbackground=theme.current["canvas_border"], cursor="pencil")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", lambda e: self._press(e, False))
        self.canvas.bind("<B1-Motion>", lambda e: self._drag(e, False))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._release())
        self.canvas.bind("<Button-3>", lambda e: self._press(e, True))
        self.canvas.bind("<B3-Motion>", lambda e: self._drag(e, True))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._release())

        right = ttk.Frame(body)
        right.pack(side="left", anchor="n", padx=(18, 0))
        ttk.Label(right, text="Метатайлы (клик — выбрать кисть)",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w")
        self.info_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.info_var, style="Link.TLabel", wraplength=300,
                  justify="left").pack(anchor="w", pady=(2, 6))

        lf = ttk.Frame(right)
        lf.pack(anchor="w")
        self.list_canvas = tk.Canvas(lf, width=LIST_COLS * LIST_STEP + 8, height=380,
                                     bg=theme.current["list_bg"], highlightthickness=1,
                                     highlightbackground=theme.current["canvas_border"])
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.list_canvas.yview)
        self.list_canvas.configure(yscrollcommand=sb.set)
        self.list_canvas.pack(side="left")
        sb.pack(side="left", fill="y")
        self.list_canvas.bind("<Button-1>", self._on_list_click)
        self.list_canvas.bind("<MouseWheel>",
                              lambda e: self.list_canvas.yview_scroll(int(-e.delta / 120) * 2, "units"))

        btns = ttk.Frame(right)
        btns.pack(anchor="w", pady=(8, 0))
        self._tool_buttons: list[tk.Widget] = []
        for text, cmd in (("＋ Новый…", self._new_metatile), ("Изменить…", self._edit_metatile)):
            b = ttk.Button(btns, text=text, command=cmd)
            b.pack(side="left", padx=(0, 4))
            self._tool_buttons.append(b)
        hbtns = ttk.Frame(right)
        hbtns.pack(anchor="w", pady=(4, 0))
        self._undo_btn = ttk.Button(hbtns, text="↶ Отменить", command=self.undo)
        self._undo_btn.pack(side="left", padx=(0, 4))
        self._redo_btn = ttk.Button(hbtns, text="↷ Повторить", command=self.redo)
        self._redo_btn.pack(side="left", padx=(0, 4))
        self._clear_btn = ttk.Button(right, text="Очистить экран", command=self._clear_screen)
        self._clear_btn.pack(anchor="w", pady=(4, 0))
        ttk.Label(right, text="Метатайл = 4 фоновых тайла 2×2 + палитра (0..3).\n"
                              "Пустой метатайл можно нарисовать ПКМ — он создастся сам.\n"
                              "Отмена и повтор — Ctrl+Z / Ctrl+Y.",
                  style="Muted.TLabel", justify="left").pack(anchor="w", pady=(8, 0))

    def _set_tools_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for b in self._tool_buttons:
            b.configure(state=state)
        self._clear_btn.configure(state=state)
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        if not hasattr(self, "_undo_btn"):
            return
        self._undo_btn.configure(state="normal" if self.project is not None and self._undo else "disabled")
        self._redo_btn.configure(state="normal" if self.project is not None and self._redo else "disabled")

    def _snapshot(self) -> tuple[int, list[list[int]], list[Metatile]]:
        return (self.meta_index,
                [list(row) for row in self.project.map_meta],
                [Metatile(tiles=list(m.tiles), palette=m.palette) for m in self.project.metatiles])

    def _record(self) -> None:
        self._undo.append(self._snapshot())
        if len(self._undo) > 60:
            self._undo.pop(0)
        self._redo.clear()
        self._update_history_buttons()

    def _restore(self, snap: tuple[int, list[list[int]], list[Metatile]]) -> None:
        meta_index, map_meta, metatiles = snap
        self.project.map_meta = [list(row) for row in map_meta]
        self.project.metatiles = [Metatile(tiles=list(m.tiles), palette=m.palette) for m in metatiles]
        self.meta_index = max(0, min(meta_index, max(0, len(self.project.metatiles) - 1)))
        self.project.apply_meta_map()
        self._render_all()
        self._update_history_buttons()
        self.app.mark_dirty()

    def undo(self) -> bool:
        if self.project is None or not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._restore(self._undo.pop())
        return True

    def redo(self) -> bool:
        if self.project is None or not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._restore(self._redo.pop())
        return True

    # ------------------------------------------------------------- данные
    def set_project(self, project) -> None:
        self.project = project
        self.meta_index = 0
        self._undo.clear()
        self._redo.clear()
        self._pressing = False
        self._stroke_pushed = False
        self._set_tools_enabled(True)
        if project.metatiles:
            project.apply_meta_map()
        self._render_all()

    def refresh_colors(self) -> None:
        """Палитра изменилась — перерисовать экран и миниатюры."""
        if self.project is None:
            return
        self._render_all()

    def apply_theme(self) -> None:
        """Перекрасить tk-холсты под текущую тему (ttk-стили обновляет App)."""
        t = theme.current
        self.canvas.configure(bg=t["preview_bg"], highlightbackground=t["canvas_border"])
        self.list_canvas.configure(bg=t["list_bg"], highlightbackground=t["canvas_border"])
        if self.project is not None:
            self._render_all()

    def _render_all(self) -> None:
        self._render_screen()
        self._rebuild_list()
        self._update_info()

    def _render_screen(self) -> None:
        self.canvas.delete("all")
        self._screen_photo = None
        if self.project is None or not self.project.metatiles:
            return
        self._screen_photo = _pixels_to_photo(render_screen(self.project), SCREEN_W, SCREEN_H, ZOOM)
        self.canvas.create_image(0, 0, anchor="nw", image=self._screen_photo)
        w, h = SCREEN_W * ZOOM, SCREEN_H * ZOOM
        for c in range(META_COLS + 1):
            self.canvas.create_line(c * CELL, 0, c * CELL, h, fill="#000000", dash=(2, 4))
        for r in range(META_ROWS + 1):
            self.canvas.create_line(0, r * CELL, w, r * CELL, fill="#000000", dash=(2, 4))

    def _rebuild_list(self) -> None:
        self.list_canvas.delete("all")
        self._thumbs = []
        self._thumb_items = []
        if self.project is None:
            return
        cache: dict = {}
        for i, mt in enumerate(self.project.metatiles):
            photo = _pixels_to_photo(render_metatile(self.project, mt, cache), 16, 16, ZOOM)
            x = 5 + (i % LIST_COLS) * LIST_STEP
            y = 5 + (i // LIST_COLS) * LIST_STEP
            item = self.list_canvas.create_image(x, y, anchor="nw", image=photo)
            self._thumbs.append(photo)
            self._thumb_items.append(item)
            self.list_canvas.create_text(x, y + 32, anchor="nw", text=str(i),
                                         fill=theme.current["list_fg"], font=("Segoe UI", 7))
        rows = max(1, (len(self.project.metatiles) + LIST_COLS - 1) // LIST_COLS)
        self.list_canvas.configure(scrollregion=(0, 0, LIST_COLS * LIST_STEP + 8, rows * LIST_STEP + 8))
        self._mark_selection()

    def _mark_selection(self) -> None:
        self.list_canvas.delete("sel")
        if self.project is None or not (0 <= self.meta_index < len(self.project.metatiles)):
            return
        x = 5 + (self.meta_index % LIST_COLS) * LIST_STEP
        y = 5 + (self.meta_index // LIST_COLS) * LIST_STEP
        self.list_canvas.create_rectangle(x - 2, y - 2, x + 33, y + 33, outline=theme.SELECTED_OUTLINE,
                                          width=3, tags="sel")
        h = max(1, (len(self.project.metatiles) + LIST_COLS - 1) // LIST_COLS * LIST_STEP + 8)
        top, bottom = self.list_canvas.yview()
        if bottom - top < 0.999:
            if (y - 3) / h < top:
                self.list_canvas.yview_moveto(max(0.0, (y - 3) / h))
            elif (y + LIST_STEP) / h > bottom:
                self.list_canvas.yview_moveto(max(0.0, (y + LIST_STEP) / h - (bottom - top)))

    def _update_info(self) -> None:
        if self.project is None or not self.project.metatiles:
            self.info_var.set("Метатайлов пока нет — нажмите «＋ Новый…».")
            return
        self.meta_index = max(0, min(self.meta_index, len(self.project.metatiles) - 1))
        mt = self.project.metatiles[self.meta_index]
        self.info_var.set(f"Кисть: метатайл {self.meta_index} из {len(self.project.metatiles)} — "
                          f"тайлы {mt.tiles}, палитра {mt.palette}")

    # ------------------------------------------------------------ события
    def _on_list_click(self, e) -> None:
        if self.project is None or not self.project.metatiles:
            return
        cx = self.list_canvas.canvasx(e.x)
        cy = self.list_canvas.canvasy(e.y)
        col = int((cx - 5) // LIST_STEP)
        row = int((cy - 5) // LIST_STEP)
        if not (0 <= col < LIST_COLS):
            return
        idx = row * LIST_COLS + col
        if 0 <= idx < len(self.project.metatiles):
            self.meta_index = idx
            self._mark_selection()
            self._update_info()

    def _find_empty(self) -> int | None:
        """Индекс пустого метатайла (весь из тайла 0) или None."""
        for i, mt in enumerate(self.project.metatiles):
            if all(t == 0 for t in mt.tiles):
                return i
        return None

    def _press(self, e, erase: bool) -> None:
        if self.project is None:
            return
        self._pressing = True
        self._stroke_pushed = False
        self._paint(e, erase)

    def _drag(self, e, erase: bool) -> None:
        if self.project is None:
            return
        self._paint(e, erase)

    def _release(self) -> None:
        self._pressing = False
        self._stroke_pushed = False

    def _paint(self, e, erase: bool) -> None:
        if self.project is None or not self.project.metatiles:
            return
        mc, mr = int(e.x // CELL), int(e.y // CELL)
        if not (0 <= mc < META_COLS and 0 <= mr < META_ROWS):
            return
        created = False
        if erase:
            idx = self._find_empty()
            if idx is None:
                if len(self.project.metatiles) >= MAX_METATILES:
                    idx = 0
                else:
                    created = True
                    idx = len(self.project.metatiles)
        else:
            idx = self.meta_index
        if not created and self.project.map_meta[mr][mc] == idx:
            return
        if not self._stroke_pushed:
            self._record()
            self._stroke_pushed = True
        if created:
            self.project.metatiles.append(Metatile())
        self.project.map_meta[mr][mc] = idx
        self.project.apply_meta_map()
        self._render_screen()
        if created:
            self._rebuild_list()
            self._update_info()
        self.app.mark_dirty()
        if not self._pressing:
            self._stroke_pushed = False

    def _clear_screen(self) -> None:
        if self.project is None or not self.project.metatiles:
            return
        if not any(v != 0 for row in self.project.map_meta for v in row):
            return
        self._record()
        idx = self._find_empty()
        if idx is None:
            if len(self.project.metatiles) >= MAX_METATILES:
                messagebox.showwarning("Лимит NES", "В карте не больше 256 метатайлов.", parent=self)
                self._undo.pop()
                self._update_history_buttons()
                return
            self.project.metatiles.append(Metatile())
            idx = len(self.project.metatiles) - 1
        self.project.map_meta = [[idx] * META_COLS for _ in range(META_ROWS)]
        self.project.apply_meta_map()
        self._render_all()
        self.app.mark_dirty()

    def _new_metatile(self) -> None:
        if self.project is None:
            return
        if len(self.project.metatiles) >= MAX_METATILES:
            messagebox.showwarning("Лимит NES", "В карте не больше 256 метатайлов.", parent=self)
            return
        dlg = MetatileDialog(self, self.project, None)
        self.wait_window(dlg)
        if dlg.result is not None:
            self._record()
            self.project.metatiles.append(dlg.result)
            self.meta_index = len(self.project.metatiles) - 1
            self._rebuild_list()
            self._update_info()
            self.app.mark_dirty()

    def _edit_metatile(self) -> None:
        if self.project is None or not self.project.metatiles:
            return
        self.meta_index = max(0, min(self.meta_index, len(self.project.metatiles) - 1))
        dlg = MetatileDialog(self, self.project, self.project.metatiles[self.meta_index])
        self.wait_window(dlg)
        if dlg.result is not None:
            self._record()
            self.project.metatiles[self.meta_index] = dlg.result
            self.project.apply_meta_map()
            self._rebuild_list()
            self._render_screen()
            self._update_info()
            self.app.mark_dirty()


class MetatileDialog(tk.Toplevel):
    """Диалог метатайла: 4 клетки 2×2 (клик по клетке, затем тайл из списка) + палитра."""

    SLOT_NAMES = ("левый верхний", "правый верхний", "левый нижний", "правый нижний")

    def __init__(self, parent, project, meta: Metatile | None):
        super().__init__(parent)
        self.title("Изменить метатайл" if meta is not None else "Новый метатайл")
        self.resizable(False, False)
        self.transient(parent)
        self.configure(bg=theme.current["bg"])
        self.project = project
        self.tiles = list(meta.tiles) if meta is not None else [0, 0, 0, 0]
        self.palette = int(meta.palette) if meta is not None else 0
        self.slot = 0
        self.result: Metatile | None = None
        self._preview_photo = None
        self._tile_photos: list[tk.PhotoImage] = []
        self._tile_items: list[int] = []
        self._build_ui()
        self._rebuild_tiles()
        self._update_preview()
        self.grab_set()

    def _build_ui(self) -> None:
        body = ttk.Frame(self, padding=10)
        body.pack(fill="both", expand=True)

        left = ttk.Frame(body)
        left.pack(side="left", anchor="n")
        ttk.Label(left, text="Метатайл 16×16").pack(anchor="w")
        self.preview = tk.Canvas(left, width=DIALOG_CELL, height=DIALOG_CELL,
                                 bg=theme.current["preview_bg"], highlightthickness=1,
                                 highlightbackground=theme.current["canvas_border"], cursor="hand2")
        self.preview.pack(pady=(4, 6))
        self.preview.bind("<Button-1>", self._on_preview_click)
        self.slot_var = tk.StringVar(value="")
        ttk.Label(left, textvariable=self.slot_var, wraplength=DIALOG_CELL).pack(anchor="w")

        pal_row = ttk.Frame(left)
        pal_row.pack(anchor="w", pady=(10, 0))
        ttk.Label(pal_row, text="Палитра:").pack(side="left")
        self.pal_var = tk.IntVar(value=self.palette)
        for p in range(4):
            ttk.Radiobutton(pal_row, text=str(p), value=p, variable=self.pal_var,
                            command=self._on_palette).pack(side="left", padx=(6, 0))

        right = ttk.Frame(body)
        right.pack(side="left", anchor="n", padx=(16, 0))
        ttk.Label(right, text="Фоновые тайлы (клик — в выбранную клетку)").pack(anchor="w")
        lf = ttk.Frame(right)
        lf.pack(anchor="w", pady=(4, 0))
        cols, step = TILE_COLS, TILE_STEP
        self.tiles_canvas = tk.Canvas(lf, width=cols * step + 8, height=380,
                                      bg=theme.current["list_bg"], highlightthickness=1,
                                      highlightbackground=theme.current["canvas_border"])
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.tiles_canvas.yview)
        self.tiles_canvas.configure(yscrollcommand=sb.set)
        self.tiles_canvas.pack(side="left")
        sb.pack(side="left", fill="y")
        self.tiles_canvas.bind("<Button-1>", self._on_tile_click)
        self.tiles_canvas.bind("<MouseWheel>",
                               lambda e: self.tiles_canvas.yview_scroll(int(-e.delta / 120) * 2, "units"))

        bottom = ttk.Frame(self, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="Отмена", command=self.destroy).pack(side="right")
        ttk.Button(bottom, text="Готово", command=self._ok).pack(side="right", padx=(0, 6))

    # ---------------------------------------------------------- отрисовка
    def _colors(self) -> list[tuple[int, int, int]]:
        return _palette_colors(self.project, self.palette)

    def _update_preview(self) -> None:
        self.preview.delete("all")
        meta = Metatile(tiles=list(self.tiles), palette=self.palette)
        self._preview_photo = _pixels_to_photo(render_metatile(self.project, meta), 16, 16, DIALOG_ZOOM)
        self.preview.create_image(0, 0, anchor="nw", image=self._preview_photo)
        x = (self.slot % 2) * (DIALOG_CELL // 2)
        y = (self.slot // 2) * (DIALOG_CELL // 2)
        self.preview.create_rectangle(x + 2, y + 2, x + DIALOG_CELL // 2 - 2, y + DIALOG_CELL // 2 - 2,
                                      outline=theme.SELECTED_OUTLINE, width=3)
        self.slot_var.set(f"Клетка: {self.SLOT_NAMES[self.slot]} (тайл {self.tiles[self.slot]})")

    def _rebuild_tiles(self) -> None:
        self.tiles_canvas.delete("all")
        self._tile_photos = []
        self._tile_items = []
        colors = self._colors()
        cols, step = TILE_COLS, TILE_STEP
        for i, data in enumerate(self.project.tiles):
            grid = tile_pixels(data)
            px = [colors[grid[y][x]] for y in range(8) for x in range(8)]
            photo = _pixels_to_photo(px, 8, 8, 4)
            x = 5 + (i % cols) * step
            y = 5 + (i // cols) * step
            item = self.tiles_canvas.create_image(x, y, anchor="nw", image=photo)
            self._tile_photos.append(photo)
            self._tile_items.append(item)
            self.tiles_canvas.create_text(x, y + 32, anchor="nw", text=str(i),
                                          fill=theme.current["list_fg"], font=("Segoe UI", 7))
        rows = max(1, (len(self.project.tiles) + cols - 1) // cols)
        self.tiles_canvas.configure(scrollregion=(0, 0, cols * step + 8, rows * step + 8))

    # ------------------------------------------------------------ события
    def _on_preview_click(self, e) -> None:
        col = 0 if e.x < DIALOG_CELL // 2 else 1
        row = 0 if e.y < DIALOG_CELL // 2 else 1
        self.slot = row * 2 + col
        self._update_preview()

    def _on_palette(self) -> None:
        self.palette = int(self.pal_var.get()) & 3
        self._rebuild_tiles()
        self._update_preview()

    def _on_tile_click(self, e) -> None:
        cx = self.tiles_canvas.canvasx(e.x)
        cy = self.tiles_canvas.canvasy(e.y)
        col = int((cx - 5) // TILE_STEP)
        row = int((cy - 5) // TILE_STEP)
        if not (0 <= col < TILE_COLS):
            return
        idx = row * TILE_COLS + col
        if 0 <= idx < len(self.project.tiles):
            self.tiles[self.slot] = idx
            self.slot = (self.slot + 1) % 4        # после выбора клетки переходим к следующей
            self._update_preview()

    def _ok(self) -> None:
        self.result = Metatile(tiles=list(self.tiles), palette=int(self.pal_var.get()) & 3)
        self.destroy()
