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
            # тайл 0 нарисован персонажем — в редакторе спрайтов он заблокирован
            self.assertTrue(ed._locked())

            # рисуем: выбираем цвет 2 и ставим пиксель (0,0) левой кнопкой
            class Ev:
                x = 5
                y = 5
            ed._pick_color(2)
            ed._paint(Ev(), erase=False)
            self.assertFalse(app.dirty)
            self.assertIn("персонаж", ed.hint_var.get())
            # добавляем собственный спрайтовый тайл (после тайлов персонажа)
            ed._add_tile()
            tile_idx = ed.index
            self.assertGreaterEqual(tile_idx, 7)
            ed._paint(Ev(), erase=False)
            self.assertTrue(app.dirty)
            self.assertEqual(Project.load(self.root_dir).sprites[-1][0] & 0x80, 0)  # на диске ещё старое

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
            off = 0x1000 + tile_idx * 16
            self.assertTrue(nes.ppu.chr[off + 8] & 0x80, "нарисованный пиксель спрайта не попал в CHR-RAM")
            self.assertFalse(nes.ppu.chr[off] & 0x80, "цвет 2 не должен ставить бит в младшей плоскости")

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

            # добавляем свой спрайтовый тайл (тайлы персонажа не редактируются)
            ed._add_tile()
            idx = ed.index

            # чистим тайл и заливаем его целиком цветом 2 одним кликом
            ed._clear_tile()
            self.assertEqual(ed._target()[idx], bytes(16))
            ed.tool_var.set("fill")
            ed._on_tool()

            class Ev:
                x = 5
                y = 5

            ed._pick_color(2)
            ed._press(Ev(), False)
            ed._release()
            grid = tile_pixels(ed._target()[idx])
            self.assertTrue(all(v == 2 for row in grid for v in row))
            # отмена и повтор заливки
            self.assertTrue(ed.undo())
            self.assertEqual(ed._target()[idx], bytes(16))
            self.assertTrue(ed.redo())
            grid = tile_pixels(ed._target()[idx])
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
            row = tile_pixels(ed._target()[idx])[0]
            self.assertEqual((row[0], row[1]), (3, 3))
            self.assertTrue(ed.undo())
            row = tile_pixels(ed._target()[idx])[0]
            self.assertEqual((row[0], row[1]), (2, 2))

            # новый тайл тоже отменяется
            n = len(ed._target())
            ed._add_tile()
            self.assertEqual(len(ed._target()), n + 1)
            self.assertTrue(ed.undo())
            self.assertEqual(len(ed._target()), n)
            self.assertEqual(ed.index, idx)

            # Ctrl+Z через главное окно работает для активной вкладки
            app.notebook.select(app.tab_sprite)
            ed._pick_color(1)
            ed._press(Ev(), False)
            ed._release()
            self.assertEqual(tile_pixels(ed._target()[idx])[0][0], 1)
            app._history("undo")
            self.assertEqual(tile_pixels(ed._target()[idx])[0][0], 2)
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
            # и цвет 1 палитры 1 — это цвет героя (он использует палитру 1)
            pe._select("spr", 1, 1)
            pe._apply_color(0x2A)
            self.assertEqual(app.project.palette_spr[1][1], 0x2A)
            ed.ts_var.set("spr")
            ed._on_tileset()
            self.assertEqual(ed._colors()[1], "#" + NES_PALETTE_HEX[0x2A].lower())
            self.assertEqual(ed.swatches[1].cget("bg"), "#" + NES_PALETTE_HEX[0x2A].lower())
            # редактор персонажей тоже перекрасился
            ce = app.tab_character
            self.assertEqual(ce.swatches[1].cget("bg"), "#" + NES_PALETTE_HEX[0x2A].lower())

            # сборка сохраняет палитры и переносит их в PPU
            app.do_build()
            self.assertEqual(self.calls, [])
            loaded = Project.load(self.root_dir)
            self.assertEqual(loaded.palette_bg[1][2], 0x16)
            self.assertEqual(loaded.palette_bg[0][2], 0x2A)
            self.assertEqual(loaded.palette_bg[3][0], 0x11)
            self.assertEqual(loaded.palette_spr[0][1], 0x2A)
            self.assertEqual(loaded.palette_spr[1][1], 0x2A)
            nes = app_mod.NES(app.last_result.rom)
            frame = nes.run_frames(12, render_last=True)
            self.assertEqual(nes.ppu.palette[0], 0x11)
            self.assertEqual(nes.ppu.palette[4 + 2], 0x16)
            self.assertEqual(nes.ppu.palette[16 + 1], 0x2A)
            self.assertEqual(nes.ppu.palette[16 + 4 + 1], 0x2A)
            self.assertIn(0x16, frame)
            self.assertIn(0x2A, frame)
            self.assertEqual(nes.ppu.oam[2], 1)       # спрайты героя рисуются палитрой 1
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

    def test_character_editor(self):
        from nesdevstation.gui.character_editor import frame_hex_colors

        app_mod = self.app_mod
        app = app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            ce = app.tab_character
            proj = app.project
            self.assertEqual(len(proj.characters), 1)
            self.assertEqual(len(ce._char_items), 1)
            self.assertEqual(len(ce._frame_items), 2)
            self.assertEqual(ce._zoom, 24)
            self.assertIn("hero", ce.info_var.get())
            self.assertIn("занято 7 из 256", ce.budget_var.get())
            self.assertEqual(ce.canvas.itemcget(ce._cells[2][6], "fill"),
                             frame_hex_colors(proj, 1)[1])

            class Ev:
                def __init__(self, x, y):
                    self.x, self.y = x, y

            zoom = ce._zoom

            # карандаш: клик по пикселю (ряд 2, столбец 6) цветом 3
            ce._pick_color(3)
            ce._press(Ev(6 * zoom + 2, 2 * zoom + 2), False)
            ce._release()
            ch = proj.characters[0]
            self.assertEqual(ch.frames[0][2][6], 3)
            self.assertTrue(app.dirty)
            self.assertEqual(len(proj.sprites), 8)        # новая клетка 8×8 -> новый тайл
            self.assertEqual(ce.canvas.itemcget(ce._cells[2][6], "fill"),
                             frame_hex_colors(proj, 1)[3])
            self.assertIn("занято 8 из 256", ce.budget_var.get())

            # сборка: новый пиксель героя виден в мини-эмуляторе
            app.do_build()
            self.assertEqual(self.calls, [])
            nes = app_mod.NES(app.last_result.rom)
            frame = nes.run_frames(12, render_last=True)
            self.assertEqual(nes.ppu.oam[1], 7)           # левая верхняя клетка — новый тайл
            self.assertEqual(frame[(148 + 2) * 256 + (123 + 6)], 0x28)

            # отмена и повтор через главное окно (Ctrl+Z / Ctrl+Y)
            app.notebook.select(ce)
            app._history("undo")
            self.assertEqual(app.project.characters[0].frames[0][2][6], 1)
            self.assertEqual(len(app.project.sprites), 7)
            app._history("redo")
            self.assertEqual(app.project.characters[0].frames[0][2][6], 3)
            self.assertEqual(len(app.project.sprites), 8)
            ch = app.project.characters[0]

            # ПКМ — стереть пиксель
            ce._press(Ev(6 * zoom + 2, 2 * zoom + 2), True)
            ce._release()
            ch = app.project.characters[0]
            self.assertEqual(ch.frames[0][2][6], 0)
            self.assertTrue(ce.undo())

            # пипетка берёт цвет из пикселя (жёлтый — цвет 3)
            ce._pick_color(0)
            ce.tool_var.set("pipette")
            ce._on_tool()
            ce._press(Ev(4 * zoom + 2, 4 * zoom + 2), True)
            ce._release()
            self.assertEqual(ce.color, 3)
            ce.tool_var.set("pencil")
            ce._on_tool()

            # переключение кадра (клик по списку кадров зовёт _select_frame)
            ce._select_frame(1)
            self.assertEqual(ce.frame_index, 1)
            self.assertEqual(ce.canvas.itemcget(ce._cells[0][0], "fill"),
                             frame_hex_colors(proj, 1)[0])

            # заливка: прозрачный фон кадра 1 цветом 2
            ce._pick_color(2)
            ce.tool_var.set("fill")
            ce._on_tool()
            ce._press(Ev(2, 2), False)
            ce._release()
            ch = app.project.characters[0]
            self.assertEqual(ch.frames[1][0][0], 2)
            self.assertTrue(ce.undo())
            ch = app.project.characters[0]
            self.assertEqual(ch.frames[1][0][0], 0)
            ce.tool_var.set("pencil")
            ce._on_tool()

            # размер холста: 32×32 (зум 12), затем 16×24 (зум 16) и обратно
            ce.size_var.set("32x32")
            ce._on_size()
            ch = app.project.characters[0]
            self.assertEqual((ch.width, ch.height), (32, 32))
            self.assertEqual(ce._zoom, 12)
            self.assertTrue(all(len(f) == 32 and all(len(r) == 32 for r in f) for f in ch.frames))
            self.assertEqual(ch.frames[0][2][6], 3)        # пиксель не потерялся
            self.assertTrue(ce.undo())
            ce.size_var.set("16x24")
            ce._on_size()
            ch = app.project.characters[0]
            self.assertEqual((ch.width, ch.height), (16, 24))
            self.assertEqual(ce._zoom, 16)
            self.assertTrue(ce.undo())
            self.assertEqual((proj.characters[0].width, proj.characters[0].height), (16, 16))

            # палитра персонажа
            ce.pal_var.set(2)
            ce._on_palette()
            self.assertEqual(proj.characters[0].palette, 2)
            self.assertEqual(ce.swatches[1].cget("bg"), frame_hex_colors(proj, 2)[1])
            self.assertTrue(ce.undo())
            self.assertEqual(proj.characters[0].palette, 1)

            # кадры: добавить, копия, очистить, удалить
            ce._select_frame(0)                          # выбираем кадр 0
            self.assertEqual(ce.frame_index, 0)
            ce._add_frame()
            self.assertEqual(len(proj.characters[0].frames), 3)
            self.assertEqual(ce.frame_index, 1)
            self.assertEqual(proj.characters[0].frames[1][0][0], 0)
            ce._copy_frame()
            self.assertEqual(len(proj.characters[0].frames), 4)
            self.assertEqual(ce.frame_index, 2)
            ce._pick_color(2)
            ce._press(Ev(2, 2), False)
            ce._release()
            self.assertEqual(proj.characters[0].frames[2][0][0], 2)
            ce._clear_frame()
            self.assertTrue(all(v == 0 for row in proj.characters[0].frames[2] for v in row))
            self.assertTrue(ce.undo())
            self.assertEqual(proj.characters[0].frames[2][0][0], 2)
            ce._delete_frame()
            self.assertEqual(len(proj.characters[0].frames), 3)
            self.assertEqual(ce.frame_index, 2)
            self.assertEqual(len(ce._frame_items), 3)
            self.assertEqual(self.calls, [])
        finally:
            app.do_stop()
            app.destroy()

    def test_character_new_copy_rename_delete(self):
        app_mod = self.app_mod
        app = app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            ce = app.tab_character
            proj = app.project
            app.notebook.select(ce)

            class Ev:
                def __init__(self, x, y):
                    self.x, self.y = x, y

            # новый персонаж: пустой 16×16, один кадр
            ce._new_character()
            self.assertEqual([c.name for c in proj.characters], ["hero", "Персонаж 1"])
            self.assertEqual(ce.char_index, 1)
            self.assertEqual(ce.frame_index, 0)
            self.assertEqual(len(proj.characters[1].frames), 1)
            self.assertEqual(str(ce._del_frame_btn.cget("state")), "disabled")
            self.assertEqual(len(proj.sprites), 7)          # пустой кадр новых тайлов не добавил
            self.assertIn("Персонаж 1", ce.info_var.get())

            # рисуем пиксель — появляется 8-й тайл
            ce._pick_color(2)
            ce._press(Ev(1, 1), False)
            ce._release()
            self.assertEqual(proj.characters[1].frames[0][0][0], 2)
            self.assertEqual(len(proj.sprites), 8)
            self.assertIn("занято 8 из 256", ce.budget_var.get())

            # копия персонажа делит те же тайлы
            ce._copy_character()
            self.assertEqual([c.name for c in proj.characters],
                             ["hero", "Персонаж 1", "Персонаж 1 копия"])
            self.assertEqual(ce.char_index, 2)
            self.assertEqual(proj.characters[2].frames[0][0][0], 2)
            self.assertEqual(len(proj.sprites), 8)

            # переименование
            orig_ask = app_mod.simpledialog.askstring
            app_mod.simpledialog.askstring = lambda *a, **k: "враг"
            try:
                ce._rename_character()
            finally:
                app_mod.simpledialog.askstring = orig_ask
            self.assertEqual(app.project.characters[2].name, "враг")

            # редактор спрайтов видит изменения и сбросил свою историю отмены
            ed = app.tab_sprite
            self.assertEqual(len(ed._target()), 8)
            self.assertFalse(ed.undo())

            # удаление и отмена удаления
            ce._delete_character()
            self.assertEqual([c.name for c in proj.characters], ["hero", "Персонаж 1"])
            self.assertTrue(ce.undo())
            self.assertEqual([c.name for c in proj.characters], ["hero", "Персонаж 1", "враг"])
            self.assertEqual(ce.char_index, 2)
            self.assertEqual(len(self.calls), 1)            # только подтверждение удаления
            self.calls.clear()

            # сохранение и сборка: персонажи на диске и в ROM
            app.do_build()
            self.assertEqual(self.calls, [])
            loaded = Project.load(self.root_dir)
            self.assertEqual([c.name for c in loaded.characters], ["hero", "Персонаж 1", "враг"])
            self.assertEqual(len(loaded.sprites), 8)
            nes = app_mod.NES(app.last_result.rom)
            nes.run_frames(12)
            self.assertEqual(list(nes.ppu.oam[:4]), [147, 0, 1, 123])  # герой рисуется
            self.assertEqual(self.calls, [])
        finally:
            app.do_stop()
            app.destroy()

    def test_character_tile_limit_rollback(self):
        from nesdevstation.characters import Character

        def unique_frame(n: int):
            """32×32: 16 клеток 8×8, все разные и непустые (номер кадра + номер клетки)."""
            frame = [[0] * 32 for _ in range(32)]
            for cell in range(16):
                idx = n * 16 + cell + 1
                cx, cy = (cell % 4) * 8, (cell // 4) * 8
                frame[cy + 1][cx + 1] = 1
                for b in range(8):
                    if idx & (1 << b):
                        frame[cy + 2][cx + b] = 1
            return frame

        app = self.app_mod.App()
        app.withdraw()
        try:
            self.assertTrue(app.open_project(self.root_dir))
            ce = app.tab_character
            proj = app.project
            proj.characters = [Character(name="big", width=32, height=32, palette=0,
                                         frames=[unique_frame(0)])]
            proj.character_tiles = []
            proj.sprites = []
            proj.sync_character_tiles()
            ce.char_index = ce.frame_index = 0
            ce._refresh_ui()
            # 15 кадров × 16 клеток = 240 уникальных тайлов + 1 пустой
            for n in range(1, 15):
                ce._record()
                proj.characters[0].frames.append(unique_frame(n))
                ce.frame_index = n
                self.assertTrue(ce._commit_edit(), f"кадр {n} должен поместиться")
            self.assertEqual(len(proj.sprites), 15 * 16 + 1)
            self.assertIn("занято 241 из 256", ce.budget_var.get())

            # 16-й кадр: 256 уникальных + пустой = 257 > 256 — предупреждение и откат
            before_undo = len(ce._undo)
            undo_before = ce._snapshot()
            ce._record()
            proj.characters[0].frames.append(unique_frame(15))
            ok = ce._commit_edit()
            self.assertFalse(ok)
            self.assertEqual(len(proj.characters[0].frames), 15)
            self.assertEqual(len(proj.sprites), 241)
            self.assertEqual(len(ce._undo), before_undo)     # запись отмены откатана
            self.assertEqual(undo_before[2][0].frames, proj.characters[0].frames)
            self.assertTrue(any(kind == "showwarning" and "Лимит NES" in text
                                for kind, text in self.calls), self.calls)
            self.assertEqual(len(ce._redo), 0)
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
            self.assertEqual(app.tab_character.canvas.cget("bg"), theme.DARK["tile_canvas_bg"])
            self.assertEqual(app.tab_character.char_canvas.cget("bg"), theme.DARK["list_bg"])
            self.assertEqual(app.tab_character.frame_canvas.cget("bg"), theme.DARK["list_bg"])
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
