"""Эмулятор CPU 6502 (Ricoh 2A03: без десятичной арифметики) для превью и тестов.

Реализованы все официальные опкоды. Такты считаются по таблице из asm6502.OPC,
с штрафами за пересечение страницы и переходы ветвлений.
"""

from __future__ import annotations

from ..asm6502 import BY_CODE

FLAG_C = 0x01
FLAG_Z = 0x02
FLAG_I = 0x04
FLAG_D = 0x08
FLAG_B = 0x10
FLAG_U = 0x20
FLAG_V = 0x40
FLAG_N = 0x80

_READ_OPS = frozenset({"lda", "ldx", "ldy", "adc", "sbc", "and", "ora", "eor",
                       "cmp", "cpx", "cpy", "bit"})
_STORE_OPS = frozenset({"sta", "stx", "sty"})
_RMW_OPS = frozenset({"asl", "lsr", "rol", "ror", "inc", "dec"})
_MEM_MODES = frozenset({"zp", "zpx", "zpy", "abs", "absx", "absy", "indx", "indy", "ind"})


class CPU:
    def __init__(self, bus):
        self.bus = bus
        self.a = self.x = self.y = 0
        self.sp = 0xFD
        self.p = FLAG_U | FLAG_I
        self.pc = 0
        self.nmi_line = False   # уровень NMI от PPU (фронт 0->1 вызывает прерывание)
        self._prev_nmi = False
        self.reset()

    # ------------------------------------------------------------------ шина
    def read(self, addr: int) -> int:
        return self.bus.read(addr & 0xFFFF)

    def write(self, addr: int, value: int) -> None:
        self.bus.write(addr & 0xFFFF, value & 0xFF)

    def read16(self, addr: int) -> int:
        return self.read(addr) | (self.read((addr + 1) & 0xFFFF) << 8)

    def read16_zp(self, addr: int) -> int:
        """Косвенное чтение из zero page с заворачиванием внутри страницы $00."""
        lo = self.read(addr & 0xFF)
        hi = self.read((addr + 1) & 0xFF)
        return lo | (hi << 8)

    def push(self, value: int) -> None:
        self.write(0x100 + self.sp, value)
        self.sp = (self.sp - 1) & 0xFF

    def pop(self) -> int:
        self.sp = (self.sp + 1) & 0xFF
        return self.read(0x100 + self.sp)

    def reset(self) -> None:
        self.a = self.x = self.y = 0
        self.sp = 0xFD
        self.p = FLAG_U | FLAG_I
        self.pc = self.read16(0xFFFC)
        self._prev_nmi = False

    # ------------------------------------------------------------- вспомогательное
    def _fetch8(self) -> int:
        v = self.read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF
        return v

    def _fetch16(self) -> int:
        lo = self._fetch8()
        hi = self._fetch8()
        return lo | (hi << 8)

    def _nz(self, value: int) -> None:
        self.p = (self.p & ~(FLAG_N | FLAG_Z)) | (value & FLAG_N) | (FLAG_Z if (value & 0xFF) == 0 else 0)

    def _ea(self, mode: str) -> tuple[int, bool]:
        if mode == "zp":
            return self._fetch8(), False
        if mode == "zpx":
            return (self._fetch8() + self.x) & 0xFF, False
        if mode == "zpy":
            return (self._fetch8() + self.y) & 0xFF, False
        if mode == "abs":
            return self._fetch16(), False
        if mode == "absx":
            base = self._fetch16()
            addr = (base + self.x) & 0xFFFF
            return addr, (base & 0xFF00) != (addr & 0xFF00)
        if mode == "absy":
            base = self._fetch16()
            addr = (base + self.y) & 0xFFFF
            return addr, (base & 0xFF00) != (addr & 0xFF00)
        if mode == "indx":
            ptr = (self._fetch8() + self.x) & 0xFF
            return self.read16_zp(ptr), False
        if mode == "indy":
            base = self.read16_zp(self._fetch8())
            addr = (base + self.y) & 0xFFFF
            return addr, (base & 0xFF00) != (addr & 0xFF00)
        if mode == "ind":
            # Классический баг NMOS 6502: указатель не переносится через границу страницы
            ptr = self._fetch16()
            lo = self.read(ptr)
            hi = self.read((ptr & 0xFF00) | ((ptr + 1) & 0xFF))
            return lo | (hi << 8), False
        raise RuntimeError(f"режим {mode} не имеет эффективного адреса")

    def _adc(self, value: int) -> None:
        a = self.a
        total = a + value + (self.p & FLAG_C)
        self.p &= ~(FLAG_C | FLAG_V)
        if total > 0xFF:
            self.p |= FLAG_C
        if (~(a ^ value) & (a ^ total) & 0x80) != 0:
            self.p |= FLAG_V
        self.a = total & 0xFF
        self._nz(self.a)

    def _rmw(self, mnem: str, value: int) -> int:
        v = value & 0xFF
        if mnem == "asl":
            self.p = (self.p & ~FLAG_C) | (FLAG_C if v & 0x80 else 0)
            res = (v << 1) & 0xFF
        elif mnem == "lsr":
            self.p = (self.p & ~FLAG_C) | (FLAG_C if v & 0x01 else 0)
            res = v >> 1
        elif mnem == "rol":
            carry = self.p & FLAG_C
            self.p = (self.p & ~FLAG_C) | (FLAG_C if v & 0x80 else 0)
            res = ((v << 1) | carry) & 0xFF
        elif mnem == "ror":
            carry = self.p & FLAG_C
            self.p = (self.p & ~FLAG_C) | (FLAG_C if v & 0x01 else 0)
            res = (v >> 1) | (carry << 7)
        elif mnem == "inc":
            res = (v + 1) & 0xFF
        elif mnem == "dec":
            res = (v - 1) & 0xFF
        else:  # pragma: no cover
            raise RuntimeError(mnem)
        self._nz(res)
        return res

    def _branch_taken(self, mnem: str) -> bool:
        p = self.p
        if mnem == "bpl":
            return not (p & FLAG_N)
        if mnem == "bmi":
            return bool(p & FLAG_N)
        if mnem == "bvc":
            return not (p & FLAG_V)
        if mnem == "bvs":
            return bool(p & FLAG_V)
        if mnem == "bcc":
            return not (p & FLAG_C)
        if mnem == "bcs":
            return bool(p & FLAG_C)
        if mnem == "bne":
            return not (p & FLAG_Z)
        if mnem == "beq":
            return bool(p & FLAG_Z)
        raise RuntimeError(mnem)  # pragma: no cover

    # ------------------------------------------------------------------ шаг
    def step(self) -> int:
        """Выполняет одну инструкцию, возвращает число затраченных тактов."""
        if self.nmi_line and not self._prev_nmi:
            self._prev_nmi = True
            self.push(self.pc >> 8)
            self.push(self.pc & 0xFF)
            self.push((self.p & ~FLAG_B) | FLAG_U)
            self.p |= FLAG_I
            self.pc = self.read16(0xFFFA)
            return 7
        self._prev_nmi = self.nmi_line

        opcode = self.read(self.pc)
        self.pc = (self.pc + 1) & 0xFFFF
        info = BY_CODE.get(opcode)
        if info is None:
            raise RuntimeError(f"нелегальный/неизвестный опкод ${opcode:02X} по адресу ${(self.pc - 1) & 0xFFFF:04X}")
        mnem, mode, cycles = info
        return self._exec(mnem, mode, cycles)

    def _exec(self, mnem: str, mode: str, cycles: int) -> int:
        # --- ветвления -----------------------------------------------------
        if mode == "rel":
            offset = self._fetch8()
            if offset >= 0x80:
                offset -= 0x100
            if self._branch_taken(mnem):
                target = (self.pc + offset) & 0xFFFF
                cycles += 1
                if (target & 0xFF00) != (self.pc & 0xFF00):
                    cycles += 1
                self.pc = target
            return cycles

        # --- вычисление адреса --------------------------------------------
        ea = 0
        crossed = False
        if mode in _MEM_MODES:
            ea, crossed = self._ea(mode)

        # --- чтение операнда ----------------------------------------------
        if mnem in _READ_OPS:
            if mode == "imm":
                value = self._fetch8()
            else:
                value = self.read(ea)
                if crossed:
                    cycles += 1
            if mnem == "lda":
                self.a = value
                self._nz(value)
            elif mnem == "ldx":
                self.x = value
                self._nz(value)
            elif mnem == "ldy":
                self.y = value
                self._nz(value)
            elif mnem == "adc":
                self._adc(value)
            elif mnem == "sbc":
                self._adc(value ^ 0xFF)
            elif mnem == "and":
                self.a &= value
                self._nz(self.a)
            elif mnem == "ora":
                self.a |= value
                self._nz(self.a)
            elif mnem == "eor":
                self.a ^= value
                self._nz(self.a)
            elif mnem in ("cmp", "cpx", "cpy"):
                reg = self.a if mnem == "cmp" else (self.x if mnem == "cpx" else self.y)
                self.p = (self.p & ~FLAG_C) | (FLAG_C if reg >= value else 0)
                self._nz((reg - value) & 0xFF)
            elif mnem == "bit":
                self.p &= ~(FLAG_Z | FLAG_V | FLAG_N)
                if (self.a & value) == 0:
                    self.p |= FLAG_Z
                self.p |= value & (FLAG_V | FLAG_N)
            return cycles

        # --- запись в память ----------------------------------------------
        if mnem in _STORE_OPS:
            self.write(ea, self.a if mnem == "sta" else (self.x if mnem == "stx" else self.y))
            return cycles

        # --- чтение-модификация-запись ------------------------------------
        if mnem in _RMW_OPS:
            if mode == "acc":
                self.a = self._rmw(mnem, self.a)
            else:
                self.write(ea, self._rmw(mnem, self.read(ea)))
            return cycles

        # --- переходы ------------------------------------------------------
        if mnem == "jmp":
            self.pc = ea
            return cycles
        if mnem == "jsr":
            ret = (self.pc - 1) & 0xFFFF
            self.push(ret >> 8)
            self.push(ret & 0xFF)
            self.pc = ea
            return cycles
        if mnem == "rts":
            lo = self.pop()
            hi = self.pop()
            self.pc = (((hi << 8) | lo) + 1) & 0xFFFF
            return cycles
        if mnem == "rti":
            self.p = (self.pop() & ~FLAG_B) | FLAG_U
            lo = self.pop()
            hi = self.pop()
            self.pc = (hi << 8) | lo
            return cycles
        if mnem == "brk":
            self.pc = (self.pc + 1) & 0xFFFF
            self.push(self.pc >> 8)
            self.push(self.pc & 0xFF)
            self.push(self.p | FLAG_B | FLAG_U)
            self.p |= FLAG_I
            self.pc = self.read16(0xFFFE)
            return cycles

        # --- стек ----------------------------------------------------------
        if mnem == "pha":
            self.push(self.a)
            return cycles
        if mnem == "php":
            self.push(self.p | FLAG_B | FLAG_U)
            return cycles
        if mnem == "pla":
            self.a = self.pop()
            self._nz(self.a)
            return cycles
        if mnem == "plp":
            self.p = (self.pop() & ~FLAG_B) | FLAG_U
            return cycles

        # --- регистры ------------------------------------------------------
        if mnem == "tax":
            self.x = self.a
            self._nz(self.x)
        elif mnem == "tay":
            self.y = self.a
            self._nz(self.y)
        elif mnem == "txa":
            self.a = self.x
            self._nz(self.a)
        elif mnem == "tya":
            self.a = self.y
            self._nz(self.a)
        elif mnem == "tsx":
            self.x = self.sp
            self._nz(self.x)
        elif mnem == "txs":
            self.sp = self.x
        # --- флаги ---------------------------------------------------------
        elif mnem == "clc":
            self.p &= ~FLAG_C
        elif mnem == "sec":
            self.p |= FLAG_C
        elif mnem == "cli":
            self.p &= ~FLAG_I
        elif mnem == "sei":
            self.p |= FLAG_I
        elif mnem == "cld":
            self.p &= ~FLAG_D
        elif mnem == "sed":
            self.p |= FLAG_D
        elif mnem == "clv":
            self.p &= ~FLAG_V
        # --- прочее --------------------------------------------------------
        elif mnem in ("nop", "inx", "iny", "dex", "dey"):
            if mnem == "inx":
                self.x = (self.x + 1) & 0xFF
                self._nz(self.x)
            elif mnem == "iny":
                self.y = (self.y + 1) & 0xFF
                self._nz(self.y)
            elif mnem == "dex":
                self.x = (self.x - 1) & 0xFF
                self._nz(self.x)
            elif mnem == "dey":
                self.y = (self.y - 1) & 0xFF
                self._nz(self.y)
        else:  # pragma: no cover
            raise RuntimeError(f"не реализована инструкция {mnem} ({mode})")
        return cycles
