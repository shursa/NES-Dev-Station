"""Тесты эмулятора CPU 6502 (на примерах, собранных нашим же ассемблером)."""

from __future__ import annotations

import unittest

from nesdevstation.asm6502 import assemble_text
from nesdevstation.emulator.cpu import (
    CPU, FLAG_B, FLAG_C, FLAG_D, FLAG_I, FLAG_N, FLAG_U, FLAG_V, FLAG_Z,
)


class FlatBus:
    def __init__(self):
        self.mem = bytearray(65536)

    def read(self, addr: int) -> int:
        return self.mem[addr]

    def write(self, addr: int, value: int) -> None:
        self.mem[addr] = value & 0xFF


def make_cpu(src: str, origin: int = 0x8000) -> tuple[CPU, FlatBus]:
    res = assemble_text(src, segments={"CODE": (origin, 0x4000)})
    bus = FlatBus()
    code = bytes(res.segments["CODE"])
    bus.mem[origin:origin + len(code)] = code
    bus.mem[0xFFFC] = origin & 0xFF
    bus.mem[0xFFFD] = origin >> 8
    bus.mem[0xFFFE] = 0x00   # IRQ/BRK -> $9000
    bus.mem[0xFFFF] = 0x90
    return CPU(bus), bus


def run_to_end(cpu: CPU, max_steps: int = 500) -> None:
    """Выполняет код, пока PC не перестанет меняться (концевой `jmp done`)."""
    for _ in range(max_steps):
        before = cpu.pc
        cpu.step()
        if cpu.pc == before:
            return
    raise AssertionError("программа не дошла до концевого цикла")


# Каноническая таблица официальных опкодов NMOS 6502 (151 шт.):
# "код:мнемоника:режим". Ассемблер и эмулятор используют одну таблицу, поэтому
# тест сверяет её с независимым эталоном — опечатка в коде опкода была бы
# незаметна в остальных тестах, но сломала бы ROM на реальной NES.
CANONICAL_OPCODES = """
00:brk:imp 01:ora:indx 05:ora:zp 06:asl:zp 08:php:imp 09:ora:imm 0A:asl:acc 0D:ora:abs 0E:asl:abs
10:bpl:rel 11:ora:indy 15:ora:zpx 16:asl:zpx 18:clc:imp 19:ora:absy 1D:ora:absx 1E:asl:absx
20:jsr:abs 21:and:indx 24:bit:zp 25:and:zp 26:rol:zp 28:plp:imp 29:and:imm 2A:rol:acc 2C:bit:abs
2D:and:abs 2E:rol:abs 30:bmi:rel 31:and:indy 35:and:zpx 36:rol:zpx 38:sec:imp 39:and:absy 3D:and:absx
3E:rol:absx 40:rti:imp 41:eor:indx 45:eor:zp 46:lsr:zp 48:pha:imp 49:eor:imm 4A:lsr:acc 4C:jmp:abs
4D:eor:abs 4E:lsr:abs 50:bvc:rel 51:eor:indy 55:eor:zpx 56:lsr:zpx 58:cli:imp 59:eor:absy 5D:eor:absx
5E:lsr:absx 60:rts:imp 61:adc:indx 65:adc:zp 66:ror:zp 68:pla:imp 69:adc:imm 6A:ror:acc 6C:jmp:ind
6D:adc:abs 6E:ror:abs 70:bvs:rel 71:adc:indy 75:adc:zpx 76:ror:zpx 78:sei:imp 79:adc:absy 7D:adc:absx
7E:ror:absx 81:sta:indx 84:sty:zp 85:sta:zp 86:stx:zp 88:dey:imp 8A:txa:imp 8C:sty:abs 8D:sta:abs
8E:stx:abs 90:bcc:rel 91:sta:indy 94:sty:zpx 95:sta:zpx 96:stx:zpy 98:tya:imp 99:sta:absy 9A:txs:imp
9D:sta:absx A0:ldy:imm A1:lda:indx A2:ldx:imm A4:ldy:zp A5:lda:zp A6:ldx:zp A8:tay:imp A9:lda:imm
AA:tax:imp AC:ldy:abs AD:lda:abs AE:ldx:abs B0:bcs:rel B1:lda:indy B4:ldy:zpx B5:lda:zpx B6:ldx:zpy
B8:clv:imp B9:lda:absy BA:tsx:imp BC:ldy:absx BD:lda:absx BE:ldx:absy C0:cpy:imm C1:cmp:indx C4:cpy:zp
C5:cmp:zp C6:dec:zp C8:iny:imp C9:cmp:imm CA:dex:imp CC:cpy:abs CD:cmp:abs CE:dec:abs D0:bne:rel
D1:cmp:indy D5:cmp:zpx D6:dec:zpx D8:cld:imp D9:cmp:absy DD:cmp:absx DE:dec:absx E0:cpx:imm E1:sbc:indx
E4:cpx:zp E5:sbc:zp E6:inc:zp E8:inx:imp E9:sbc:imm EA:nop:imp EC:cpx:abs ED:sbc:abs EE:inc:abs
F0:beq:rel F1:sbc:indy F5:sbc:zpx F6:inc:zpx F8:sed:imp F9:sbc:absy FD:sbc:absx FE:inc:absx
"""


