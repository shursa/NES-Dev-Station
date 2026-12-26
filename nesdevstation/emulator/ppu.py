"""Эмулятор PPU 2C02 (упрощённый: снимок кадра на vblank, без мид-фрейм эффектов)."""

from __future__ import annotations

SCREEN_W = 256
SCREEN_H = 240
VBLANK_LINE = 241
PRERENDER_LINE = 262
DOTS_PER_LINE = 341


class PPU:
    def __init__(self, nes, mirroring: str = "vertical", chr_rom: bytes | None = None):
        self.nes = nes
        self.mirroring = mirroring
        self.ciram = bytearray(2048)       # 2 КБ видеопамяти nametable'ов
        self.palette = bytearray(32)       # палитра: 16 BG + 16 спрайтов
        self.oam = bytearray(256)          # спрайтовая память: 64 спрайта x 4 байта
        if chr_rom is None:
            self.chr = bytearray(8192)     # CHR-RAM
            self.chr_is_ram = True
        else:
            self.chr = bytearray(chr_rom)
            self.chr_is_ram = False

        # регистры
        self.ctrl = 0
        self.mask = 0
        self.status = 0                    # bit7 = флаг vblank
        self.oam_addr = 0
        self.v = 0                         # текущий адрес VRAM (15 бит)
        self.t = 0                         # временный адрес / scroll (15 бит)
        self.fine_x = 0
        self.w = 0                         # защёлка записи (первый/второй байт)
        self.read_buffer = 0

        # тайминг
        self.scanline = 0
        self.dot = 0
        self.frame = 0                     # счётчик кадров (инкремент на vblank)

    # ------------------------------------------------------------ адресация
    def _nt_index(self, addr: int) -> int:
        """Адрес в диапазоне $2000-$2FFF -> индекс в 2 КБ CIRAM с учётом зеркалирования."""
        a = addr & 0x0FFF
        table = (a >> 10) & 3
        off = a & 0x03FF
        if self.mirroring == "vertical":
            page = table & 1               # $2000/$2800 -> 0, $2400/$2C00 -> 1
        else:
            page = (table >> 1) & 1        # $2000/$2400 -> 0, $2800/$2C00 -> 1
        return page * 0x400 + off

    @staticmethod
    def _pal_index(addr: int) -> int:
        idx = addr & 0x1F
        if (idx & 0x13) == 0x10:           # $3F10/$14/$18/$1C зеркалят $3F00/$04/$08/$0C
            idx &= 0x0F
        return idx

    def mem_read(self, addr: int) -> int:
        addr &= 0x3FFF
        if addr < 0x2000:
            return self.chr[addr]
        if addr < 0x3F00:
            return self.ciram[self._nt_index(addr)]
        return self.palette[self._pal_index(addr)]

    # ----------------------------------------------------------- регистры CPU
    def read_reg(self, reg: int) -> int:
        if reg == 2:  # PPUSTATUS
            value = self.status & 0xE0
            self.status &= 0x7F            # чтение сбрасывает флаг vblank
            self.w = 0
            return value
        if reg == 4:  # OAMDATA
            return self.oam[self.oam_addr]
        if reg == 7:  # PPUDATA
            addr = self.v & 0x3FFF
            if addr >= 0x3F00:
                value = self.palette[self._pal_index(addr)]
                if self.mask & 0x01:
                    value &= 0x30
                # буфер заполняется «нижним» nametable под палитрой
                self.read_buffer = self.ciram[self._nt_index(addr - 0x1000)]
            else:
                value = self.read_buffer
                self.read_buffer = self.mem_read(addr)
            self._inc_v()
            return value
        return 0

    def write_reg(self, reg: int, val: int) -> None:
        val &= 0xFF
        if reg == 0:  # PPUCTRL
            self.ctrl = val
            self.t = (self.t & ~0x0C00) | ((val & 0x03) << 10)
        elif reg == 1:  # PPUMASK
            self.mask = val
        elif reg == 3:  # OAMADDR
            self.oam_addr = val
        elif reg == 4:  # OAMDATA
            self.oam[self.oam_addr] = val
            self.oam_addr = (self.oam_addr + 1) & 0xFF
        elif reg == 5:  # PPUSCROLL
            if self.w == 0:
                self.t = (self.t & ~0x001F) | (val >> 3)
                self.fine_x = val & 0x07
                self.w = 1
            else:
                self.t = (self.t & ~0x73E0) | ((val & 0x07) << 12) | ((val >> 3) << 5)
                self.w = 0
        elif reg == 6:  # PPUADDR
            if self.w == 0:
                self.t = (self.t & 0x00FF) | ((val & 0x3F) << 8)
                self.w = 1
            else:
                self.t = (self.t & 0xFF00) | val
                self.v = self.t
                self.w = 0
        elif reg == 7:  # PPUDATA
            addr = self.v & 0x3FFF
            if addr >= 0x3F00:
                self.palette[self._pal_index(addr)] = val & 0x3F
            elif addr < 0x2000:
                if self.chr_is_ram:
                    self.chr[addr] = val
            else:
                self.ciram[self._nt_index(addr)] = val
            self._inc_v()

    def _inc_v(self) -> None:
        self.v = (self.v + (32 if (self.ctrl & 0x04) else 1)) & 0x7FFF

    def oam_dma(self, page: int) -> None:
        """OAM DMA: копирует 256 байт со страницы page*$100 в OAM."""
        base = (page & 0xFF) << 8
        start = self.oam_addr
        for i in range(256):
            self.oam[(start + i) & 0xFF] = self.nes.read(base + i)

    # ---------------------------------------------------------------- тайминг
    def nmi_line(self) -> bool:
        return bool((self.status & 0x80) and (self.ctrl & 0x80))

    def step(self, cpu_cycles: int) -> None:
        self.dot += cpu_cycles * 3
        while self.dot >= DOTS_PER_LINE:
            self.dot -= DOTS_PER_LINE
            self.scanline += 1
            if self.scanline == VBLANK_LINE:
                self.status |= 0x80
                self.frame += 1
            elif self.scanline == PRERENDER_LINE:
                self.scanline = 0
                self.status &= 0x7F

    # ------------------------------------------------------------- отрисовка
    def render(self) -> list[int]:
        """Рисует кадр 256x240 по текущему состоянию PPU.

        Возвращает список индексов палитры NES (0..63), построчно сверху вниз.
        """
        grey = bool(self.mask & 0x01)
        backdrop = self.palette[0] & 0x3F
        if grey:
            backdrop &= 0x30
        show_bg = bool(self.mask & 0x08)
        show_spr = bool(self.mask & 0x10)
        frame = [backdrop] * (SCREEN_W * SCREEN_H)
        if not (show_bg or show_spr):
            return frame

        pal = self.palette
        chr_ = self.chr
        ciram = self.ciram
        bg_opaque = bytearray(SCREEN_W * SCREEN_H)

        # ---------------- фон ----------------
        if show_bg:
            bg_left = bool(self.mask & 0x02)
            bg_base = 0x1000 if (self.ctrl & 0x10) else 0x0000
            nt_h = (self.t >> 10) & 1
            nt_v = (self.t >> 11) & 1
            coarse_x = self.t & 0x1F
            coarse_y = (self.t >> 5) & 0x1F
            fine_y = (self.t >> 12) & 0x07
            fine_x = self.fine_x
            for y in range(SCREEN_H):
                py = coarse_y * 8 + fine_y + y
                vwrap = py // 240
                py_in = py - vwrap * 240
                ty = py_in >> 3
                pyy = py_in & 7
                vbit = nt_v ^ (vwrap & 1)
                row_base = y * SCREEN_W
                for x in range(SCREEN_W):
                    if x < 8 and not bg_left:
                        continue
                    px = coarse_x * 8 + fine_x + x
                    hbit = nt_h ^ ((px >> 8) & 1)
                    px_in = px & 0xFF
                    tx = px_in >> 3
                    tile = ciram[self._nt_index((vbit << 11) | (hbit << 10) | (ty << 5) | tx)]
                    attr = ciram[self._nt_index(
                        0x03C0 | (vbit << 11) | (hbit << 10) | ((ty >> 2) << 3) | (tx >> 2))]
                    shift = ((ty & 2) << 1) | (tx & 2)
                    p = (attr >> shift) & 3
                    paddr = bg_base + (tile << 4) + pyy
                    bit = 0x80 >> (px_in & 7)
                    lo = chr_[paddr]
                    hi = chr_[paddr + 8]
                    color = (1 if lo & bit else 0) | (2 if hi & bit else 0)
                    if color:
                        bg_opaque[row_base + x] = 1
                        idx = pal[(p << 2) | color] & 0x3F
                        if grey:
                            idx &= 0x30
                        frame[row_base + x] = idx

        # ---------------- спрайты ----------------
        if show_spr:
            spr_left = bool(self.mask & 0x04)
            spr_h = 16 if (self.ctrl & 0x20) else 8
            oam = self.oam
            for y in range(SCREEN_H):
                on_line: list[int] = []
                for i in range(64):
                    sy = oam[i * 4] + 1
                    if sy <= y < sy + spr_h:
                        on_line.append(i)
                        if len(on_line) == 8:
                            break
                if not on_line:
                    continue
                row_base = y * SCREEN_W
                claimed = [False] * SCREEN_W
                for i in on_line:
                    sy = oam[i * 4] + 1
                    tile = oam[i * 4 + 1]
                    attr = oam[i * 4 + 2]
                    sx = oam[i * 4 + 3]
                    row = y - sy
                    if attr & 0x80:
                        row = spr_h - 1 - row
                    if spr_h == 16:
                        table = 0x1000 if (tile & 1) else 0x0000
                        t = (tile & 0xFE) + (1 if row >= 8 else 0)
                        r = row & 7
                    else:
                        table = 0x1000 if (self.ctrl & 0x08) else 0x0000
                        t = tile
                        r = row
                    paddr = table + (t << 4) + r
                    lo = chr_[paddr]
                    hi = chr_[paddr + 8]
                    behind = bool(attr & 0x20)
                    hflip = bool(attr & 0x40)
                    sp = 16 + ((attr & 3) << 2)
                    for col in range(8):
                        x = sx + col
                        if x >= SCREEN_W:
                            break
                        if x < 8 and not spr_left:
                            continue
                        if claimed[x]:
                            continue
                        c = (7 - col) if hflip else col
                        bit = 0x80 >> c
                        color = (1 if lo & bit else 0) | (2 if hi & bit else 0)
                        if color == 0:
                            continue
                        claimed[x] = True       # первый непрозрачный спрайт выигрывает
                        if behind and bg_opaque[row_base + x]:
                            continue
                        idx = pal[sp | color] & 0x3F
                        if grey:
                            idx &= 0x30
                        frame[row_base + x] = idx
        return frame
