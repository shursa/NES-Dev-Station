"""Тесты графических примитивов и сборки картриджа."""

from __future__ import annotations

import unittest

from nesdevstation.assets import (
    BG_CHR_SIZE, NAMETABLE_SIZE, PALETTE_SIZE, SPR_CHR_SIZE,
    Nametable, TileSet, palette_bytes, tile_from_rows, tile_to_rows,
)
from nesdevstation.cart import CartConfig, build_ines
from nesdevstation.font import FONT


class TestFont(unittest.TestCase):
    def test_all_glyphs_8x8(self):
        for ch, rows in FONT.items():
            self.assertEqual(len(rows), 8, f"глиф {ch!r}: строк != 8")
            for r in rows:
                self.assertEqual(len(r), 8, f"глиф {ch!r}: ширина != 8")

    def test_required_chars_present(self):
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,:!-+?()/":
            self.assertIn(ch, FONT)


class TestTiles(unittest.TestCase):
    def test_roundtrip(self):
        rows = [
            "........",
            "..####..",
            ".######.",
            "##1##2##",
            "##3##1##",
            ".######.",
            "..####..",
            "........",
        ]
        data = tile_from_rows(rows)
        self.assertEqual(len(data), 16)
        self.assertEqual(tile_to_rows(data), [r.replace("#", "3") for r in rows])

    def test_planar_encoding(self):
        # один пиксель (0,0) цвета 1 -> младшая плоскость, старший бит
        data = tile_from_rows([
            "1.......", "........", "........", "........",
            "........", "........", "........", "........",
        ])
        self.assertEqual(data[0], 0x80)
        self.assertEqual(data[8], 0x00)
        # пиксель цвета 2 -> только старшая плоскость
        data2 = tile_from_rows([
            "2.......", "........", "........", "........",
            "........", "........", "........", "........",
        ])
        self.assertEqual(data2[0], 0x00)
        self.assertEqual(data2[8], 0x80)
        # пиксель цвета 3 -> обе плоскости
        data3 = tile_from_rows([
            "3.......", "........", "........", "........",
            "........", "........", "........", "........",
        ])
        self.assertEqual(data3[0], 0x80)
        self.assertEqual(data3[8], 0x80)

    def test_bad_size(self):
        with self.assertRaises(ValueError):
            tile_from_rows(["........"] * 7)

    def test_tileset_dedup_and_chr(self):
        ts = TileSet()                    # тайл 0 — пустой
        a = ts.add_char("A")
        b = ts.add_char("A")
        c = ts.add_char("B")
        self.assertEqual((a, b, c), (1, 1, 2))
        self.assertEqual(len(ts.tiles), 3)
        chr_data = ts.to_chr(BG_CHR_SIZE)
        self.assertEqual(len(chr_data), BG_CHR_SIZE)
        self.assertEqual(chr_data[16:32], ts.tiles[1])

    def test_tileset_overflow(self):
        ts = TileSet(blank_first=False)
        for i in range(256):
            ts.add_tile(bytes([i & 0xFF]) * 16)
        with self.assertRaises(ValueError):
            ts.add_tile(bytes(range(16)))     # уникальный 257-й тайл

    def test_sprite_tileset_without_blank(self):
        ts = TileSet(blank_first=False)
        self.assertEqual(ts.add_rows(FONT["A"]), 0)
        self.assertEqual(len(ts.to_chr(SPR_CHR_SIZE)), SPR_CHR_SIZE)


