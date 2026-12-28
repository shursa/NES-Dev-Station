"""Главное окно конструктора NES-Dev-Station (tkinter)."""

from __future__ import annotations

import base64
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from ..asm6502 import AsmError
from ..builder import SCREEN_H, SCREEN_W, frame_to_pixels
from ..emulator.nes import (
    BTN_A, BTN_B, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_SELECT, BTN_START, BTN_UP, NES,
)
from ..png import encode_png
from ..project import Project, ProjectError, build_project, create_starter_project, safe_name
from . import theme
from .character_editor import CharacterEditor
from .palette_editor import PaletteEditor
from .screen_editor import ScreenEditor
from .sprite_editor import SpriteEditor

APP_TITLE = "NES-Dev-Station — конструктор игр для NES"
PREVIEW_FRAMES = 12
ZOOM = 2
VIEW_W, VIEW_H = SCREEN_W * ZOOM, SCREEN_H * ZOOM      # 512 x 480

KEYMAP = {
    "Left": BTN_LEFT, "Right": BTN_RIGHT, "Up": BTN_UP, "Down": BTN_DOWN,
    "z": BTN_A, "Z": BTN_A, "x": BTN_B, "X": BTN_B,
    "Return": BTN_START, "Shift_L": BTN_SELECT, "Shift_R": BTN_SELECT,
}

WELCOME_BG = "#141a3a"


def frame_to_photo(frame, zoom: int = ZOOM) -> tk.PhotoImage:
    """Кадр эмулятора (индексы палитры NES) -> PhotoImage, увеличенный в zoom раз."""
    data = base64.b64encode(encode_png(SCREEN_W, SCREEN_H, frame_to_pixels(frame)))
    img = tk.PhotoImage(data=data)
    return img.zoom(zoom, zoom) if zoom != 1 else img


def png_to_photo(png_bytes: bytes, zoom: int = ZOOM) -> tk.PhotoImage:
    img = tk.PhotoImage(data=base64.b64encode(png_bytes))
    return img.zoom(zoom, zoom) if zoom != 1 else img


