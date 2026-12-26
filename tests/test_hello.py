"""Интеграционный тест: сборка hello.nes и выполнение в мини-эмуляторе."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from nesdevstation.builder import PRG_SEGMENTS
from nesdevstation.emulator.nes import NES
from nesdevstation.palette import NES_PALETTE
from nesdevstation.project import build_project

ROOT = Path(__file__).resolve().parents[1]
HELLO_DIR = ROOT / "examples" / "hello"


def bbox_of_color(frame, color):
    xs, ys = [], []
    for i, c in enumerate(frame):
        if c == color:
            ys.append(i // 256)
            xs.append(i % 256)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


class TestHelloRom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        # пример examples/hello — обычный проект NES-Dev-Station (project.json + gfx + src)
        cls.result = build_project(HELLO_DIR, out_dir=cls.out, preview_frames=12)
        cls.rom = cls.result.rom

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    # ------------------------------------------------------------- ROM/файлы
    def test_files_created(self):
        self.assertTrue((self.out / "hello.nes").is_file())
        self.assertTrue((self.out / "preview.png").is_file())
        self.assertTrue((self.out / "assets.s").is_file())
        png = (self.out / "preview.png").read_bytes()
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(int.from_bytes(png[16:20], "big"), 256)
        self.assertEqual(int.from_bytes(png[20:24], "big"), 240)

    def test_ines_header(self):
        rom = self.rom
        self.assertEqual(len(rom), 16 + 32768)
        self.assertEqual(rom[:4], b"NES\x1a")
        self.assertEqual(rom[4], 2)        # 32 КБ PRG
        self.assertEqual(rom[5], 0)        # CHR-RAM
        self.assertEqual(rom[6], 0x01)     # mapper 0 + vertical mirroring
        self.assertEqual(rom[7], 0x00)

    def test_vectors_point_to_code(self):
        syms = self.result.symbols
        prg = self.rom[16:]
        for vec_addr, name in ((0x7FFA, "nmi"), (0x7FFC, "reset"), (0x7FFE, "irq")):
            value = prg[vec_addr] | (prg[vec_addr + 1] << 8)
            self.assertEqual(value, syms[name])
        code_start, code_size = PRG_SEGMENTS["CODE"]
        self.assertGreaterEqual(syms["reset"], code_start)
        self.assertLess(syms["reset"], code_start + code_size)
        self.assertIn("GameInit", syms)
        self.assertIn("GameUpdate", syms)

    # ------------------------------------------------------------- эмулятор
    def test_hello_screen(self):
        nes = NES(self.rom)
        frame = nes.run_frames(12)
        self.assertEqual(len(frame), 256 * 240)
        # фонт: тёмно-синий фон, белый текст, оранжевые кирпичи
        self.assertEqual(frame[24 * 256 + 100], 0x02)            # фон между строками
        self.assertEqual(frame[0], 0x0F)                         # шов кирпича в (0,0)
        counts = {c: frame.count(c) for c in set(frame)}
        self.assertGreater(counts.get(0x30, 0), 1000)            # белые пиксели текста
        self.assertGreater(counts.get(0x27, 0), 800)             # оранжевые кирпичи
        self.assertEqual(set(counts), {0x02, 0x30, 0x27, 0x0F, 0x28})  # + жёлтый смайлик
        # спрайт виден и находится под надписью SPRITE:
        bb = bbox_of_color(frame, 0x28)
        self.assertIsNotNone(bb)
        x0, y0, x1, y1 = bb
        self.assertGreaterEqual(x0, 110)
        self.assertLessEqual(x1, 150)
        self.assertGreater(y0, 144)
        self.assertLess(y1, 168)

    def test_sprite_moves_and_background_static(self):
        nes1 = NES(self.rom)
        f1 = nes1.run_frames(12)
        nes2 = NES(self.rom)
        f2 = nes2.run_frames(18)
        b1 = bbox_of_color(f1, 0x28)
        b2 = bbox_of_color(f2, 0x28)
        self.assertEqual(b2[0] - b1[0], 6)      # +1 пиксель за кадр
        self.assertEqual(b2[1], b1[1])
        # фон не изменился: вне полосы, где ездит спрайт, кадры совпадают
        y_lo, y_hi = b1[1] - 1, b1[3] + 1
        for y in range(240):
            if y_lo <= y <= y_hi:
                continue
            row = slice(y * 256, (y + 1) * 256)
            self.assertEqual(f1[row], f2[row], f"фон изменился в строке {y}")

    def test_chr_ram_uploaded(self):
        nes = NES(self.rom)
        nes.run_frames(12)
        self.assertTrue(nes.ppu.chr_is_ram)
        self.assertTrue(any(nes.ppu.chr[:4096]), "фоновая таблица шаблонов пуста")
        self.assertTrue(any(nes.ppu.chr[4096:]), "спрайтовая таблица шаблонов пуста")
        # палитра загружена; $3F10=$3F00 (аппаратное зеркало) -> цвет фона $02
        self.assertEqual(nes.ppu.palette[0], 0x02)
        self.assertEqual(nes.ppu.palette[1], 0x16)
        self.assertEqual(nes.ppu.palette[3], 0x30)
        # все спрайты, кроме нулевого, спрятаны (Y = $FE)
        self.assertEqual(nes.ppu.oam[4], 0xFE)
        self.assertEqual(nes.ppu.oam[0], 147)

    def test_rendering_params(self):
        nes = NES(self.rom)
        nes.run_frames(12)
        ppu = nes.ppu
        self.assertEqual(ppu.ctrl, 0x88)        # NMI + спрайты из $1000
        self.assertEqual(ppu.mask, 0x1E)        # BG+SPR+левый край
        self.assertEqual(ppu.t & 0x0C00, 0)     # nametable 0
        self.assertEqual(ppu.fine_x, 0)

    def test_palette_rgb_table(self):
        self.assertEqual(len(NES_PALETTE), 64)
        self.assertEqual(NES_PALETTE[0x0F], (0, 0, 0))
        self.assertEqual(NES_PALETTE[0x30], (0xFC, 0xFC, 0xFC))


if __name__ == "__main__":
    unittest.main()
