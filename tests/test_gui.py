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
