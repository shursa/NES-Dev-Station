"""Дымовой тест GUI: окно конструктора, редактор спрайтов, сборка и «Игра».

Тест требует графической сессии (Tk). Если дисплей недоступен — тест пропускается.
Диалоги messagebox подменяются заглушками, чтобы ошибка не «повисла» на модальном окне.
"""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from nesdevstation.project import Project, create_starter_project

try:
    import tkinter as tk
    _probe = tk.Tk()
    _probe.destroy()
    TK_OK = True
except Exception:  # pragma: no cover - зависит от окружения
    TK_OK = False


@unittest.skipUnless(TK_OK, "нет графической сессии для Tk")
class TestGuiSmoke(unittest.TestCase):
    def setUp(self):
        from nesdevstation.gui import app as app_mod
        self.app_mod = app_mod
        self.calls: list[tuple[str, str]] = []

        def fake(kind):
            def _fn(title, message="", **kw):
                self.calls.append((kind, f"{title}: {message}"))
                if kind in ("showerror", "showinfo", "showwarning"):
                    return "ok"
                return True
            return _fn

        self._orig = {n: getattr(app_mod.messagebox, n) for n in ("showerror", "showinfo", "showwarning", "askyesno", "askyesnocancel")}
        for n in self._orig:
            setattr(app_mod.messagebox, n, fake(n))
        self._tmp = tempfile.TemporaryDirectory()
        self.root_dir = Path(self._tmp.name) / "demo"
        create_starter_project(self.root_dir, title="GUI Demo", name="demo")

    def tearDown(self):
        for n, fn in self._orig.items():
            setattr(self.app_mod.messagebox, n, fn)
        self._tmp.cleanup()

    def test_open_edit_build_play(self):
        app_mod = self.app_mod
        app = app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            self.assertEqual(self.calls, [])
            ed = app.tab_sprite
            self.assertEqual(ed.tileset, "spr")
            self.assertEqual(ed.index, 0)

            # рисуем: выбираем цвет 2 и ставим пиксель (0,0) левой кнопкой
            class Ev:
                x = 5
                y = 5
            ed._pick_color(2)
            ed._paint(Ev(), erase=False)
            self.assertTrue(app.dirty)
            self.assertEqual(Project.load(self.root_dir).sprites[0][0] & 0x80, 0)  # на диске ещё старое

            # переключаемся на фон, добавляем тайл, копируем, чистим, отражаем
            ed.ts_var.set("bg")
            ed._on_tileset()
            n_bg = len(ed._target())
            ext = type("E", (), {"x": 5, "y": 5})()
            ed._add_tile()
            self.assertEqual(len(ed._target()), n_bg + 1)
            ed._pick_color(3)
            ed._paint(ext, erase=False)
            ed._flip("x")
            ed._flip("y")
            ed._clear_tile()
            self.assertEqual(ed._target()[-1], bytes(16))
            ed._copy_tile()
            self.assertEqual(len(ed._target()), n_bg + 2)

            # сборка: сохраняет проект, собирает ROM, готовит превью
            app.do_build()
            self.assertEqual(self.calls, [])
            self.assertIsNotNone(app.last_result)
            self.assertTrue(app.last_result.rom_path.is_file())
            self.assertFalse(app.dirty)
            # правка спрайта реально попала в ROM
            nes = app_mod.NES(app.last_result.rom)
            nes.run_frames(12)
            # цвет 2 — это старшая плоскость (байт 8 тайла), пиксель (0,0) — бит 7
            self.assertTrue(nes.ppu.chr[0x1008] & 0x80, "нарисованный пиксель спрайта не попал в CHR-RAM")
            self.assertFalse(nes.ppu.chr[0x1000] & 0x80, "цвет 2 не должен ставить бит в младшей плоскости")

            # игра: несколько тиков цикла мини-эмулятора
            app.do_play()
            self.assertTrue(app.playing)
            for _ in range(6):
                app.update()
                time.sleep(0.02)
            self.assertIsNotNone(app._play_photo)
            app.do_pause()
            self.assertTrue(app.paused)
            app.do_pause()
            app.do_stop()
            self.assertFalse(app.playing)
            self.assertEqual(self.calls, [])
        finally:
            app.do_stop()
            app.destroy()

    def test_sprite_tools_and_undo(self):
        from nesdevstation.assets import tile_pixels

        app = self.app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            ed = app.tab_sprite

            # чистим тайл 0 и заливаем его целиком цветом 2 одним кликом
            ed._clear_tile()
            self.assertEqual(ed._target()[0], bytes(16))
            ed.tool_var.set("fill")
            ed._on_tool()

            class Ev:
                x = 5
                y = 5

            ed._pick_color(2)
            ed._press(Ev(), False)
            ed._release()
            grid = tile_pixels(ed._target()[0])
            self.assertTrue(all(v == 2 for row in grid for v in row))
            # отмена и повтор заливки
            self.assertTrue(ed.undo())
            self.assertEqual(ed._target()[0], bytes(16))
            self.assertTrue(ed.redo())
            grid = tile_pixels(ed._target()[0])
            self.assertTrue(all(v == 2 for row in grid for v in row))

            # пипетка берёт цвет из пикселя
            ed._pick_color(0)
            ed.tool_var.set("pipette")
            ed._on_tool()
            ed._press(Ev(), True)
            ed._release()
            self.assertEqual(ed.color, 2)
            ed.tool_var.set("pencil")
            ed._on_tool()

            # карандаш: два пикселя за один штрих отменяются разом
            ed._pick_color(3)
            ed._press(Ev(), False)
            ev2 = type("E", (), {"x": 35, "y": 5})()
            ed._drag(ev2, False)
            ed._release()
            row = tile_pixels(ed._target()[0])[0]
            self.assertEqual((row[0], row[1]), (3, 3))
            self.assertTrue(ed.undo())
            row = tile_pixels(ed._target()[0])[0]
            self.assertEqual((row[0], row[1]), (2, 2))

            # новый тайл тоже отменяется
            n = len(ed._target())
            ed._add_tile()
            self.assertEqual(len(ed._target()), n + 1)
            self.assertTrue(ed.undo())
            self.assertEqual(len(ed._target()), n)

            # Ctrl+Z через главное окно работает для активной вкладки
            app.notebook.select(app.tab_sprite)
            ed._pick_color(1)
            ed._press(Ev(), False)
            ed._release()
            self.assertEqual(tile_pixels(ed._target()[0])[0][0], 1)
            app._history("undo")
            self.assertEqual(tile_pixels(ed._target()[0])[0][0], 2)
            self.assertEqual(self.calls, [])
        finally:
            app.do_stop()
            app.destroy()

    def test_palette_editor(self):
        from nesdevstation.palette import NES_PALETTE_HEX

        app_mod = self.app_mod
        app = app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            pe = app.tab_palette
            ed = app.tab_sprite
            self.assertEqual(pe.sel, ("bg", 0, 1))

            # фон: цвет 2 палитры 1 (кирпичи) -> красный
            pe._select("bg", 1, 2)
            self.assertEqual(pe.sel, ("bg", 1, 2))
            pe._apply_color(0x16)
            self.assertEqual(app.project.palette_bg[1][2], 0x16)
            self.assertTrue(app.dirty)
            # цвет 2 палитры 0 -> зелёный; редактор фоновых тайлов должен перекраситься
            pe._select("bg", 0, 2)
            pe._apply_color(0x2A)
            ed.ts_var.set("bg")
            ed._on_tileset()
            self.assertEqual(ed._colors()[2], "#" + NES_PALETTE_HEX[0x2A].lower())
            self.assertEqual(ed.swatches[2].cget("bg"), "#" + NES_PALETTE_HEX[0x2A].lower())

            # цвет 0 фона общий: меняется сразу во всех четырёх фоновых палитрах
            pe._select("bg", 2, 0)
            self.assertEqual(pe.sel, ("bg", 0, 0))
            pe._apply_color(0x11)
            self.assertEqual([p[0] for p in app.project.palette_bg], [0x11] * 4)

            # цвет 0 спрайтов прозрачный — не выбирается; цвет 1 спрайтовой палитры 0 меняется
            sel_before = pe.sel
            pe._select("spr", 0, 0)
            self.assertEqual(pe.sel, sel_before)
            pe._select("spr", 0, 1)
            pe._apply_color(0x2A)
            self.assertEqual(app.project.palette_spr[0][1], 0x2A)
            ed.ts_var.set("spr")
            ed._on_tileset()
            self.assertEqual(ed._colors()[1], "#" + NES_PALETTE_HEX[0x2A].lower())
            self.assertEqual(ed.swatches[1].cget("bg"), "#" + NES_PALETTE_HEX[0x2A].lower())

            # сборка сохраняет палитры и переносит их в PPU
            app.do_build()
            self.assertEqual(self.calls, [])
            loaded = Project.load(self.root_dir)
            self.assertEqual(loaded.palette_bg[1][2], 0x16)
            self.assertEqual(loaded.palette_bg[0][2], 0x2A)
            self.assertEqual(loaded.palette_bg[3][0], 0x11)
            self.assertEqual(loaded.palette_spr[0][1], 0x2A)
            nes = app_mod.NES(app.last_result.rom)
            frame = nes.run_frames(12, render_last=True)
            self.assertEqual(nes.ppu.palette[0], 0x11)
            self.assertEqual(nes.ppu.palette[4 + 2], 0x16)
            self.assertEqual(nes.ppu.palette[16 + 1], 0x2A)
            self.assertIn(0x16, frame)
            self.assertIn(0x2A, frame)
            self.assertEqual(self.calls, [])
        finally:
            app.do_stop()
            app.destroy()

    def test_screen_editor(self):
        from nesdevstation.gui.screen_editor import CELL

        app_mod = self.app_mod
        app = app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            se = app.tab_screen
            self.assertEqual(len(app.project.metatiles), 48)
            self.assertEqual(len(se._thumb_items), 48)
            self.assertIsNotNone(se._screen_photo)

            # кисть — метатайл с кирпичами (палитра 1, есть ненулевые тайлы)
            brick = next(i for i, m in enumerate(app.project.metatiles)
                         if m.palette == 1 and m.tiles[0] != 0)
            se.meta_index = brick
            mc, mr = 5, 2

            class Ev:
                x = mc * CELL + 4
                y = mr * CELL + 4

            se._paint(Ev(), erase=False)
            self.assertEqual(app.project.map_meta[mr][mc], brick)
            self.assertEqual(app.project.screen_tiles[mr * 2][mc * 2], app.project.metatiles[brick].tiles[0])
            self.assertEqual(app.project.screen_palettes[mr][mc], 1)
            self.assertTrue(app.dirty)

            # правый клик — стереть (пустой метатайл из тайла 0)
            se._paint(Ev(), erase=True)
            empty = app.project.map_meta[mr][mc]
            self.assertNotEqual(empty, brick)
            for dr in (0, 1):
                for dc in (0, 1):
                    self.assertEqual(app.project.screen_tiles[mr * 2 + dr][mc * 2 + dc], 0)

            # отмена возвращает кирпич, повтор — снова пусто
            self.assertTrue(se.undo())
            self.assertEqual(app.project.map_meta[mr][mc], brick)
            self.assertEqual(app.project.screen_tiles[mr * 2][mc * 2],
                             app.project.metatiles[brick].tiles[0])
            self.assertTrue(se.redo())
            self.assertEqual(app.project.map_meta[mr][mc], empty)
            self.assertEqual(app.project.screen_tiles[mr * 2][mc * 2], 0)

            # очистка экрана, отмена и повтор
            before_clear = [list(r) for r in app.project.screen_tiles]
            se._clear_screen()
            self.assertTrue(all(v == 0 for row in app.project.screen_tiles for v in row))
            self.assertTrue(se.undo())
            self.assertEqual(app.project.screen_tiles, before_clear)
            self.assertTrue(se.redo())
            self.assertTrue(all(v == 0 for row in app.project.screen_tiles for v in row))
            self.assertTrue(se.undo())
            self.assertEqual(app.project.screen_tiles, before_clear)

            # сохранение и сборка: карта и экран на диске и в ROM
            app.do_build()
            self.assertEqual(self.calls, [])
            loaded = Project.load(self.root_dir)
            self.assertEqual(loaded.map_meta[mr][mc], app.project.map_meta[mr][mc])
            self.assertEqual(loaded.screen_tiles, app.project.screen_tiles)

            # смена палитры перекрашивает и экран
            pe = app.tab_palette
            pe._select("bg", 0, 1)
            pe._apply_color(0x16)
            self.assertIsNotNone(se._screen_photo)
            self.assertEqual(self.calls, [])
        finally:
            app.do_stop()
            app.destroy()

    def test_theme_toggle(self):
        from nesdevstation.gui import theme

        orig = theme.current
        theme.current = theme.LIGHT
        app = self.app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            self.assertEqual(app.tab_sprite.list_canvas.cget("bg"), theme.LIGHT["list_bg"])
            app.toggle_theme()
            self.assertEqual(theme.current["name"], "dark")
            self.assertEqual(app.cget("bg"), theme.DARK["bg"])
            self.assertEqual(app.tab_sprite.list_canvas.cget("bg"), theme.DARK["list_bg"])
            self.assertEqual(app.tab_screen.list_canvas.cget("bg"), theme.DARK["list_bg"])
            self.assertEqual(app.tab_screen.canvas.cget("bg"), theme.DARK["preview_bg"])
            self.assertIsNotNone(app.tab_screen._screen_photo)
            self.assertEqual(app.tab_palette.spr_cells[0][0].cget("bg"), theme.DARK["chip_bg"])
            self.assertEqual(app.project_buttons[1].cget("bg"), theme.DARK["toolbar"]["teal"][0])
            self.assertEqual(app.theme_btn.cget("text"), "Светлая тема")
            self.assertTrue(app.tab_sprite.undo() is False)   # история не сломана сменой темы
            app.toggle_theme()
            self.assertEqual(theme.current["name"], "light")
            self.assertEqual(app.tab_sprite.list_canvas.cget("bg"), theme.LIGHT["list_bg"])
            self.assertEqual(app.theme_btn.cget("text"), "Тёмная тема")
            self.assertEqual(self.calls, [])
        finally:
            theme.current = orig
            app.do_stop()
            app.destroy()

    def test_welcome_without_project(self):
        app = self.app_mod.App()
        app.update()
        try:
            self.assertIsNone(app.project)
            # строка состояния видима внизу окна, а не «съедена» вкладками
            self.assertTrue(app.status_label.winfo_ismapped())
            self.assertGreater(app.status_label.winfo_height(), 5)
            self.assertGreater(app.status_label.winfo_y(), 500)
            self.assertEqual(str(app.project_buttons[1].cget("state")), "disabled")
            # без проекта сборка/игра не падают
            app.do_build()
            app.do_play()
            app.do_stop()
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