class TestNametable(unittest.TestCase):
    def test_put_and_bounds(self):
        nt = Nametable()
        nt.put(0, 0, 5)
        nt.put(31, 29, 7)
        nt.put(32, 0, 9)      # вне экрана — игнорируется
        nt.put(-1, 0, 9)
        data = nt.to_bytes()
        self.assertEqual(len(data), NAMETABLE_SIZE)
        self.assertEqual(data[0], 5)
        self.assertEqual(data[29 * 32 + 31], 7)
        self.assertEqual(sum(1 for b in data[:960] if b), 2)

    def test_fill_row_and_text(self):
        nt = Nametable()
        nt.fill_row(3, 4)
        nt.put_text(30, 5, [1, 2, 3, 4])   # выходит за границу строки
        data = nt.to_bytes()
        self.assertEqual(list(data[3 * 32:4 * 32]), [4] * 32)
        self.assertEqual(list(data[5 * 32 + 30:5 * 32 + 32]), [1, 2])
        self.assertEqual(data[6 * 32], 0)

    def test_attributes(self):
        nt = Nametable()
        for row in (0, 2, 4, 28):
            for col in (0, 2, 4, 6, 30):
                for pal in range(4):
                    nt.set_palette(col, row, pal)
                    self.assertEqual(nt.get_palette(col, row), pal)
        # все 4 квадранта одного атрибутного байта независимы
        nt2 = Nametable()
        nt2.set_palette(0, 0, 1)   # левый верхний (тайлы 0-1 x 0-1) -> биты 0-1
        nt2.set_palette(2, 0, 2)   # правый верхний (тайлы 2-3 x 0-1) -> биты 2-3
        nt2.set_palette(0, 2, 3)   # левый нижний (тайлы 0-1 x 2-3) -> биты 4-5
        nt2.set_palette(2, 2, 1)   # правый нижний (тайлы 2-3 x 2-3) -> биты 6-7
        self.assertEqual(nt2.data[0x3C0], 1 | (2 << 2) | (3 << 4) | (1 << 6))
        self.assertEqual(nt2.get_palette(2, 0), 2)
        self.assertEqual(nt2.get_palette(0, 2), 3)
        self.assertEqual(nt2.get_palette(2, 2), 1)
        self.assertEqual(nt2.get_palette(4, 0), 0)   # следующий атрибутный байт не тронут
        with self.assertRaises(ValueError):
            nt2.set_palette(1, 0, 1)


class TestPaletteAndCart(unittest.TestCase):
    def test_palette_layout_and_mirror(self):
        bg = [[0x02, 0x30, 0x16, 0x2A], [0x0F, 0x27, 0x0F, 0x30],
              [0, 1, 2, 3], [4, 5, 6, 7]]
        spr = [[0x0F, 0x28, 0x0F, 0x30], [8, 9, 10, 11], [12, 13, 14, 15], [16, 17, 18, 19]]
        data = palette_bytes(bg, spr)
        self.assertEqual(len(data), PALETTE_SIZE)
        self.assertEqual(list(data[0:4]), bg[0])
        self.assertEqual(list(data[16:20]), [0x02, 0x28, 0x0F, 0x30])  # $3F10 <- $3F00
        self.assertEqual(list(data[20:24]), spr[1])

    def test_cart_header(self):
        prg = bytes(32768)
        rom_v = build_ines(prg, CartConfig(mirroring="vertical"))
        self.assertEqual(rom_v[:4], b"NES\x1a")
        self.assertEqual(len(rom_v), 16 + 32768)
        self.assertEqual(rom_v[4], 2)        # PRG-банков
        self.assertEqual(rom_v[5], 0)        # CHR-RAM
        self.assertEqual(rom_v[6], 0x01)     # mapper 0 (старшая тетрада 0), vertical mirroring
        self.assertEqual(rom_v[7], 0x00)
        rom_h = build_ines(prg, CartConfig(mirroring="horizontal"))
        self.assertEqual(rom_h[6], 0x00)

    def test_cart_validation(self):
        with self.assertRaises(ValueError):
            build_ines(bytes(100), CartConfig())
        with self.assertRaises(ValueError):
            build_ines(bytes(32768), CartConfig(chr_banks=1))
        with self.assertRaises(ValueError):
            build_ines(bytes(32768), CartConfig(mirroring="diagonal"))
        rom = build_ines(bytes(16384), CartConfig(prg_banks=1, chr_banks=1), chr_data=bytes(8192))
        self.assertEqual(len(rom), 16 + 16384 + 8192)


if __name__ == "__main__":
    unittest.main()
