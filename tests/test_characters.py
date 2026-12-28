"""Тесты персонажей: кадры, автонарезка на тайлы, метаспрайты, таблицы и ROM."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from nesdevstation.characters import (
    Character,
    CharacterError,
    characters_from_json,
    characters_to_json,
    frame_from_rows,
    frame_metasprite,
    frame_to_rows,
    resize_frame,
    sync_tiles,
)
from nesdevstation.emulator.nes import NES
from nesdevstation.project import Project, ProjectError, build_project, create_starter_project


def rows_with_dot(width: int, height: int, x: int, y: int, color: int = 1) -> list[list[int]]:
    """Кадр width×height с одной точкой цвета color в (x, y)."""
    frame = [[0] * width for _ in range(height)]
    frame[y][x] = color
    return frame


def blank_rows_ch(w: int, h: int) -> list[list[int]]:
    return [[0] * w for _ in range(h)]


class TestFrames(unittest.TestCase):
    def test_rows_roundtrip(self):
        frame = [
            [0, 1, 2, 3],
            [3, 2, 1, 0],
        ]
        rows = frame_to_rows(frame)
        self.assertEqual(rows, [".123", "321."])
        self.assertEqual(frame_from_rows(rows, 4, 2), frame)

    def test_rows_errors(self):
        with self.assertRaises(ValueError):
            frame_from_rows([".123"], 4, 2)             # мало строк
        with self.assertRaises(ValueError):
            frame_from_rows([".12", ".12"], 4, 2)       # не та длина строки
        with self.assertRaises(ValueError):
            frame_from_rows(["12x4", "...."], 4, 2)     # неизвестный символ

    def test_resize_crop_and_pad(self):
        frame = rows_with_dot(16, 16, 3, 4, 2)
        big = resize_frame(frame, 32, 32)
        self.assertEqual(len(big), 32)
        self.assertTrue(all(len(r) == 32 for r in big))
        self.assertEqual(big[4][3], 2)
        self.assertEqual(big[31][31], 0)
        small = resize_frame(frame, 16, 24)
        self.assertEqual(len(small), 24)
        self.assertEqual(small[4][3], 2)
        cropped = resize_frame(big, 8, 8)               # размеры не из списка — функция просто обрезает
        self.assertEqual(len(cropped), 8)

    def test_character_json_roundtrip(self):
        ch = Character(name="Герой", width=16, height=24, palette=3,
                       frames=[rows_with_dot(16, 24, 5, 6, 2), blank_rows_ch(16, 24)])
        data = characters_to_json([ch], owned=[0, 1, 2])
        self.assertEqual(data["owned_tiles"], [0, 1, 2])
        self.assertEqual(data["characters"][0]["size"], [16, 24])
        self.assertEqual(data["characters"][0]["palette"], 3)
        self.assertEqual(data["characters"][0]["frames"][0][6][5], "2")
        chars, owned = characters_from_json(data)
        self.assertEqual(owned, [0, 1, 2])
        self.assertEqual(len(chars), 1)
        self.assertEqual((chars[0].name, chars[0].width, chars[0].height, chars[0].palette),
                         ("Герой", 16, 24, 3))
        self.assertEqual(chars[0].frames, ch.frames)

    def test_character_json_errors(self):
        with self.assertRaises(ValueError):
            characters_from_json([])
        with self.assertRaises(ValueError):
            characters_from_json({"characters": [{"size": [8, 8], "frames": []}]})
        with self.assertRaises(ValueError):
            characters_from_json({"characters": [{"size": [16, 16], "frames": []}]})
        with self.assertRaises(ValueError):
            characters_from_json({"characters": [{"size": [16, 16], "frames": [[".123"]]}]})
        with self.assertRaises(ValueError):
            characters_from_json({"characters": [], "owned_tiles": "нет"})


class TestSyncTiles(unittest.TestCase):
    def test_slicing_and_dedup(self):
        # 16×16: рисуем только в левой верхней клетке 8×8, остальные клетки пустые
        frame = rows_with_dot(16, 16, 1, 1, 1)
        ch = Character(name="a", width=16, height=16, frames=[frame])
        sprites, owned, tile_map = sync_tiles([], [], [ch], max_tiles=256)
        # 1 непустой уникальный тайл + общий пустой
        self.assertEqual(len(sprites), 2)
        self.assertEqual(owned, [0, 1])
        self.assertEqual(len(tile_map), 2)
        blank = bytes(16)
        self.assertIn(blank, tile_map)

        # второй кадр повторяет клетку — новых тайлов не нужно
        ch.frames.append([list(r) for r in frame])
        sprites2, owned2, _ = sync_tiles(sprites, owned, [ch], max_tiles=256)
        self.assertEqual(sprites2, sprites)
        self.assertEqual(owned2, owned)
        # второй персонаж с тем же рисунком тоже не добавляет тайлов
        ch2 = Character(name="b", width=16, height=16, frames=[frame])
        sprites3, owned3, _ = sync_tiles(sprites2, owned2, [ch, ch2], max_tiles=256)
        self.assertEqual(sprites3, sprites)
        self.assertEqual(owned3, owned)
        # исходный список не мутирован
        self.assertEqual(len(sprites), 2)

    def test_manual_tiles_stay_and_are_reused(self):
        from nesdevstation.assets import pixels_to_tile
        manual = bytes([0xAA]) * 16
        manual2 = bytes([0x55]) * 16
        frame = rows_with_dot(16, 16, 0, 0, 1)
        tile_data = pixels_to_tile([frame[y][:8] for y in range(8)])
        sprites, owned, tile_map = sync_tiles([manual, tile_data, manual2], [],
                                              [Character(name="a", frames=[frame])], max_tiles=256)
        # ручные тайлы не трогаем; персонаж использует готовый тайл 1, а пустой
        # тайл добавляется в конец и становится тайлом пула
        self.assertEqual(sprites[:3], [manual, tile_data, manual2])
        self.assertEqual(tile_map[tile_data], 1)
        self.assertEqual(len(sprites), 4)
        self.assertEqual(owned, [3])

    def test_free_slots_reused_then_trimmed(self):
        a = rows_with_dot(16, 16, 0, 0, 1)               # рисунок A в клетке (0,0)
        b = rows_with_dot(16, 16, 8, 0, 2)               # рисунок B в клетке (1,0)
        c = rows_with_dot(16, 16, 0, 8, 3)               # рисунок C в клетке (0,1)
        ch = Character(name="a", frames=[a, b])
        sprites, owned, tmap = sync_tiles([], [], [ch], max_tiles=256)
        self.assertEqual(owned, [0, 1, 2])               # A, B, пустой
        self.assertEqual(len(sprites), 3)
        slot_a = tmap[sprites[0]]
        data_a = sprites[0]

        # убрали кадр B: его слот освобождён, но остаётся в пуле (нули)
        ch.frames = [a]
        sprites, owned, _ = sync_tiles(sprites, owned, [ch], max_tiles=256)
        self.assertEqual(owned, [0, 1, 2])
        self.assertEqual(sprites.count(bytes(16)), 2)
        # повторная синхронизация подчищает хвостовой лишний слот
        sprites, owned, _ = sync_tiles(sprites, owned, [ch], max_tiles=256)
        self.assertEqual(owned, [0, 1])
        self.assertEqual(len(sprites), 2)

        # новый рисунок C переиспользует освободившийся слот, таблица не растёт
        ch.frames = [c]
        sprites, owned, tmap = sync_tiles(sprites, owned, [ch], max_tiles=256)
        self.assertEqual(owned, [0, 1])
        self.assertEqual(len(sprites), 2)
        self.assertEqual(len(set(sprites)), 2)
        self.assertEqual(tmap[bytes(16)], 1)             # пустой остался в своём слоте
        self.assertNotEqual(sprites[0], data_a)          # а слот 0 занял новый рисунок
        self.assertEqual(tmap[sprites[0]], slot_a)

    def test_no_characters(self):
        sprites, owned, tile_map = sync_tiles([bytes([1] * 16)], [], [], max_tiles=256)
        self.assertEqual(sprites, [bytes([1] * 16)])
        self.assertEqual(owned, [])
        self.assertEqual(tile_map, {})

    def test_limit_error(self):
        frames = [rows_with_dot(16, 16, i, 0, 1) for i in range(3)]   # 3 уникальных тайла
        ch = Character(name="a", frames=frames)
        with self.assertRaises(CharacterError) as cm:
            sync_tiles([], [], [ch], max_tiles=3)        # 3 рисунка + пустой = 4 > 3
        self.assertIn("Не хватает спрайтовых тайлов", str(cm.exception))

    def test_invalid_size(self):
        ch = Character(name="a", width=8, height=8, frames=[blank_rows_ch(8, 8)])
        with self.assertRaises(CharacterError):
            sync_tiles([], [], [ch])

    def test_metasprite_entries(self):
        frame = rows_with_dot(16, 24, 0, 0, 1)
        ch = Character(name="a", width=16, height=24, frames=[frame])
        _, _, tile_map = sync_tiles([], [], [ch], max_tiles=256)
        entries = frame_metasprite(frame, 2, tile_map)
        self.assertEqual(len(entries), 6)                # 2×3 клетки 8×8
        self.assertEqual(entries[0], (0, tile_map[next(k for k in tile_map if k != bytes(16))], 2, 0))
        self.assertEqual([(e[0], e[3]) for e in entries],
                         [(0, 0), (0, 8), (8, 0), (8, 8), (16, 0), (16, 8)])
        self.assertTrue(all(e[2] == 2 for e in entries))
        blank_tile = tile_map[bytes(16)]
        self.assertTrue(all(e[1] == blank_tile for e in entries[1:]))  # пустые клетки -> пустой тайл


class TestCharactersProject(unittest.TestCase):
    def test_starter_has_hero(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            self.assertEqual(len(proj.characters), 1)
            hero = proj.characters[0]
            self.assertEqual((hero.width, hero.height, hero.palette), (16, 16, 1))
            self.assertEqual(len(hero.frames), 2)
            self.assertNotEqual(hero.frames[0], hero.frames[1])
            self.assertEqual(len(proj.sprites), 7)        # 6 уникальных клеток + пустой
            self.assertEqual(proj.character_tiles, list(range(7)))
            self.assertTrue((root / "gfx" / "characters.json").is_file())
            meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["files"]["characters"], "gfx/characters.json")
            char_json = json.loads((root / "gfx" / "characters.json").read_text(encoding="utf-8"))
            self.assertEqual(char_json["characters"][0]["size"], [16, 16])
            self.assertEqual(len(char_json["characters"][0]["frames"]), 2)
            self.assertEqual(set("".join(char_json["characters"][0]["frames"][0])), set(".123"))
            loaded = Project.load(root)
            self.assertEqual(len(loaded.characters), 1)
            self.assertEqual(loaded.characters[0].frames, hero.frames)
            self.assertEqual(loaded.character_meta, proj.character_meta)
            self.assertEqual(loaded.sprites, proj.sprites)

    def test_edit_character_changes_rom(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            rom1 = build_project(root, preview=False).rom
            # красим клетку (10, 10) в цвет 3 -> меняется нижний правый тайл кадра 0
            proj.characters[0].frames[0][10][10] = 3
            proj.save()
            rom2 = build_project(root, preview=False).rom
            self.assertNotEqual(rom1, rom2)
            nes = NES(rom2)
            frame = nes.run_frames(12, render_last=True)
            # спрайт персонажа сдвинут на 3 пикселя (кадр 12), X = 123; (10,10) -> (133, 158)
            self.assertEqual(frame[158 * 256 + 133], 0x28)

    def test_character_palette_used(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            proj.characters[0].palette = 2
            proj.palette_spr[2][1] = 0x2A
            proj.save()
            res = build_project(root, preview=False)
            nes = NES(res.rom)
            frame = nes.run_frames(12, render_last=True)
            # спрайты героя теперь с атрибутом палитры 2 -> цвет 1 = $2A
            self.assertEqual(nes.ppu.oam[2], 2)
            self.assertIn(0x2A, frame)
            self.assertNotIn(0x16, frame)                # старого красного (палитра 1) больше нет

    def test_resize_and_scan(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            # 16×24 -> 6 спрайтов, 32×32 -> 16 спрайтов
            proj.characters[0].width, proj.characters[0].height = 16, 24
            from nesdevstation.characters import resize_frame
            proj.characters[0].frames = [resize_frame(f, 16, 24) for f in proj.characters[0].frames]
            proj.sync_character_tiles()
            self.assertEqual([len(f) for f in proj.character_meta[0]], [6, 6])
            proj.characters[0].width, proj.characters[0].height = 32, 32
            proj.characters[0].frames = [resize_frame(f, 32, 32) for f in proj.characters[0].frames]
            proj.sync_character_tiles()
            self.assertEqual([len(f) for f in proj.character_meta[0]], [16, 16])
            proj.save()

    def test_save_removes_characters_json_when_empty(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            self.assertTrue((root / "gfx" / "characters.json").is_file())
            proj.characters = []
            proj.save()
            self.assertFalse((root / "gfx" / "characters.json").exists())
            meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
            self.assertNotIn("characters", meta["files"])
            loaded = Project.load(root)
            self.assertEqual(loaded.characters, [])
            self.assertEqual(loaded.character_tiles, [])
            self.assertEqual(loaded.sprites, [])
            # проект без персонажей всё равно собирается и запускается
            res = build_project(root, preview=False)
            NES(res.rom).run_frames(12, render_last=True)

    def test_bad_characters_json_is_project_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            create_starter_project(root, title="Demo", name="demo")
            (root / "gfx" / "characters.json").write_text(
                json.dumps({"characters": [{"name": "x", "size": [8, 8], "frames": []}]}),
                encoding="utf-8")
            with self.assertRaises(ProjectError) as cm:
                Project.load(root)
            self.assertIn("characters.json", str(cm.exception))

    def test_old_project_without_characters_loads(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "demo"
            proj = create_starter_project(root, title="Demo", name="demo")
            (root / "gfx" / "characters.json").unlink()
            meta = json.loads((root / "project.json").read_text(encoding="utf-8"))
            meta["files"].pop("characters", None)
            (root / "project.json").write_text(json.dumps(meta), encoding="utf-8")
            old = Project.load(root)
            self.assertEqual(old.characters, [])
            res = build_project(root, preview=False)
            nes = NES(res.rom)
            frame = nes.run_frames(12, render_last=True)
            self.assertEqual(nes.ppu.oam[0], 0xFE)       # спрайтов нет, все спрятаны
            self.assertNotIn(0x28, frame)


class TestCharactersRom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls._tmp.name) / "demo"
        cls.proj = create_starter_project(cls.root, title="Hero", name="hero")
        cls.result = build_project(cls.root, preview=False)
        cls.symbols = cls.result.symbols

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_asm_tables(self):
        syms = self.symbols
        self.assertEqual(syms["CharCount"], 1)
        self.assertIn("CharTable", syms)
        self.assertIn("Char_hero", syms)
        self.assertIn("Char_hero_0", syms)
        self.assertIn("Char_hero_1", syms)
        self.assertIn("draw_character", syms)
        self.assertIn("draw_metasprite", syms)
        self.assertTrue((self.root / "build" / "assets.s").is_file())
        assets = (self.root / "build" / "assets.s").read_text(encoding="utf-8")
        self.assertIn("CharCount = 1", assets)
        self.assertIn(".byte 4", assets)                 # в кадре 16×16 четыре спрайта

    def test_emulator_draws_16x16_hero(self):
        nes = NES(self.result.rom)
        frame = nes.run_frames(12, render_last=True)
        oam = nes.ppu.oam
        # 4 спрайта героя: 2×2 клетки, палитра 1, подряд с нулевого слота
        self.assertEqual(list(oam[:4]), [147, 0, 1, 123])
        self.assertEqual(list(oam[4:8]), [147, 1, 1, 131])
        self.assertEqual(list(oam[8:12]), [155, 2, 1, 123])
        self.assertEqual(list(oam[12:16]), [155, 3, 1, 131])
        self.assertEqual(oam[16], 0xFE)                  # остальные спрайты спрятаны
        # палитра 1 в PPU: цвет 0 прозрачный (0), далее $16, $30, $28
        self.assertEqual(list(nes.ppu.palette[20:24]), [0, 0x16, 0x30, 0x28])
        # на экране есть все 4 цвета героя
        ys = [i for i, c in enumerate(frame) if c == 0x28]
        xs = [i % 256 for i in ys]
        yy = [i // 256 for i in ys]
        self.assertEqual((min(xs), min(yy), max(xs), max(yy)), (126, 152, 135, 158))
        self.assertTrue(any(c == 0x16 for c in frame))  # красная кепка/одежда
        self.assertTrue(any(c == 0x30 for c in frame))  # белые глаза

    def test_emulator_animation_frames(self):
        nes1 = NES(self.result.rom)
        nes1.run_frames(12)
        tiles1 = list(nes1.ppu.oam[1:16:4])
        nes2 = NES(self.result.rom)
        nes2.run_frames(18)
        tiles2 = list(nes2.ppu.oam[1:16:4])
        # кадр 0: [0,1,2,3], кадр 1: [0,1,4,5] — ноги другие, верх тот же
        self.assertEqual(tiles1, [0, 1, 2, 3])
        self.assertEqual(tiles2, [0, 1, 4, 5])
        self.assertEqual(nes2.ppu.oam[3] - nes1.ppu.oam[3], 6)

    def test_frame_wrap(self):
        """draw_character берёт кадр по модулю: кадр 5 при двух кадрах — это кадр 1."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "wrap"
            proj = create_starter_project(root, title="Wrap", name="wrap")
            main = (root / "src" / "main.s").read_text(encoding="utf-8")
            old = "    lda frame_count     ; каждые 8 кадров — следующий кадр анимации\n    lsr a\n    lsr a\n    lsr a\n"
            self.assertIn(old, main)
            main = main.replace(old, "    lda #$05            ; всегда просим кадр 5 (по модулю 2 = 1)\n")
            (root / "src" / "main.s").write_text(main, encoding="utf-8")
            res = build_project(root, preview=False)
            nes = NES(res.rom)
            nes.run_frames(12)
            self.assertEqual(list(nes.ppu.oam[1:16:4]), [0, 1, 4, 5])
            # метка кадра в ROM начинается с числа спрайтов (.byte 4)
            addr = res.symbols["Char_hero_1"]
            self.assertEqual(res.rom[16 + addr - 0x8000], 4)

    def test_32x32_character_draws_16_sprites(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "big"
            proj = create_starter_project(root, title="Big", name="big")
            ch = proj.characters[0]
            from nesdevstation.characters import resize_frame
            ch.width, ch.height = 32, 32
            ch.frames = [resize_frame(f, 32, 32) for f in ch.frames]
            proj.save()
            res = build_project(root, preview=False)
            nes = NES(res.rom)
            nes.run_frames(12)
            oam = nes.ppu.oam
            for k in range(16):
                y = oam[k * 4]
                x = oam[k * 4 + 3]
                self.assertEqual(y, 147 + (k // 4) * 8, f"спрайт {k}: Y")
                self.assertEqual(x, 123 + (k % 4) * 8, f"спрайт {k}: X")
            self.assertEqual(oam[16 * 4], 0xFE)          # 17-й слот пуст


if __name__ == "__main__":
    unittest.main()
