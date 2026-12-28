"""Редактор персонажей: холст 16×16 / 16×24 / 32×32, кадры и автонарезка на тайлы."""

from __future__ import annotations

import base64
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from ..characters import (
    CHAR_SIZES,
    MAX_CHARACTERS,
    MAX_FRAMES,
    Character,
    blank_frame,
    copy_character,
    copy_frame,
    resize_frame,
)
from ..palette import rgb
from ..png import encode_png
from ..project import MAX_TILES, ProjectError
from . import theme

CANVAS_MAX = 384                 # сторона холста редактирования, px
THUMB_ZOOM = 2                   # увеличение миниатюр кадров
FRAME_COLS = 4
FRAME_CELL = 78                  # шаг ячейки списка кадров
CHAR_CELL = 46                   # высота строки списка персонажей
CHAR_LIST_W = 166


def _pixels_to_photo(pixels, width: int, height: int, zoom: int = 1) -> tk.PhotoImage:
    data = base64.b64encode(encode_png(width, height, pixels))
    img = tk.PhotoImage(data=data)
    return img.zoom(zoom, zoom) if zoom != 1 else img


def frame_colors(project, palette: int) -> list[tuple[int, int, int]]:
    """4 RGB-цвета для рисования кадра: 0 — прозрачный (цвет фона NES), 1..3 — палитра."""
    pal = project.palette_spr[palette & 3]
    return [rgb(project.palette_bg[0][0]), rgb(pal[1]), rgb(pal[2]), rgb(pal[3])]


def frame_rgb(project, ch, frame) -> list[tuple[int, int, int]]:
    """Кадр -> плоский список RGB-пикселей."""
    colors = frame_colors(project, ch.palette)
    return [colors[int(v) & 3] for row in frame for v in row]


def frame_hex_colors(project, palette: int) -> list[str]:
    """4 цвета кадра в виде '#rrggbb' для tk-холста."""
    return ["#%02x%02x%02x" % c for c in frame_colors(project, palette)]