class TestOpcodeTable(unittest.TestCase):
    def test_matches_canonical_6502(self):
        from nesdevstation.asm6502 import BY_CODE
        expect = {}
        for item in CANONICAL_OPCODES.split():
            code, mnem, mode = item.split(":")
            expect[int(code, 16)] = (mnem, mode)
        self.assertEqual(len(expect), 151)
        actual = {code: (mnem, mode) for code, (mnem, mode, _cycles) in BY_CODE.items()}
        self.assertEqual(actual, expect)

    def test_cycle_counts_sane(self):
        from nesdevstation.asm6502 import BY_CODE
        for code, (mnem, mode, cycles) in BY_CODE.items():
            self.assertTrue(2 <= cycles <= 7, f"${code:02X} {mnem} {mode}: тактов {cycles}")
        self.assertEqual(BY_CODE[0xAD][2], 4)   # lda abs
        self.assertEqual(BY_CODE[0xB1][2], 5)   # lda (zp),y
        self.assertEqual(BY_CODE[0x91][2], 6)   # sta (zp),y
        self.assertEqual(BY_CODE[0x20][2], 6)   # jsr


class TestArithmetic(unittest.TestCase):
    def test_adc_sbc_flags(self):
        cpu, bus = make_cpu("""
            clc
            lda #$7F
            adc #$01        ; $80: N=1, V=1, C=0, Z=0
            php
            pla
            sta $00
            sec
            lda #$00
            sbc #$01        ; $FF: C=0, N=1, V=0, Z=0
            php
            pla
            sta $01
            clc
            lda #$FF
            adc #$01        ; $00: C=1, Z=1, N=0, V=0
            php
            pla
            sta $02
            sec
            lda #$50
            sbc #$F0        ; $50 - $F0 = $60 (после sbc через adc с ~F0): V=0, C=0
            sta $03
        done:
            jmp done
        """)
        run_to_end(cpu)
        self.assertEqual(bus.mem[0x00] & 0xC3, FLAG_N | FLAG_V)
        self.assertEqual(bus.mem[0x01] & 0xC3, FLAG_N)
        self.assertEqual(bus.mem[0x02] & 0xC3, FLAG_C | FLAG_Z)
        self.assertEqual(bus.mem[0x03], 0x60)

    def test_signed_overflow(self):
        cpu, bus = make_cpu("""
            clc
            lda #$50
            adc #$50        ; $A0: V=1, N=1, C=0
            sta $00
            clv
            sec
            lda #$50
            sbc #$B0        ; $50 - $B0 = $A0: V=1, C=0
            sta $01
            php
            pla
            sta $02
            clc
            lda #$50
            adc #$10        ; $60: V=0, C=0
            sta $03
        done:
            jmp done
        """)
        run_to_end(cpu)
        self.assertEqual(bus.mem[0x00], 0xA0)
        self.assertEqual(bus.mem[0x01], 0xA0)
        self.assertTrue(bus.mem[0x02] & FLAG_V)
        self.assertFalse(bus.mem[0x02] & FLAG_C)
        self.assertEqual(bus.mem[0x03], 0x60)

    def test_loop_sum(self):
        cpu, bus = make_cpu("""
            lda #0
            ldx #10
        loop:
            clc
            adc #3
            dex
            bne loop
            sta $10
        done:
            jmp done
        """, origin=0x8000)
        run_to_end(cpu)
        self.assertEqual(bus.mem[0x10], 30)
        self.assertEqual(cpu.x, 0)
        self.assertTrue(cpu.p & FLAG_Z)


