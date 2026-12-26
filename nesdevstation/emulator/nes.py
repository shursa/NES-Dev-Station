"""NES-система: iNES ROM + шина + CPU + PPU + простой контроллер."""

from __future__ import annotations

from .cpu import CPU
from .ppu import PPU

# Биты кнопок в маске контроллера (порядок сдвигов как в железе: A первым)
BTN_A = 0x01
BTN_B = 0x02
BTN_SELECT = 0x04
BTN_START = 0x08
BTN_UP = 0x10
BTN_DOWN = 0x20
BTN_LEFT = 0x40
BTN_RIGHT = 0x80


class NES:
    def __init__(self, rom: bytes):
        if len(rom) < 16 or rom[:4] != b"NES\x1a":
            raise ValueError("файл не является iNES ROM")
        flags6 = rom[6]
        flags7 = rom[7]
        prg_banks = rom[4]
        chr_banks = rom[5]
        self.mapper = (flags6 >> 4) | (flags7 & 0xF0)
        if self.mapper != 0:
            raise NotImplementedError("мини-эмулятор поддерживает только mapper 0 (NROM)")
        self.mirroring = "vertical" if (flags6 & 0x01) else "horizontal"
        self.four_screen = bool(flags6 & 0x08)

        off = 16 + (512 if flags6 & 0x04 else 0)
        self.prg = bytes(rom[off:off + prg_banks * 16384])
        off += prg_banks * 16384
        if len(self.prg) != prg_banks * 16384:
            raise ValueError("ROM обрезан: не хватает PRG")
        chr_data = bytes(rom[off:off + chr_banks * 8192]) if chr_banks else b""
        if chr_banks and len(chr_data) != chr_banks * 8192:
            raise ValueError("ROM обрезан: не хватает CHR")

        self.ram = bytearray(2048)
        self.ppu = PPU(self, self.mirroring, chr_data if chr_banks else None)
        self.cpu = CPU(self)
        self._dma_cycles = 0

        # контроллер 1 (стандартный, 8 кнопок)
        self.joy1 = 0
        self._joy_shift = 0
        self._strobe = False

    # -------------------------------------------------------------------- шина
    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        if addr < 0x2000:
            return self.ram[addr & 0x07FF]
        if addr < 0x4000:
            return self.ppu.read_reg(addr & 7)
        if addr == 0x4016:
            v = self._joy_shift & 1
            self._joy_shift = (self._joy_shift >> 1) | 0x80
            return v
        if addr == 0x4017:
            return 0x40
        if addr >= 0x8000:
            if len(self.prg) == 16384:       # NROM-128: банк отзеркален
                return self.prg[addr & 0x3FFF]
            return self.prg[(addr - 0x8000) % len(self.prg)]
        return 0

    def write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        value &= 0xFF
        if addr < 0x2000:
            self.ram[addr & 0x07FF] = value
        elif addr < 0x4000:
            self.ppu.write_reg(addr & 7, value)
        elif addr == 0x4014:
            self.ppu.oam_dma(value)
            self._dma_cycles += 513
        elif addr == 0x4016:
            if value & 1:
                self._joy_shift = self.joy1
                self._strobe = True
            elif self._strobe:
                self._joy_shift = self.joy1
                self._strobe = False

    def set_buttons(self, mask: int) -> None:
        self.joy1 = mask & 0xFF

    # ------------------------------------------------------------------ запуск
    def step(self) -> int:
        self.cpu.nmi_line = self.ppu.nmi_line()
        cycles = self.cpu.step() + self._dma_cycles
        self._dma_cycles = 0
        self.ppu.step(cycles)
        return cycles

    def run_frame(self, max_instructions: int = 4_000_000, render: bool = False):
        """Выполняет инструкции до следующего vblank. Возвращает кадр, если render=True."""
        start = self.ppu.frame
        count = 0
        while self.ppu.frame == start:
            self.step()
            count += 1
            if count > max_instructions:
                raise RuntimeError("процессор не дошёл до vblank (похоже на зацикливание)")
        return self.ppu.render() if render else None

    def run_frames(self, n: int, render_last: bool = True):
        """Прокручивает n кадров; для последнего (при render_last) возвращает картинку."""
        frame = None
        for i in range(n):
            frame = self.run_frame(render=render_last and i == n - 1)
        return frame