def _zoom_for(width: int, height: int) -> int:
    return max(1, CANVAS_MAX // max(width, height))


class CharacterEditor(ttk.Frame):
    """Вкладка «Персонажи»."""

    def __init__(self, master, app):
        super().__init__(master, padding=10)
        self.app = app
        self.project = None
        self.char_index = 0
        self.frame_index = 0
        self.color = 1
        self.tool = "pencil"
        self._undo: list[tuple] = []
        self._redo: list[tuple] = []
        self._pressing = False
        self._stroke_pushed = False
        self._zoom = 1
        self._cells: list[list[int]] = []
        self._char_thumbs: list[tk.PhotoImage] = []
        self._char_items: list[int] = []
        self._frame_thumbs: list[tk.PhotoImage] = []
        self._frame_items: list[int] = []
        self._char_height = 1
        self._frame_height = 1
        self._edit_widgets: list[tk.Widget] = []
        self._sel_widgets: list[tk.Widget] = []
        self._build_ui()
        self._set_tools_enabled(False)
        self._update_tool_hint()
        self._update_history_buttons()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Редактор персонажей", font=("Segoe UI", 13, "bold")).pack(side="left")
        ttk.Label(top, text="    Рисуешь героя целиком — программа сама режет кадр на тайлы 8×8 "
                            "и собирает метаспрайты.").pack(side="left")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, pady=(8, 0))

        # ---- колонка 1: список персонажей ----
        left = ttk.Frame(body)
        left.pack(side="left", anchor="n")
        ttk.Label(left, text="Персонажи", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        lf = ttk.Frame(left)
        lf.pack(anchor="w", pady=(4, 6))
        self.char_canvas = tk.Canvas(lf, width=CHAR_LIST_W, height=CANVAS_MAX,
                                     bg=theme.current["list_bg"], highlightthickness=1,
                                     highlightbackground=theme.current["canvas_border"])
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.char_canvas.yview)
        self.char_canvas.configure(yscrollcommand=sb.set)
        self.char_canvas.pack(side="left")
        sb.pack(side="left", fill="y")
        self.char_canvas.bind("<Button-1>", self._on_char_list_click)
        self.char_canvas.bind("<MouseWheel>",
                              lambda e: self.char_canvas.yview_scroll(int(-e.delta / 120) * 2, "units"))

        btns = ttk.Frame(left)
        btns.pack(anchor="w")
        self._new_btn = ttk.Button(btns, text="＋ Новый", command=self._new_character)
        self._new_btn.pack(side="left", padx=(0, 4))
        self._copy_char_btn = ttk.Button(btns, text="Копия", command=self._copy_character)
        self._copy_char_btn.pack(side="left")
        btns2 = ttk.Frame(left)
        btns2.pack(anchor="w", pady=(4, 0))
        self._del_char_btn = ttk.Button(btns2, text="Удалить", command=self._delete_character)
        self._del_char_btn.pack(side="left", padx=(0, 4))
        self._rename_btn = ttk.Button(btns2, text="Имя…", command=self._rename_character)
        self._rename_btn.pack(side="left")
        self._sel_widgets += [self._copy_char_btn, self._del_char_btn, self._rename_btn]

        # ---- колонка 2: холст ----
        center = ttk.Frame(body)
        center.pack(side="left", anchor="n", padx=(14, 0))
        tools = ttk.Frame(center)
        tools.pack(fill="x", pady=(0, 4))
        ttk.Label(tools, text="Инструмент:").pack(side="left")
        self.tool_var = tk.StringVar(value="pencil")
        for value, text in (("pencil", "Карандаш"), ("fill", "Заливка"), ("pipette", "Пипетка")):
            rb = ttk.Radiobutton(tools, text=text, value=value, variable=self.tool_var,
                                 style="Toolbutton", command=self._on_tool)
            rb.pack(side="left", padx=(5, 0))
            self._edit_widgets.append(rb)
        tools2 = ttk.Frame(center)
        tools2.pack(fill="x", pady=(0, 6))
        self._undo_btn = ttk.Button(tools2, text="↶ Отменить", command=self.undo)
        self._undo_btn.pack(side="left")
        self._redo_btn = ttk.Button(tools2, text="↷ Повторить", command=self.redo)
        self._redo_btn.pack(side="left", padx=(4, 0))

        self.canvas = tk.Canvas(center, width=CANVAS_MAX, height=CANVAS_MAX,
                                bg=theme.current["tile_canvas_bg"], highlightthickness=2,
                                highlightbackground=theme.current["tile_grid"], cursor="pencil")
        self.canvas.pack(anchor="w")
        self.canvas.bind("<Button-1>", lambda e: self._press(e, False))
        self.canvas.bind("<B1-Motion>", lambda e: self._drag(e, False))
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._release())
        self.canvas.bind("<Button-3>", lambda e: self._press(e, True))
        self.canvas.bind("<B3-Motion>", lambda e: self._drag(e, True))
        self.canvas.bind("<ButtonRelease-3>", lambda e: self._release())

        self.tool_hint_var = tk.StringVar(value="")
        ttk.Label(center, textvariable=self.tool_hint_var, style="Muted.TLabel",
                  wraplength=CANVAS_MAX + 8, justify="left").pack(anchor="w", pady=(6, 0))
        self.hint_var = tk.StringVar(value="")
        ttk.Label(center, textvariable=self.hint_var, style="Link.TLabel",
                  wraplength=CANVAS_MAX + 8, justify="left").pack(anchor="w")

        # ---- колонка 3: свойства и кадры ----
        right = ttk.Frame(body)
        right.pack(side="left", anchor="n", padx=(16, 0))
        self.info_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.info_var, style="Link.TLabel", wraplength=330,
                  justify="left").pack(anchor="w")
        self.budget_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.budget_var, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(2, 8))

        ttk.Label(right, text="Палитра персонажа (цвет 0 — прозрачный):").pack(anchor="w")
        pal_row = ttk.Frame(right)
        pal_row.pack(anchor="w", pady=(2, 4))
        self.pal_var = tk.IntVar(value=0)
        for p in range(4):
            rb = ttk.Radiobutton(pal_row, text=str(p), value=p, variable=self.pal_var,
                                 command=self._on_palette)
            rb.pack(side="left", padx=(0, 8))
            self._edit_widgets.append(rb)

        sw_row = ttk.Frame(right)
        sw_row.pack(anchor="w", pady=(2, 2))
        self.swatches: list[tk.Canvas] = []
        for c in range(4):
            sw = tk.Canvas(sw_row, width=40, height=30, highlightthickness=3,
                           highlightbackground=theme.current["canvas_border"], cursor="hand2")
            sw.pack(side="left", padx=(0, 5))
            sw.bind("<Button-1>", lambda e, col=c: self._pick_color(col))
            self.swatches.append(sw)
        self.color_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.color_var, style="Muted.TLabel").pack(anchor="w", pady=(0, 8))

        ttk.Label(right, text="Размер холста:").pack(anchor="w")
        size_row = ttk.Frame(right)
        size_row.pack(anchor="w", pady=(2, 8))
        self.size_var = tk.StringVar(value="16x16")
        for w, h in CHAR_SIZES:
            rb = ttk.Radiobutton(size_row, text=f"{w}×{h}", value=f"{w}x{h}",
                                 variable=self.size_var, command=self._on_size)
            rb.pack(side="left", padx=(0, 8))
            self._edit_widgets.append(rb)

        ttk.Label(right, text="Кадры (клик — выбрать):", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ff = ttk.Frame(right)
        ff.pack(anchor="w", pady=(4, 4))
        fw, fh = FRAME_COLS * FRAME_CELL + 6, 2 * FRAME_CELL + 12
        self.frame_canvas = tk.Canvas(ff, width=fw, height=fh, bg=theme.current["list_bg"],
                                      highlightthickness=1, highlightbackground=theme.current["canvas_border"])
        fsb = ttk.Scrollbar(ff, orient="vertical", command=self.frame_canvas.yview)
        self.frame_canvas.configure(yscrollcommand=fsb.set)
        self.frame_canvas.pack(side="left")
        fsb.pack(side="left", fill="y")
        self.frame_canvas.bind("<Button-1>", self._on_frame_list_click)
        self.frame_canvas.bind("<MouseWheel>",
                               lambda e: self.frame_canvas.yview_scroll(int(-e.delta / 120) * 2, "units"))

        fbtns = ttk.Frame(right)
        fbtns.pack(anchor="w")
        for text, cmd in (("＋ Кадр", self._add_frame), ("Копия", self._copy_frame),
                          ("Очистить", self._clear_frame), ("Удалить", self._delete_frame)):
            b = ttk.Button(fbtns, text=text, command=cmd)
            b.pack(side="left", padx=(0, 4))
            self._edit_widgets.append(b)
            if cmd == self._delete_frame:
                self._del_frame_btn = b

        ttk.Label(right, text="Кадр режется на тайлы 8×8 автоматически: одинаковые\n"
                              "клетки хранятся один раз, пустые — прозрачные.\n"
                              "Тайлы персонажа обновляются отсюда и не правятся\n"
                              "во вкладке «Спрайты» (там они только для просмотра).\n"
                              "Отмена и повтор — Ctrl+Z / Ctrl+Y.",
                  style="Muted.TLabel", justify="left").pack(anchor="w", pady=(8, 0))

    def _set_tools_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for w in self._edit_widgets + self._sel_widgets:
            w.configure(state=state)
        self._new_btn.configure(state="normal" if self.project is not None else "disabled")
        ch = self._char()
        if ch is not None and len(ch.frames) <= 1:
            self._del_frame_btn.configure(state="disabled")     # последний кадр удалять нельзя
        self._update_history_buttons()

    def _update_history_buttons(self) -> None:
        if not hasattr(self, "_undo_btn"):
            return
        self._undo_btn.configure(state="normal" if self.project is not None and self._undo else "disabled")
        self._redo_btn.configure(state="normal" if self.project is not None and self._redo else "disabled")

    def _update_tool_hint(self) -> None:
        if self.tool == "fill":
            text = ("Заливка: ЛКМ — залить связную область одинаковых пикселей выбранным цветом, "
                    "ПКМ — прозрачным (цвет 0).")
        elif self.tool == "pipette":
            text = "Пипетка: клик по пикселю — взять его цвет (он станет выбранным)."
        else:
            text = ("Карандаш: ЛКМ — рисовать выбранным цветом, ПКМ — стереть (цвет 0). "
                    "Сетка 8×8 показывает, как кадр режется на спрайтовые тайлы.")
        self.tool_hint_var.set(text)

    def _on_tool(self) -> None:
        self.tool = self.tool_var.get()
        self.canvas.configure(cursor={"fill": "spraycan", "pipette": "tcross"}.get(self.tool, "pencil"))
        self._update_tool_hint()

    # ------------------------------------------------------------- данные
    def _char(self) -> Character | None:
        if self.project is None or not self.project.characters:
            return None
        self.char_index = max(0, min(self.char_index, len(self.project.characters) - 1))
        return self.project.characters[self.char_index]

    def _snapshot(self) -> tuple:
        chars = [copy_character(c) for c in self.project.characters]
        return (self.char_index, self.frame_index, chars,
                list(self.project.character_tiles), list(self.project.sprites))

    def _record(self) -> None:
        self._undo.append(self._snapshot())
        if len(self._undo) > 80:
            self._undo.pop(0)
        self._redo.clear()
        self._update_history_buttons()

    def _apply_snapshot(self, snap: tuple) -> None:
        ci, fi, chars, owned, sprites = snap
        self.project.characters = chars
        self.project.character_tiles = list(owned)
        self.project.sprites = list(sprites)
        self.char_index, self.frame_index = ci, fi
        try:
            self.project.sync_character_tiles()
        except ProjectError as e:
            messagebox.showwarning("Персонажи", str(e), parent=self)
        self._refresh_ui()
        self.app.tab_sprite.reload_after_characters()

    def undo(self) -> bool:
        if self.project is None or not self._undo:
            return False
        self._redo.append(self._snapshot())
        self._apply_snapshot(self._undo.pop())
        self.app.mark_dirty()
        self.hint_var.set("Отменено")
        return True

    def redo(self) -> bool:
        if self.project is None or not self._redo:
            return False
        self._undo.append(self._snapshot())
        self._apply_snapshot(self._redo.pop())
        self.app.mark_dirty()
        self.hint_var.set("Повторено")
        return True

    def _revert_last(self) -> None:
        if not self._undo:
            return
        self._apply_snapshot(self._undo.pop())

    def invalidate_undo(self) -> None:
        """Спрайты изменились в другой вкладке — снимки отмены персонажей устарели."""
        self._undo.clear()
        self._redo.clear()
        self._update_history_buttons()

    def set_project(self, project) -> None:
        self.project = project
        self.char_index = 0
        self.frame_index = 0
        self.color = 1
        self.tool = "pencil"
        self.tool_var.set("pencil")
        self._undo.clear()
        self._redo.clear()
        self._pressing = False
        self._stroke_pushed = False
        self.hint_var.set("")
        self._on_tool()
        if project is not None:
            try:
                project.sync_character_tiles()
            except ProjectError as e:
                messagebox.showwarning("Персонажи", str(e), parent=self)
        self._refresh_ui()

    def on_show(self) -> None:
        """Вкладка стала активной — освежить бюджет тайлов (мог измениться в «Спрайтах»)."""
        if self.project is not None:
            self._update_info()

    def refresh_palette(self) -> None:
        """Палитра изменилась — перекрасить холст и миниатюры."""
        if self.project is not None:
            self._refresh_ui()

    def apply_theme(self) -> None:
        """Перекрасить tk-холсты под текущую тему (ttk-стили обновляет App)."""
        t = theme.current
        self.canvas.configure(bg=t["tile_canvas_bg"], highlightbackground=t["tile_grid"])
        self.char_canvas.configure(bg=t["list_bg"], highlightbackground=t["canvas_border"])
        self.frame_canvas.configure(bg=t["list_bg"], highlightbackground=t["canvas_border"])
        if self.project is not None:
            self._refresh_ui()

    # ---------------------------------------------------------- синхронизация
    def _commit_edit(self) -> bool:
        """Синхронизировать тайлы/метаспрайты после правки; при ошибке откатить."""
        if self.project is None:
            return False
        try:
            self.project.sync_character_tiles()
        except ProjectError as e:
            self._revert_last()
            messagebox.showwarning("Лимит NES", str(e), parent=self)
            return False
        self.app.tab_sprite.reload_after_characters()
        self._refresh_ui()
        self.app.mark_dirty()
        return True

    # ---------------------------------------------------------- отрисовка
    def _refresh_ui(self) -> None:
        if self.project is None:
            return
        has_chars = bool(self.project.characters)
        if has_chars:
            self.char_index = max(0, min(self.char_index, len(self.project.characters) - 1))
            ch = self.project.characters[self.char_index]
            self.frame_index = max(0, min(self.frame_index, len(ch.frames) - 1))
            self.size_var.set(f"{ch.width}x{ch.height}")
            self.pal_var.set(ch.palette)
        else:
            self.char_index = 0
            self.frame_index = 0
        self._set_tools_enabled(has_chars)
        self._rebuild_chars()
        self._rebuild_frames()
        self._render_canvas()
        self._update_swatches()
        self._update_info()
        self._update_history_buttons()

    def _render_canvas(self) -> None:
        self.canvas.delete("all")
        self._cells = []
        self._zoom = 1
        ch = self._char()
        if ch is None:
            return
        zoom = _zoom_for(ch.width, ch.height)
        self._zoom = zoom
        colors = frame_hex_colors(self.project, ch.palette)
        grid = theme.current["tile_grid"]
        frame = ch.frames[self.frame_index]
        cells: list[list[int]] = []
        for y, row in enumerate(frame):
            line = []
            for x, v in enumerate(row):
                line.append(self.canvas.create_rectangle(
                    x * zoom, y * zoom, (x + 1) * zoom, (y + 1) * zoom,
                    fill=colors[int(v) & 3], outline=grid))
            cells.append(line)
        self._cells = cells
        for tx in range(8, ch.width, 8):
            self.canvas.create_line(tx * zoom, 0, tx * zoom, ch.height * zoom,
                                    fill="#000000", dash=(3, 3))
        for ty in range(8, ch.height, 8):
            self.canvas.create_line(0, ty * zoom, ch.width * zoom, ty * zoom,
                                    fill="#000000", dash=(3, 3))

    def _char_photo(self, ch: Character) -> tk.PhotoImage:
        zoom = max(1, 32 // max(ch.width, ch.height))
        return _pixels_to_photo(frame_rgb(self.project, ch, ch.frames[0]), ch.width, ch.height, zoom)

    def _frame_photo(self, ch: Character, frame) -> tk.PhotoImage:
        return _pixels_to_photo(frame_rgb(self.project, ch, frame), ch.width, ch.height, THUMB_ZOOM)

    def _rebuild_chars(self) -> None:
        self.char_canvas.delete("all")
        self._char_thumbs = []
        self._char_items = []
        if self.project is None:
            return
        for i, ch in enumerate(self.project.characters):
            y = 5 + i * CHAR_CELL
            img = self._char_photo(ch)
            item = self.char_canvas.create_image(6, y + 3, anchor="nw", image=img)
            self._char_thumbs.append(img)
            self._char_items.append(item)
            name = ch.name if len(ch.name) <= 17 else ch.name[:16] + "…"
            self.char_canvas.create_text(46, y + 2, anchor="nw", text=name,
                                         fill=theme.current["list_fg"], font=("Segoe UI", 9, "bold"))
            self.char_canvas.create_text(46, y + 19, anchor="nw",
                                         text=f"{ch.width}×{ch.height} · кадров: {len(ch.frames)}",
                                         fill=theme.current["muted"], font=("Segoe UI", 8))
        self._char_height = max(1, len(self.project.characters)) * CHAR_CELL + 10
        self.char_canvas.configure(scrollregion=(0, 0, CHAR_LIST_W + 4, self._char_height))
        self._mark_char_selection()

    def _update_char_thumb(self, i: int) -> None:
        if self.project is None or not (0 <= i < len(self._char_items)):
            return
        img = self._char_photo(self.project.characters[i])
        self._char_thumbs[i] = img
        self.char_canvas.itemconfigure(self._char_items[i], image=img)

    def _mark_char_selection(self) -> None:
        self.char_canvas.delete("sel")
        if self.project is None or not self.project.characters:
            return
        y = 5 + self.char_index * CHAR_CELL
        self.char_canvas.create_rectangle(2, y - 2, CHAR_LIST_W - 1, y + CHAR_CELL - 5,
                                          outline=theme.SELECTED_OUTLINE, width=3, tags="sel")
        h = max(1, self._char_height)
        top, bottom = self.char_canvas.yview()
        if bottom - top < 0.999:
            if (y - 3) / h < top:
                self.char_canvas.yview_moveto(max(0.0, (y - 3) / h))
            elif (y + CHAR_CELL) / h > bottom:
                self.char_canvas.yview_moveto(max(0.0, (y + CHAR_CELL) / h - (bottom - top)))

    def _rebuild_frames(self) -> None:
        self.frame_canvas.delete("all")
        self._frame_thumbs = []
        self._frame_items = []
        ch = self._char()
        if ch is None:
            self._frame_height = 1
            self.frame_canvas.configure(scrollregion=(0, 0, FRAME_COLS * FRAME_CELL + 6, 4))
            return
        for i, frame in enumerate(ch.frames):
            x = 5 + (i % FRAME_COLS) * FRAME_CELL
            y = 5 + (i // FRAME_COLS) * FRAME_CELL
            img = self._frame_photo(ch, frame)
            item = self.frame_canvas.create_image(x, y, anchor="nw", image=img)
            self._frame_thumbs.append(img)
            self._frame_items.append(item)
            self.frame_canvas.create_text(x + 1, y + ch.height * THUMB_ZOOM + 2, anchor="nw", text=str(i),
                                          fill=theme.current["list_fg"], font=("Segoe UI", 8))
        rows = max(1, (len(ch.frames) + FRAME_COLS - 1) // FRAME_COLS)
        self._frame_height = rows * FRAME_CELL + 10
        self.frame_canvas.configure(scrollregion=(0, 0, FRAME_COLS * FRAME_CELL + 6, self._frame_height))
        self._mark_frame_selection()

    def _update_frame_thumb(self, i: int) -> None:
        ch = self._char()
        if ch is None or not (0 <= i < len(ch.frames)) or i >= len(self._frame_items):
            return
        img = self._frame_photo(ch, ch.frames[i])
        self._frame_thumbs[i] = img
        self.frame_canvas.itemconfigure(self._frame_items[i], image=img)

    def _mark_frame_selection(self) -> None:
        self.frame_canvas.delete("sel")
        ch = self._char()
        if ch is None:
            return
        x = 5 + (self.frame_index % FRAME_COLS) * FRAME_CELL
        y = 5 + (self.frame_index // FRAME_COLS) * FRAME_CELL
        self.frame_canvas.create_rectangle(x - 2, y - 2, x + ch.width * THUMB_ZOOM + 1,
                                           y + ch.height * THUMB_ZOOM + 1,
                                           outline=theme.SELECTED_OUTLINE, width=3, tags="sel")
        h = max(1, self._frame_height)
        top, bottom = self.frame_canvas.yview()
        if bottom - top < 0.999:
            if (y - 3) / h < top:
                self.frame_canvas.yview_moveto(max(0.0, (y - 3) / h))
            elif (y + FRAME_CELL) / h > bottom:
                self.frame_canvas.yview_moveto(max(0.0, (y + FRAME_CELL) / h - (bottom - top)))

    def _update_swatches(self) -> None:
        ch = self._char()
        if ch is None:
            return
        colors = frame_hex_colors(self.project, ch.palette)
        pal = self.project.palette_spr[ch.palette & 3]
        for c, sw in enumerate(self.swatches):
            sw.configure(bg=colors[c],
                         highlightbackground=theme.SELECTED_OUTLINE if c == self.color
                         else theme.current["canvas_border"])
        if self.color == 0:
            self.color_var.set("Выбран цвет 0 — прозрачный")
        else:
            self.color_var.set(f"Выбран цвет {self.color} — индекс ${pal[self.color]:02X} палитры {ch.palette}")

    def _update_info(self) -> None:
        if self.project is None:
            self.info_var.set("")
            self.budget_var.set("")
            return
        used = len(self.project.sprites)
        self.budget_var.set(f"Спрайтовые тайлы: занято {used} из {MAX_TILES} "
                            f"(персонажи: {len(self.project.character_tiles)}, свободно {MAX_TILES - used})")
        ch = self._char()
        if ch is None:
            self.info_var.set("Персонажей пока нет — нажмите «＋ Новый» и нарисуйте героя.")
            return
        cells = (ch.width // 8) * (ch.height // 8)
        self.info_var.set(f"«{ch.name}»: кадр {self.frame_index + 1} из {len(ch.frames)} · "
                          f"{ch.width}×{ch.height} ({cells} спрайтов) · палитра {ch.palette}")

    # ------------------------------------------------------------ события
    def _on_char_list_click(self, e) -> None:
        if self.project is None or not self.project.characters:
            return
        row = int((self.char_canvas.canvasy(e.y) - 5) // CHAR_CELL)
        if 0 <= row < len(self.project.characters):
            self._select_character(row)

    def _select_character(self, row: int) -> None:
        if self.project is None or not (0 <= row < len(self.project.characters)):
            return
        if row != self.char_index:
            self.char_index = row
            self.frame_index = 0
            self._refresh_ui()

    def _on_frame_list_click(self, e) -> None:
        col = int((self.frame_canvas.canvasx(e.x) - 5) // FRAME_CELL)
        row = int((self.frame_canvas.canvasy(e.y) - 5) // FRAME_CELL)
        if 0 <= col < FRAME_COLS:
            self._select_frame(row * FRAME_COLS + col)

    def _select_frame(self, idx: int) -> None:
        ch = self._char()
        if ch is None or not (0 <= idx < len(ch.frames)) or idx == self.frame_index:
            return
        self.frame_index = idx
        self._render_canvas()
        self._mark_frame_selection()
        self._update_info()

    def _pick_color(self, c: int) -> None:
        self.color = c
        if self._char() is not None:
            self._update_swatches()

    def _cell_at(self, e) -> tuple[int, int] | None:
        ch = self._char()
        if ch is None or self._zoom <= 0:
            return None
        col = int(e.x // self._zoom)
        row = int(e.y // self._zoom)
        if 0 <= col < ch.width and 0 <= row < ch.height:
            return row, col
        return None

    def _press(self, e, erase: bool) -> None:
        if self._char() is None:
            return
        self._pressing = True
        self._stroke_pushed = False
        self._apply_tool(e, erase)

    def _drag(self, e, erase: bool) -> None:
        if self._char() is None:
            return
        if self.tool == "pencil" and self._pressing:
            self._paint(e, erase)

    def _release(self) -> None:
        self._pressing = False
        if self._stroke_pushed:
            self._stroke_pushed = False
            self._commit_edit()

    def _apply_tool(self, e, erase: bool) -> None:
        if self.tool == "pipette":
            self._pick_pixel(e)
        elif self.tool == "fill":
            self._fill(e, 0 if erase else self.color)
        else:
            self._paint(e, erase)

    def _paint(self, e, erase: bool) -> None:
        ch = self._char()
        pos = self._cell_at(e)
        if ch is None or pos is None:
            return
        row, col = pos
        pixels = ch.frames[self.frame_index]
        c = 0 if erase else self.color
        if int(pixels[row][col]) == c:
            return
        if not self._stroke_pushed:
            self._record()
            self._stroke_pushed = True
        pixels[row][col] = c
        self.canvas.itemconfigure(self._cells[row][col], fill=frame_hex_colors(self.project, ch.palette)[c])
        self._update_frame_thumb(self.frame_index)
        self._update_char_thumb(self.char_index)
        if not self._pressing:
            self._stroke_pushed = False
            self._commit_edit()

    def _fill(self, e, c: int) -> None:
        ch = self._char()
        pos = self._cell_at(e)
        if ch is None or pos is None:
            return
        row, col = pos
        pixels = ch.frames[self.frame_index]
        target = int(pixels[row][col])
        if target == c:
            return
        self._record()
        stack = [(row, col)]
        while stack:
            r, k = stack.pop()
            if int(pixels[r][k]) != target:
                continue
            pixels[r][k] = c
            for nr, nk in ((r - 1, k), (r + 1, k), (r, k - 1), (r, k + 1)):
                if 0 <= nr < ch.height and 0 <= nk < ch.width and int(pixels[nr][nk]) == target:
                    stack.append((nr, nk))
        if not self._pressing:
            self._stroke_pushed = False
        self.hint_var.set(f"Заливка: цвет {c}")
        self._commit_edit()

    def _pick_pixel(self, e) -> None:
        ch = self._char()
        pos = self._cell_at(e)
        if ch is None or pos is None:
            return
        row, col = pos
        self.color = int(ch.frames[self.frame_index][row][col]) & 3
        self._update_swatches()
        self.hint_var.set(f"Взят цвет {self.color} (пиксель {row + 1}, {col + 1})")

    # ------------------------------------------------------------- кнопки
    def _on_palette(self) -> None:
        ch = self._char()
        if ch is None:
            return
        p = int(self.pal_var.get()) & 3
        if p == ch.palette:
            return
        self._record()
        ch.palette = p
        self._commit_edit()

    def _on_size(self) -> None:
        ch = self._char()
        if ch is None:
            return
        try:
            w, h = (int(v) for v in self.size_var.get().split("x"))
        except ValueError:
            return
        if (w, h) == (ch.width, ch.height):
            return
        self._record()
        ch.width, ch.height = w, h
        ch.frames = [resize_frame(f, w, h) for f in ch.frames]
        self._commit_edit()

    def _new_character(self) -> None:
        if self.project is None:
            return
        if len(self.project.characters) >= MAX_CHARACTERS:
            messagebox.showwarning("Лимит NES", f"В проекте не больше {MAX_CHARACTERS} персонажей.", parent=self)
            return
        used = {c.name for c in self.project.characters}
        n = 1
        while f"Персонаж {n}" in used:
            n += 1
        name = f"Персонаж {n}"
        self._record()
        self.project.characters.append(
            Character(name=name, width=16, height=16, palette=0, frames=[blank_frame(16, 16)]))
        self.char_index = len(self.project.characters) - 1
        self.frame_index = 0
        self.color = 1
        if self._commit_edit():
            self.hint_var.set(f"Создан «{name}»: рисуйте ЛКМ, ПКМ — стереть. Переименовать — кнопка «Имя…».")

    def _copy_character(self) -> None:
        ch = self._char()
        if ch is None:
            return
        if len(self.project.characters) >= MAX_CHARACTERS:
            messagebox.showwarning("Лимит NES", f"В проекте не больше {MAX_CHARACTERS} персонажей.", parent=self)
            return
        self._record()
        new = copy_character(ch)
        new.name = f"{ch.name} копия"
        self.project.characters.insert(self.char_index + 1, new)
        self.char_index += 1
        self.frame_index = 0
        self._commit_edit()

    def _delete_character(self) -> None:
        ch = self._char()
        if ch is None:
            return
        if not messagebox.askyesno("Удалить персонажа",
                                   f"Удалить персонажа «{ch.name}» вместе со всеми кадрами?", parent=self):
            return
        self._record()
        del self.project.characters[self.char_index]
        self.char_index = max(0, min(self.char_index, len(self.project.characters) - 1))
        self.frame_index = 0
        self._commit_edit()

    def _rename_character(self) -> None:
        ch = self._char()
        if ch is None:
            return
        name = simpledialog.askstring("Имя персонажа", "Как зовут персонажа?",
                                      initialvalue=ch.name, parent=self)
        if name is None:
            return
        name = name.strip()[:60]
        if not name or name == ch.name:
            return
        self._record()
        ch.name = name
        self._commit_edit()

    def _add_frame(self) -> None:
        ch = self._char()
        if ch is None:
            return
        if len(ch.frames) >= MAX_FRAMES:
            messagebox.showwarning("Лимит NES", f"У персонажа не больше {MAX_FRAMES} кадров.", parent=self)
            return
        self._record()
        ch.frames.insert(self.frame_index + 1, blank_frame(ch.width, ch.height))
        self.frame_index += 1
        self._commit_edit()

    def _copy_frame(self) -> None:
        ch = self._char()
        if ch is None:
            return
        if len(ch.frames) >= MAX_FRAMES:
            messagebox.showwarning("Лимит NES", f"У персонажа не больше {MAX_FRAMES} кадров.", parent=self)
            return
        self._record()
        ch.frames.insert(self.frame_index + 1, copy_frame(ch.frames[self.frame_index]))
        self.frame_index += 1
        self._commit_edit()

    def _clear_frame(self) -> None:
        ch = self._char()
        if ch is None:
            return
        frame = ch.frames[self.frame_index]
        if all(int(v) == 0 for row in frame for v in row):
            return
        self._record()
        ch.frames[self.frame_index] = blank_frame(ch.width, ch.height)
        self._commit_edit()

    def _delete_frame(self) -> None:
        ch = self._char()
        if ch is None:
            return
        if len(ch.frames) <= 1:
            self.hint_var.set("У персонажа должен остаться хотя бы один кадр — используйте «Очистить».")
            return
        self._record()
        del ch.frames[self.frame_index]
        self.frame_index = max(0, min(self.frame_index, len(ch.frames) - 1))
        self._commit_edit()