class TestControlFlow(unittest.TestCase):
    def test_jsr_rts_and_stack(self):
        cpu, bus = make_cpu("""
            lda #$11
            pha
            jsr sub
            sta $20
            pla
            sta $21
        done:
            jmp done
        sub:
            lda #$42
            rts
        """)
        for _ in range(50):
            before = cpu.pc
            cpu.step()
            if cpu.pc == before:
                break
        self.assertEqual(bus.mem[0x20], 0x42)
        self.assertEqual(bus.mem[0x21], 0x11)
        self.assertEqual(cpu.sp, 0xFD)  # стек вернулся к исходному

    def test_php_plp_b_flag(self):
        cpu, bus = make_cpu("""
            sec
            sed
            php
            plp
            php
            pla
            sta $00
        done:
            jmp done
        """)
        for _ in range(50):
            before = cpu.pc
            cpu.step()
            if cpu.pc == before:
                break
        self.assertTrue(bus.mem[0x00] & FLAG_C)
        self.assertTrue(bus.mem[0x00] & FLAG_D)
        self.assertTrue(bus.mem[0x00] & FLAG_B)   # B виден только в копии на стеке
        self.assertTrue(bus.mem[0x00] & FLAG_U)
        self.assertFalse(cpu.p & FLAG_B)          # в регистре P бита B нет

    def test_nmi(self):
        cpu, bus = make_cpu("""
            nop
            nop
        done:
            jmp done
        """)
        bus.mem[0xFFFA] = 0x00
        bus.mem[0xFFFB] = 0x90
        bus.mem[0x9000:0x9003] = bytes.fromhex("E6 30 40")  # inc $30 ; rti
        self.assertEqual(cpu.pc, 0x8000)
        # без линии NMI выполняется nop
        cpu.step()
        self.assertEqual(cpu.pc, 0x8001)
        # фронт NMI: 7 тактов, переход на обработчик
        cpu.nmi_line = True
        self.assertEqual(cpu.step(), 7)
        self.assertEqual(cpu.pc, 0x9000)
        self.assertTrue(cpu.p & FLAG_I)
        cpu.step()  # inc $30
        self.assertEqual(bus.mem[0x30], 1)
        cpu.step()  # rti
        self.assertEqual(cpu.pc, 0x8001)
        # линия всё ещё высоко — повторного NMI нет (нужен фронт)
        cpu.step()
        self.assertEqual(cpu.pc, 0x8002)
        self.assertEqual(bus.mem[0x30], 1)

    def test_jmp_indirect_page_bug(self):
        cpu, bus = make_cpu("""
            jmp ($02FF)
        """)
        bus.mem[0x02FF] = 0x00
        bus.mem[0x0200] = 0x90
        bus.mem[0x0300] = 0x91
        cpu.step()
        self.assertEqual(cpu.pc, 0x9000)

    def test_brk(self):
        cpu, bus = make_cpu("""
            nop
            brk
            .byte $EA
            nop
        """)
        bus.mem[0x9000] = 0x40  # rti
        cpu.step()  # nop -> 8001
        cycles = cpu.step()  # brk
        self.assertEqual(cycles, 7)
        self.assertEqual(cpu.pc, 0x9000)
        self.assertTrue(cpu.p & FLAG_I)
        cpu.step()  # rti -> 8003 (после байта-сигнатуры)
        self.assertEqual(cpu.pc, 0x8003)


