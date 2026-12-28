"""Тесты формата проекта, шаблона и самопроверки."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nesdevstation.assets import pixels_to_tile, tile_pixels
from nesdevstation.emulator.nes import NES
from nesdevstation.project import (
    Project, ProjectError, build_project, create_starter_project, make_starter_project, safe_name,
)


class TestTilePixels(unittest.TestCase):
    def test_roundtrip(self):
        pix = [[(r + c) % 4 for c in range(8)] for r in range(8)]
        data = pixels_to_tile(pix)
        self.assertEqual(len(data), 16)
        self.assertEqual(tile_pixels(data), pix)

    def test_bad_shape(self):
        with self.assertRaises(ValueError):
            pixels_to_tile([[0] * 7] * 8)


class TestProjectFormat(unittest.TestCase):
    def test_starter_save_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            created = create_starter_project(root, title="Демо", name="demo")
            for rel in ("project.json", "gfx/tiles.json", "gfx/sprites.json", "gfx/screen.json",
                        "gfx/characters.json", "src/main.s"):
                self.assertTrue((root / rel).is_file(), rel)
            loaded = Project.load(root)
            self.assertEqual(loaded.title, "Демо")
            self.assertEqual(loaded.name, "demo")
            self.assertEqual(loaded.tiles, created.tiles)
            self.assertEqual(loaded.sprites, created.sprites)
            self.assertEqual(loaded.screen_tiles, created.screen_tiles)
            self.assertEqual(loaded.screen_palettes, created.screen_palettes)
            self.assertEqual(loaded.palette_bg, created.palette_bg)
            self.assertEqual(loaded.palette_spr, created.palette_spr)
            self.assertEqual(len(loaded.characters), 1)
            self.assertEqual(loaded.characters[0].name, "hero")
            self.assertEqual(loaded.characters[0].frames, created.characters[0].frames)
            self.assertEqual(loaded.character_meta, created.character_meta)
            # тайлов и спрайтов немного, таблицы шаблонов дополняются нулями до 4 КБ
            assets = loaded.to_assets()
            self.assertEqual(len(assets.bg_chr), 4096)
            self.assertEqual(len(assets.spr_chr), 4096)
            self.assertEqual(len(assets.palette), 32)
            self.assertEqual(len(assets.nametable), 1024)

    def test_json_is_human_readable(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            create_starter_project(root, title="Demo", name="demo")
            meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["format"], 1)
            self.assertEqual(meta["files"]["tiles"], "gfx/tiles.json")
            tiles = json.loads((root / "gfx" / "tiles.json").read_text(encoding="utf-8"))
            self.assertEqual(len(tiles["tiles"][0]), 8)
            self.assertEqual(set("".join(tiles["tiles"][0])), {"."})     # тайл 0 пустой
            screen = json.loads((root / "gfx" / "screen.json").read_text(encoding="utf-8"))
            self.assertEqual(len(screen["tiles"]), 30)
            self.assertEqual(len(screen["tiles"][0]), 32)
            self.assertEqual(len(screen["palettes"]), 15)
            self.assertEqual(len(screen["palettes"][0]), 16)

    def test_edit_sprite_changes_rom(self):
        """Добавляем свой спрайтовый тайл, сохраняем, собираем — в ROM меняется CHR."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            res1 = build_project(root, preview=False)
            pix = [[0] * 8 for _ in range(8)]
            pix[0] = [3] * 8
            proj.sprites.append(pixels_to_tile(pix))     # новый тайл вне пула персонажей
            slot = len(proj.sprites) - 1
            self.assertNotIn(slot, proj.character_tiles)
            proj.save()
            self.assertEqual(Project.load(root).sprites[slot], pixels_to_tile(pix))
            res2 = build_project(root, preview=False)
            self.assertNotEqual(res1.rom, res2.rom)
            nes = NES(res2.rom)
            nes.run_frames(12)
            # верхняя строка тайла — 8 пикселей цвета 3: обе плоскости, байт 0 = $FF
            off = 0x1000 + slot * 16
            self.assertEqual(list(nes.ppu.chr[off:off + 8]), [0xFF, 0, 0, 0, 0, 0, 0, 0])
            self.assertEqual(list(nes.ppu.chr[off + 8:off + 16]), [0xFF, 0, 0, 0, 0, 0, 0, 0])

    def test_palette_edit_changes_rom(self):
        """Правка палитр (фон и спрайты) сохраняется и попадает в ROM и на экран."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            res1 = build_project(root, preview=False)
            # цвет 2 фоновой палитры 1 (кирпичи) и цвет 1 спрайтовой палитры 1 (герой)
            proj.palette_bg[1][2] = 0x16
            proj.palette_spr[1][1] = 0x2A
            proj.save()
            loaded = Project.load(root)
            self.assertEqual(loaded.palette_bg[1][2], 0x16)
            self.assertEqual(loaded.palette_spr[1][1], 0x2A)
            res2 = build_project(root, preview=False)
            self.assertNotEqual(res1.rom, res2.rom)
            nes = NES(res2.rom)
            frame = nes.run_frames(12, render_last=True)
            self.assertEqual(nes.ppu.palette[4 + 2], 0x16)      # BG палитра 1, цвет 2
            self.assertEqual(nes.ppu.palette[16 + 4 + 1], 0x2A) # SPR палитра 1, цвет 1
            self.assertIn(0x16, frame)                           # кирпичи перекрашены
            self.assertIn(0x2A, frame)                           # герой перекрашен

    def test_metatiles_map_roundtrip(self):
        """Карта метатайлов 16x15 сохраняется, меняет экран и ROM."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            self.assertTrue((root / "gfx" / "metatiles.json").is_file())
            self.assertTrue((root / "gfx" / "map.json").is_file())
            self.assertEqual(len(proj.metatiles), 48)
            self.assertEqual(len(proj.map_meta), 15)
            self.assertEqual(len(proj.map_meta[0]), 16)
            before = build_project(root, preview=False).rom

            loaded = Project.load(root)
            mr, mc = 2, 5
            other = next(i for i in range(len(loaded.metatiles)) if i != loaded.map_meta[mr][mc])
            loaded.map_meta[mr][mc] = other
            loaded.apply_meta_map()
            mt = loaded.metatiles[other]
            self.assertEqual(loaded.screen_tiles[mr * 2][mc * 2], mt.tiles[0])
            self.assertEqual(loaded.screen_tiles[mr * 2 + 1][mc * 2 + 1], mt.tiles[3])
            self.assertEqual(loaded.screen_palettes[mr][mc], mt.palette)
            loaded.save()

            again = Project.load(root)
            self.assertEqual(again.map_meta[mr][mc], other)
            self.assertEqual(again.screen_tiles, loaded.screen_tiles)
            after = build_project(root, preview=False).rom
            self.assertNotEqual(before, after)

    def test_old_project_without_map_gets_metatiles(self):
        """Старый проект без map.json/metatiles.json сам раскладывает экран на метатайлы."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            (root / "gfx" / "metatiles.json").unlink()
            (root / "gfx" / "map.json").unlink()
            meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
            meta["files"].pop("metatiles", None)
            meta["files"].pop("map", None)
            (root / "project.json").write_text(json.dumps(meta), encoding="utf-8")
            old = Project.load(root)
            self.assertEqual(len(old.metatiles), 48)
            self.assertEqual(old.screen_tiles, proj.screen_tiles)
            old.apply_meta_map()
            self.assertEqual(old.screen_tiles, proj.screen_tiles)

    def test_errors(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaises(ProjectError):
                Project.load(root)                              # нет project.json
            (root / "project.json").write_text("{не json", encoding="utf-8")
            with self.assertRaises(ProjectError):
                Project.load(root)
            (root / "project.json").write_text(json.dumps({"name": "x", "files": {"tiles": "t.json", "sprites": "s.json", "screen": "sc.json"}}), encoding="utf-8")
            (root / "t.json").write_text(json.dumps({"tiles": [["short"]]}), encoding="utf-8")
            with self.assertRaises(ProjectError):
                Project.load(root)

    def test_too_many_tiles(self):
        proj = make_starter_project()
        proj.tiles = [bytes(16)] * 257
        with self.assertRaises(ProjectError):
            proj.to_assets()

    def test_safe_name(self):
        self.assertEqual(safe_name("Моя Игра 2!"), "moya_igra_2")
        self.assertEqual(safe_name("Hello World"), "hello_world")
        self.assertEqual(safe_name("???"), "game")


class TestSelftest(unittest.TestCase):
    def test_selftest_ok(self):
        from nesdevstation.selftest import run_selftest
        with tempfile.TemporaryDirectory() as td:
            ok, report = run_selftest(td)
            self.assertTrue(ok, report)
            self.assertIn("RESULT: OK", report)
            self.assertTrue((Path(td) / "selftest.txt").is_file())
            self.assertTrue((Path(td) / "demo" / "build" / "selftest.nes").is_file())


if __name__ == "__main__":
    unittest.main()