class App(tk.Tk):
    def __init__(self, project_dir=None):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1080x800")
        self.minsize(960, 700)
        theme.apply_ttk(self, theme.current)
        self._toolbar_buttons: list[tuple[tk.Button, str | None]] = []
        self._toolbar_frames: list[tk.Frame] = []
        self.theme_btn: tk.Button | None = None

        self.project: Project | None = None
        self.project_dir: Path | None = None
        self.last_result = None
        self.dirty = False

        # состояние встроенного мини-эмулятора
        self.nes: NES | None = None
        self.playing = False
        self.paused = False
        self._keys = 0
        self._play_photo = None
        self._play_item = None
        self._preview_photo = None
        self._fps_t = time.perf_counter()
        self._fps_n = 0

        self.status_var = tk.StringVar(value="Готово")

        self._build_ui()
        self._bind_keys()
        self._apply_theme()
        self._set_project_buttons(False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if project_dir:
            self.after(60, lambda: self.open_project(Path(project_dir)))

    # ==================================================================== UI
    def _tool_btn(self, parent, text: str, command, color: str | None = None) -> tk.Button:
        bg, active, fg = theme.current["toolbar"][color]
        b = tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground=active,
                      activeforeground=fg, relief="flat", bd=0, padx=12, pady=6,
                      cursor="hand2", font=("Segoe UI", 10))
        b.pack(side="left", padx=3)
        self._toolbar_buttons.append((b, color))
        return b

    def toggle_theme(self) -> None:
        """Переключить светлую и тёмную тему."""
        theme.toggle()
        self._apply_theme()

    def _apply_theme(self) -> None:
        t = theme.current
        theme.apply_ttk(self, t)
        for frame in self._toolbar_frames:
            frame.configure(bg=t["bg"])
        for btn, color in self._toolbar_buttons:
            bg, active, fg = t["toolbar"][color]
            btn.configure(bg=bg, fg=fg, activebackground=active, activeforeground=fg)
        if self.theme_btn is not None:
            bg, active, fg = t["toolbar"][None]
            self.theme_btn.configure(text="Светлая тема" if t["name"] == "dark" else "Тёмная тема",
                                     bg=bg, fg=fg, activebackground=active, activeforeground=fg)
        self.preview_label.configure(bg=t["preview_bg"], highlightbackground=t["canvas_border"])
        self.log_text.configure(bg=t["log_bg"], fg=t["fg"], insertbackground=t["fg"])
        self.play_canvas.configure(bg=t["preview_bg"])
        self.tab_sprite.apply_theme()
        self.tab_character.apply_theme()
        self.tab_palette.apply_theme()
        self.tab_screen.apply_theme()

    def _build_ui(self) -> None:
        # ---------- панель инструментов ----------
        bar = tk.Frame(self, bg=theme.current["bg"])
        bar.pack(fill="x")
        inner = tk.Frame(bar, bg=theme.current["bg"])
        inner.pack(fill="x", padx=8, pady=7)
        self._toolbar_frames = [bar, inner]
        self._tool_btn(inner, "＋ Новый проект", self.new_project, "amber")
        self._tool_btn(inner, "Открыть…", self.choose_open)
        b_save = self._tool_btn(inner, "Сохранить", self.do_save)
        ttk.Separator(inner, orient="vertical").pack(side="left", fill="y", padx=8)
        b_build = self._tool_btn(inner, "Собрать ROM", self.do_build, "teal")
        b_play = self._tool_btn(inner, "▶ Играть", self.do_play, "red")
        b_stop = self._tool_btn(inner, "■ Стоп", self.do_stop)
        b_export = self._tool_btn(inner, "Экспорт .nes…", self.export_rom)
        self.project_buttons = [b_save, b_build, b_play, b_stop, b_export]
        self.theme_btn = tk.Button(inner, text="Тёмная тема", command=self.toggle_theme, relief="flat",
                                   bd=0, padx=12, pady=6, cursor="hand2", font=("Segoe UI", 10))
        self.theme_btn.pack(side="right", padx=3)

        # ---------- строка состояния (пакуется до body, иначе body заберёт всё место) ----------
        self.status_label = ttk.Label(self, textvariable=self.status_var, anchor="w", padding=(10, 5),
                                      relief="sunken")
        self.status_label.pack(fill="x", side="bottom")

        # ---------- вкладки ----------
        self.body = ttk.Frame(self)
        self.body.pack(fill="both", expand=True, padx=8, pady=(0, 4))
        self.notebook = ttk.Notebook(self.body)
        self.notebook.pack(fill="both", expand=True)

        self.tab_sprite = SpriteEditor(self.notebook, self)
        self.notebook.add(self.tab_sprite, text="  Спрайты  ")

        self.tab_character = CharacterEditor(self.notebook, self)
        self.notebook.add(self.tab_character, text="  Персонажи  ")

        self.tab_palette = PaletteEditor(self.notebook, self)
        self.notebook.add(self.tab_palette, text="  Палитры  ")

        self.tab_screen = ScreenEditor(self.notebook, self)
        self.notebook.add(self.tab_screen, text="  Экран  ")

        # ---- превью ----
        self.tab_preview = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_preview, text="  Превью  ")
        ttk.Label(self.tab_preview,
                  text="Кадр, который собирает и рисует сам ROM (мини-эмулятор NES, 12-й кадр):"
                  ).pack(anchor="w")
        self.preview_label = tk.Label(self.tab_preview, bg="#101010", width=VIEW_W, height=VIEW_H,
                                      highlightthickness=1, highlightbackground="#888888")
        self.preview_label.pack(pady=8)
        self.log_text = tk.Text(self.tab_preview, height=6, wrap="word", font=("Consolas", 9),
                                bg="#f4f6f9", relief="flat")
        self.log_text.pack(fill="x")
        self.log_text.configure(state="disabled")

        # ---- игра ----
        self.tab_play = ttk.Frame(self.notebook, padding=10)
        self.notebook.add(self.tab_play, text="  Игра  ")
        r1 = ttk.Frame(self.tab_play)
        r1.pack(fill="x")
        ttk.Label(r1, text="Встроенный мини-эмулятор (превью игры):").pack(side="left")
        self.play_info = tk.StringVar(value="")
        ttk.Label(r1, textvariable=self.play_info, style="Link.TLabel").pack(side="right")
        r2 = ttk.Frame(self.tab_play)
        r2.pack(fill="x", pady=(4, 8))
        ttk.Button(r2, text="▶ Играть", command=self.do_play).pack(side="left")
        self.pause_btn = ttk.Button(r2, text="⏸ Пауза", command=self.do_pause)
        self.pause_btn.pack(side="left", padx=4)
        ttk.Button(r2, text="■ Стоп", command=self.do_stop).pack(side="left")
        ttk.Label(r2, text="   Управление: ← → ↑ ↓,  Z = A,  X = B,  Enter = Start,  Shift = Select"
                  ).pack(side="left", padx=(10, 0))
        self.play_canvas = tk.Canvas(self.tab_play, width=VIEW_W, height=VIEW_H, bg="#000000",
                                     highlightthickness=0, takefocus=1)
        self.play_canvas.pack()

        # ---------- приветственный экран ----------
        self.welcome = tk.Frame(self.body, bg=WELCOME_BG)
        box = tk.Frame(self.welcome, bg=WELCOME_BG)
        box.place(relx=0.5, rely=0.44, anchor="center")
        stripe = tk.Canvas(box, width=len(theme.NES_STRIPE) * 28 - 6, height=24, bg=WELCOME_BG,
                           highlightthickness=0)
        stripe.pack(pady=(0, 16))
        for i, color in enumerate(theme.NES_STRIPE):
            stripe.create_rectangle(i * 28, 0, i * 28 + 22, 24, fill=color, outline="")
        tk.Label(box, text="NES-Dev-Station", bg=WELCOME_BG, fg="#ffd166",
                 font=("Segoe UI", 36, "bold")).pack()
        tk.Label(box, text="8-БИТНЫЙ КОНСТРУКТОР ИГР ДЛЯ NES", bg=WELCOME_BG, fg="#8fd3ff",
                 font=("Consolas", 11, "bold")).pack(pady=(6, 8))
        tk.Label(box, text="Конструктор игр для настоящей NES (Nintendo Entertainment System)",
                 bg=WELCOME_BG, fg="#dfe5ff", font=("Segoe UI", 12)).pack(pady=(4, 2))
        tk.Label(box, text="Нарисуйте спрайты, нажмите «Играть» — и получите ROM для консоли.\n"
                           "Никаких настроек и установки: всё уже внутри.",
                 bg=WELCOME_BG, fg="#aeb8e8", font=("Segoe UI", 10), justify="center").pack(pady=(0, 22))
        btns = tk.Frame(box, bg=WELCOME_BG)
        btns.pack()
        tk.Button(btns, text="Создать новый проект", command=self.new_project, bg="#f2b134",
                  fg="#1b1b1b", activebackground="#e0a020", relief="flat", bd=0, padx=20, pady=10,
                  font=("Segoe UI", 11, "bold"), cursor="hand2").pack(side="left", padx=6)
        tk.Button(btns, text="Открыть проект…", command=self.choose_open, bg="#3a4a9a", fg="#ffffff",
                  activebackground="#2f3d82", activeforeground="#ffffff", relief="flat", bd=0,
                  padx=20, pady=10, font=("Segoe UI", 11), cursor="hand2").pack(side="left", padx=6)
        tk.Button(btns, text="Пример Hello (в один клик)", command=self.open_example, bg="#2a6f97",
                  fg="#ffffff", activebackground="#225b7d", activeforeground="#ffffff", relief="flat",
                  bd=0, padx=20, pady=10, font=("Segoe UI", 11), cursor="hand2").pack(side="left", padx=6)
        tk.Label(self.welcome, text="ROM (iNES, mapper 0) работает на реальной NES, флеш-картриджах "
                                   "и в эмуляторах Mesen / FCEUX / Nestopia",
                 bg=WELCOME_BG, fg="#7d88bd", font=("Segoe UI", 9)).place(relx=0.5, rely=0.94, anchor="center")
        self.welcome.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _on_tab_changed(self, _event=None) -> None:
        tab = getattr(self, "tab_character", None)
        if tab is not None and str(self.notebook.select()) == str(tab):
            tab.on_show()

    def _bind_keys(self) -> None:
        self.bind("<Control-s>", lambda e: self.do_save())
        self.bind("<Control-o>", lambda e: self.choose_open())
        self.bind("<Control-n>", lambda e: self.new_project())
        self.bind("<Control-z>", lambda e: self._history("undo"))
        self.bind("<Control-y>", lambda e: self._history("redo"))
        self.bind("<Control-Z>", lambda e: self._history("redo"))
        self.bind("<F5>", lambda e: self.do_build())
        self.bind("<F6>", lambda e: self.do_play())
        self.bind("<KeyPress>", self._on_key_down)
        self.bind("<KeyRelease>", self._on_key_up)

    # ============================================================ состояние
    def set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _require_project(self) -> bool:
        if self.project is None:
            messagebox.showinfo("Нет проекта", "Сначала создайте новый проект или откройте существующий.",
                                parent=self)
            return False
        return True

    def _set_project_buttons(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for b in self.project_buttons:
            b.configure(state=state)

    def _update_title(self) -> None:
        if self.project is None:
            self.title(APP_TITLE)
        else:
            self.title(f"{APP_TITLE} — {self.project.title}{' *' if self.dirty else ''}")

    def mark_dirty(self) -> None:
        if self.project is None:
            return
        self.dirty = True
        self._update_title()
        self.set_status("Есть несохранённые изменения. «Собрать ROM» или «Играть» сохранят проект автоматически.")

    def on_palette_changed(self) -> None:
        """Палитра изменена во вкладке «Палитры» — обновляем цвета в редакторе спрайтов."""
        if self.project is None:
            return
        self.tab_sprite.refresh_palette()
        self.tab_character.refresh_palette()
        self.tab_screen.refresh_colors()
        self.mark_dirty()

    def _history(self, action: str) -> str:
        """Ctrl+Z / Ctrl+Y — отмена и повтор в текущей вкладке-редакторе."""
        if self.project is None:
            return "break"
        current = str(self.notebook.select())
        for tab, editor in ((self.tab_sprite, self.tab_sprite),
                            (self.tab_character, self.tab_character),
                            (self.tab_screen, self.tab_screen)):
            if current == str(tab):
                if action == "undo":
                    editor.undo()
                else:
                    editor.redo()
                break
        return "break"

    def _confirm_discard(self) -> bool:
        if not self.dirty or self.project is None:
            return True
        ans = messagebox.askyesnocancel("Несохранённые изменения",
                                        f"Сохранить изменения в проекте «{self.project.title}»?", parent=self)
        if ans is None:
            return False
        return self.do_save() if ans else True

    # ======================================================= проект: файлы
    def do_save(self) -> bool:
        if self.project is None:
            return False
        try:
            self.project.save()
        except (OSError, ProjectError) as e:
            messagebox.showerror("Ошибка сохранения", str(e), parent=self)
            return False
        self.dirty = False
        self._update_title()
        self.set_status(f"Сохранено: {self.project_dir}")
        return True

    def choose_open(self) -> None:
        if not self._confirm_discard():
            return
        folder = filedialog.askdirectory(title="Открыть проект NES-Dev-Station (папка с project.json)", parent=self)
        if folder:
            self.open_project(Path(folder))

    def open_project(self, path: Path) -> bool:
        if not self._confirm_discard():
            return False
        self.do_stop()
        try:
            project = Project.load(path)
        except ProjectError as e:
            messagebox.showerror("Не удалось открыть проект", f"{path}\n\n{e}", parent=self)
            return False
        self.project = project
        self.project_dir = Path(path).resolve()
        self.dirty = False
        self.last_result = None
        self.welcome.place_forget()
        self.tab_sprite.set_project(project)
        self.tab_character.set_project(project)
        self.tab_palette.set_project(project)
        self.tab_screen.set_project(project)
        self._clear_preview()
        self._set_project_buttons(True)
        self._update_title()
        self.notebook.select(self.tab_sprite)
        self.set_status(f"Открыт проект «{project.title}»: {self.project_dir}. "
                        f"Нажмите «Собрать ROM» (F5) или «Играть» (F6).")
        return True

    def new_project(self) -> None:
        if not self._confirm_discard():
            return
        folder = filedialog.askdirectory(title="Выберите папку для нового проекта (лучше пустую)", parent=self)
        if not folder:
            return
        root = Path(folder)
        if (root / "project.json").exists():
            if messagebox.askyesno("Проект уже существует",
                                   "В этой папке уже есть project.json.\nОткрыть существующий проект?",
                                   parent=self):
                self.open_project(root)
            return
        try:
            non_empty = any(root.iterdir())
        except OSError:
            non_empty = False
        if non_empty:
            root = root / "mygame"
            n = 2
            while root.exists():
                root = root.with_name(f"mygame{n}")
                n += 1
        title = simpledialog.askstring("Новый проект", "Название игры:", initialvalue="Моя игра", parent=self)
        if title is None:
            return
        title = title.strip() or "Моя игра"
        try:
            create_starter_project(root, title=title, name=safe_name(root.name))
        except OSError as e:
            messagebox.showerror("Ошибка", f"Не удалось создать проект:\n{e}", parent=self)
            return
        self.dirty = False
        self.open_project(root)
        self.set_status(f"Проект создан в {root}. Откройте вкладку «Персонажи», нарисуйте героя и нажмите «Играть» (F6)!")

    def open_example(self) -> None:
        if not self._confirm_discard():
            return
        base = Path.home() / "Documents" / "NES-Dev-Station" / "hello"
        if not (base / "project.json").exists():
            try:
                create_starter_project(base, title="Hello NES (пример)", name="hello")
            except OSError as e:
                messagebox.showerror("Ошибка", f"Не удалось создать пример:\n{e}", parent=self)
                return
        if self.open_project(base):
            self.set_status(f"Пример открыт: {base}. Нажмите «Играть» (F6) — герой побежит вправо.")

    # ======================================================= проект: сборка
    def _clear_preview(self) -> None:
        self.preview_label.configure(image="")
        self._preview_photo = None
        self._set_log("")
        self.play_canvas.delete("all")
        self._play_item = None
        self._play_photo = None
        self.play_info.set("")

    def _set_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", text)
        self.log_text.configure(state="disabled")

    def _build(self, switch_to_preview: bool = True):
        if self.project is None:
            return None
        self.do_stop()
        if not self.do_save():
            return None
        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            res = build_project(self.project_dir, preview_frames=PREVIEW_FRAMES)
        except (ProjectError, AsmError, ValueError, OSError) as e:
            self.configure(cursor="")
            self.set_status("Ошибка сборки — подробности в окне сообщения")
            messagebox.showerror("Ошибка сборки", str(e), parent=self)
            return None
        self.configure(cursor="")
        self.last_result = res
        self._show_preview(res)
        if switch_to_preview:
            self.notebook.select(self.tab_preview)
        self.set_status(f"ROM собран: {res.rom_path.name} ({len(res.rom)} байт). Нажмите «Играть» (F6).")
        return res

    def _show_preview(self, res) -> None:
        if res.preview_path and res.preview_path.exists():
            photo = png_to_photo(res.preview_path.read_bytes(), ZOOM)
            self._preview_photo = photo
            self.preview_label.configure(image=photo)
        syms = res.symbols
        data_used = syms["NametableData"] + 1024 - 0x8000
        lines = [
            f"ROM:      {res.rom_path}  ({len(res.rom)} байт = 16 заголовок + 32 КБ PRG + CHR-RAM 8 КБ)",
            f"Векторы:  reset=${syms['reset']:04X}  nmi=${syms['nmi']:04X}  irq=${syms['irq']:04X}",
            f"Память:   таблицы в сегменте DATA занимают {data_used} из 16384 байт; код — ${syms['reset']:04X}..",
            f"Превью:   {res.preview_path} (кадр {res.frames_run}, 256x240, показан x{ZOOM})",
            "Дальше:   вкладка «Игра» — запуск ROM в мини-эмуляторе; «Экспорт .nes…» — сохранить ROM для NES.",
        ]
        self._set_log("\n".join(lines))

    def do_build(self) -> None:
        self._build(switch_to_preview=True)

    def export_rom(self) -> None:
        if not self._require_project():
            return
        res = self.last_result
        if res is None or self.dirty or not res.rom_path.exists():
            res = self._build(switch_to_preview=False)
            if res is None:
                return
        path = filedialog.asksaveasfilename(
            title="Сохранить ROM для NES", defaultextension=".nes",
            initialfile=f"{self.project.name}.nes",
            filetypes=[("ROM для NES (iNES)", "*.nes"), ("Все файлы", "*.*")], parent=self)
        if not path:
            return
        try:
            Path(path).write_bytes(res.rom)
        except OSError as e:
            messagebox.showerror("Ошибка", f"Не удалось сохранить ROM:\n{e}", parent=self)
            return
        self.set_status(f"ROM сохранён: {path} — открывайте в Mesen/FCEUX/Nestopia или на реальной NES")

    # ====================================================== встроенная игра
    def do_play(self) -> None:
        if not self.project:
            return
        res = self.last_result
        if res is None or self.dirty or not res.rom_path.exists():
            res = self._build(switch_to_preview=False)
            if res is None:
                return
        else:
            self.do_stop()
        self.nes = NES(res.rom)
        self.nes.set_buttons(0)
        self._keys = 0
        self._play_photo = None
        self._play_item = None
        self.paused = False
        self.pause_btn.configure(text="⏸ Пауза")
        self.playing = True
        self._fps_t = time.perf_counter()
        self._fps_n = 0
        self.notebook.select(self.tab_play)
        self.play_canvas.focus_set()
        self.set_status("Идёт игра (мини-эмулятор). Управление: стрелки, Z — A, X — B, Enter — Start, Shift — Select.")
        self._tick()

    def do_pause(self) -> None:
        if not self.playing:
            return
        self.paused = not self.paused
        self.pause_btn.configure(text="▶ Продолжить" if self.paused else "⏸ Пауза")

    def do_stop(self) -> None:
        if not self.playing and self.nes is None:
            return
        self.playing = False
        self.paused = False
        self.nes = None
        self._keys = 0
        self.pause_btn.configure(text="⏸ Пауза")
        self.play_info.set("")

    def _show_frame(self, frame) -> None:
        photo = frame_to_photo(frame, ZOOM)
        if self._play_item is None:
            self._play_item = self.play_canvas.create_image(0, 0, anchor="nw", image=photo)
        else:
            self.play_canvas.itemconfigure(self._play_item, image=photo)
        self._play_photo = photo          # держим ссылку, иначе Tk удалит картинку

    def _tick(self) -> None:
        if not self.playing or self.nes is None:
            return
        if not self.paused:
            self.nes.set_buttons(self._keys)
            try:
                frame = self.nes.run_frame(render=True)
            except RuntimeError as e:
                self.do_stop()
                messagebox.showerror("Ошибка эмулятора", str(e), parent=self)
                return
            self._show_frame(frame)
            self._fps_n += 1
            now = time.perf_counter()
            if now - self._fps_t >= 0.5:
                fps = self._fps_n / (now - self._fps_t)
                self._fps_n = 0
                self._fps_t = now
                if self.playing:
                    self.play_info.set(f"Мини-эмулятор: {fps:.0f} кадр/с (на реальной NES — 60)")
        if self.playing:
            self.after(1, self._tick)

    def _on_key_down(self, e):
        if not self.playing:
            return None
        bit = KEYMAP.get(e.keysym)
        if bit:
            self._keys |= bit
            return "break"
        return None

    def _on_key_up(self, e):
        bit = KEYMAP.get(e.keysym)
        if bit:
            self._keys &= ~bit
            if self.playing:
                return "break"
        return None

    # ================================================================= закрытие
    def _on_close(self) -> None:
        if not self._confirm_discard():
            return
        self.do_stop()
        self.destroy()


def run(project_dir=None) -> None:
    """Запуск конструктора. Без project_dir открывается приветственный экран."""
    app = App(project_dir)
    app.mainloop()