class TestMemoryModes(unittest.TestCase):
    def test_absx_page_cross_cycles(self):
        cpu, bus = make_cpu("lda $80FF,x\n")
        cpu.x = 0xFF
        bus.mem[0x81FE] = 0x77
        cycles = cpu.step()
        self.assertEqual(cpu.a, 0x77)
        self.assertEqual(cycles, 5)   # 4 + 1 за пересечение страницы

        cpu2, bus2 = make_cpu("lda $8100,x\n")
        cpu2.x = 0xFF
        bus2.mem[0x81FF] = 0x66
        cycles2 = cpu2.step()
        self.assertEqual(cpu2.a, 0x66)
        self.assertEqual(cycles2, 4)  # без пересечения

    def test_sta_absx_fixed_cycles(self):
        cpu, bus = make_cpu("sta $80FF,x\n")
        cpu.x = 0xFF
        cpu.a = 0x5A
        self.assertEqual(cpu.step(), 5)
        self.assertEqual(bus.mem[0x81FE], 0x5A)

    def test_zero_page_wrap(self):
        cpu, bus = make_cpu("""
            ldx #$FF
            lda $80,x      ; -> $7F
            lda ($FE,x)    ; указатель в $FD/$FE
            lda $10,x      ; -> $0F
            ldx #$10
            lda $F0,x      ; -> $00
        """)
        bus.mem[0x7F] = 0x11
        bus.mem[0xFD] = 0x00
        bus.mem[0xFE] = 0x20
        bus.mem[0x2000] = 0x22
        bus.mem[0x0F] = 0x33
        bus.mem[0x00] = 0x44
        cpu.step()  # ldx #$FF
        cpu.step()
        self.assertEqual(cpu.a, 0x11)
        cpu.step()
        self.assertEqual(cpu.a, 0x22)
        cpu.step()
        self.assertEqual(cpu.a, 0x33)
        cpu.step()  # ldx #$10
        cpu.step()
        self.assertEqual(cpu.a, 0x44)

    def test_indy_and_page_cross(self):
        cpu, bus = make_cpu("lda ($10),y\n")
        bus.mem[0x10] = 0xFF
        bus.mem[0x11] = 0x80
        cpu.y = 0x02
        bus.mem[0x8101] = 0x99
        cycles = cpu.step()
        self.assertEqual(cpu.a, 0x99)
        self.assertEqual(cycles, 6)  # 5 + 1 за пересечение страницы

    def test_indy_pointer_wrap_in_zp(self):
        cpu, bus = make_cpu("lda ($FF),y\n")
        bus.mem[0xFF] = 0x34
        bus.mem[0x00] = 0x12
        cpu.y = 0x00
        bus.mem[0x1234] = 0xAB
        cpu.step()
        self.assertEqual(cpu.a, 0xAB)

    def test_indexed_indirect(self):
        cpu, bus = make_cpu("lda ($10,x)\n")
        cpu.x = 0x04
        bus.mem[0x14] = 0x00
        bus.mem[0x15] = 0x30
        bus.mem[0x3000] = 0x5C
        self.assertEqual(cpu.step(), 6)
        self.assertEqual(cpu.a, 0x5C)

    def test_rmw_and_shifts(self):
        cpu, bus = make_cpu("""
            lda #$81
            sta $40
            asl $40         ; -> $02, C=1
            php
            pla
            sta $41
            lda #$81
            sec
            rol a           ; (81<<1)|1 = $03, C=1
            sta $42
            lda #$01
            ror a           ; C было 1 -> $80, C=1
            sta $43
            inc $40         ; $02 -> $03
            dec $40         ; -> $02
        done:
            jmp done
        """)
        run_to_end(cpu)
        self.assertEqual(bus.mem[0x40], 0x02)
        self.assertTrue(bus.mem[0x41] & FLAG_C)
        self.assertEqual(bus.mem[0x42], 0x03)
        self.assertEqual(bus.mem[0x43], 0x80)

    def test_bit_and_compare(self):
        cpu, bus = make_cpu("""
            lda #$01
            bit $40         ; M=$C0: Z=1, N=1, V=1, A не меняется
            php
            pla
            sta $41
            lda #$05
            cmp #$05        ; Z=1, C=1, N=0
            php
            pla
            sta $42
            lda #$04
            cmp #$05        ; Z=0, C=0, N=1
            php
            pla
            sta $43
            ldx #$10
            cpx #$10
            php
            pla
            sta $44
        done:
            jmp done
        """)
        bus.mem[0x40] = 0xC0
        run_to_end(cpu)
        self.assertEqual(bus.mem[0x41] & (FLAG_Z | FLAG_N | FLAG_V), FLAG_Z | FLAG_N | FLAG_V)
        self.assertEqual(bus.mem[0x42] & (FLAG_Z | FLAG_C | FLAG_N), FLAG_Z | FLAG_C)
        self.assertEqual(bus.mem[0x43] & (FLAG_Z | FLAG_C | FLAG_N), FLAG_N)
        self.assertEqual(bus.mem[0x44] & (FLAG_Z | FLAG_C | FLAG_N), FLAG_Z | FLAG_C)
        self.assertFalse(cpu.p & 0xFF00)


if __name__ == "__main__":
    unittest.main()
