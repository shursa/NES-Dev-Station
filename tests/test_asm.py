"""Тесты ассемблера 6502."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from nesdevstation.asm6502 import AsmError, assemble_text


def code_bytes(src: str, **kw) -> bytes:
    # сегмент дополнен $FF до конца; в тестах отбрасываем хвост-заполнитель
    return bytes(assemble_text(src, **kw).segments["CODE"]).rstrip(b"\xFF")


class TestAddressingModes(unittest.TestCase):
    def test_basic_opcodes(self):
        src = """
            lda #$10        ; A9 10
            lda #10         ; A9 0A
            lda $2002       ; AD 02 20
            lda $10         ; A5 10
            lda $10,x       ; B5 10
            lda $1234,x     ; BD 34 12
            lda $1234,y     ; B9 34 12
            ldx $10,y       ; B6 10
            ldy $10,x       ; B4 10
            sta $0200,x     ; 9D 00 02
            sta ($10),y     ; 91 10
            lda ($10,x)     ; A1 10
            jmp ($1234)     ; 6C 34 12
            asl a           ; 0A
            asl             ; 0A
            nop             ; EA
            rts             ; 60
        """
        expected = bytes.fromhex(
            "A9 10 A9 0A AD 02 20 A5 10 B5 10 BD 34 12 B9 34 12 B6 10 B4 10 "
            "9D 00 02 91 10 A1 10 6C 34 12 0A 0A EA 60"
        )
        self.assertEqual(code_bytes(src), expected)

    def test_mode_selection_by_value_and_force(self):
        src = """
            Var = $20
            lda Var         ; значение известно и < 256 -> zp
            lda $0020       ; тоже zp (значение 32)
            lda a:Var       ; форсируем absolute
            lda $1234       ; absolute
            sta $0010,y     ; у sta нет zpy -> absolute,y
            stx $10,y       ; zpy
            jsr Forward     ; forward-метка на проходе 1 неизвестна -> absolute
            sec
        Forward:
            rts
        """
        # адреса: 0:C000 lda Var (2) -> C002 lda $0020 (2) -> C004 lda a:Var (3)
        # -> C007 lda $1234 (3) -> C00A sta $0010,y (3) -> C00D stx $10,y (2)
        # -> C00F jsr Forward (3) -> C012 sec (1) -> C013 Forward: rts
        expected = bytes.fromhex(
            "A5 20 A5 20 AD 20 00 AD 34 12 99 10 00 96 10 20 13 C0 38 60"
        )
        self.assertEqual(code_bytes(src), expected)

    def test_explicit_zp_forward_symbol(self):
        src = """
            lda z:Var
            Var = $33
        """
        self.assertEqual(code_bytes(src), bytes.fromhex("A5 33"))


class TestLabelsAndExpressions(unittest.TestCase):
    def test_labels_branches_data(self):
        src = """
        start:
            lda #<table
            ldx #>table
        loop:
            dex
            bne loop
            jmp start
        table:
            .byte 1, 2, "AB", $FF
            .word table, start
        """
        expected = bytes.fromhex(
            "A9 0A A2 C0 CA D0 FD 4C 00 C0"
            " 01 02 41 42 FF 0A C0 00 C0"
        )
        res = assemble_text(src)
        self.assertEqual(bytes(res.segments["CODE"][:len(expected)]), expected)
        self.assertEqual(res.symbols["start"], 0xC000)
        self.assertEqual(res.symbols["loop"], 0xC004)
        self.assertEqual(res.symbols["table"], 0xC00A)

    def test_local_labels_and_operators(self):
        src = """
        first:
        @loop:
            nop
            bne @loop
        second:
        @loop:
            nop
            bne @loop
            lda #(1 + 2 * 3) & $0F
            lda #(8 >> 1) | 1
            lda #$F0 >> 4
            lda #~(1 ^ 3) & $FF
        """
        # first=C000: @loop=C000 nop(1) bne @loop: off = C000 - C003 = -3 (FD)
        # second=C004: @loop=C004 nop; bne @loop: от C007 на C004 = -3 (FD)
        # lda #7 -> A9 07; lda #5 -> A9 05; lda #$0F -> A9 0F; lda #(~2)&$FF=FD -> A9 FD
        expected = bytes.fromhex("EA D0 FD EA D0 FD A9 07 A9 05 A9 0F A9 FD")
        self.assertEqual(code_bytes(src), expected)

    def test_char_literal_and_comment_semicolon_in_string(self):
        src = """
            lda #'A'          ; комментарий
            .byte "A;B", 0   ; точка с запятой внутри строки
        """
        self.assertEqual(code_bytes(src), bytes.fromhex("A9 41 41 3B 42 00"))

    def test_res_align_org_and_segments(self):
        src = """
            .segment "DATA"
        tbl:
            .byte $11
            .align 4, $AA
            .res 3, $55
            .segment "CODE"
        start:
            lda tbl
            .org $C010
        vec:
            .word start, tbl
        """
        segs = {"DATA": (0x8000, 0x100), "CODE": (0xC000, 0x100)}
        res = assemble_text(src, segments=segs)
        data = bytes(res.segments["DATA"])
        self.assertEqual(data[:8], bytes([0x11, 0xAA, 0xAA, 0xAA, 0x55, 0x55, 0x55, 0xFF]))
        code = bytes(res.segments["CODE"])
        self.assertEqual(code[0:3], bytes.fromhex("AD 00 80"))  # lda tbl (abs)
        self.assertEqual(code[0x10:0x14], bytes([0x00, 0xC0, 0x00, 0x80]))
        self.assertEqual(code[3], 0xFF)  # незанятые байты заполнены $FF

    def test_segment_continuation(self):
        src = """
            .segment "CODE"
        one:
            nop
            .segment "DATA"
        d:
            .byte 1
            .segment "CODE"
        two:
            rts
        """
        segs = {"DATA": (0x8000, 0x10), "CODE": (0xC000, 0x10)}
        res = assemble_text(src, segments=segs)
        self.assertEqual(bytes(res.segments["CODE"][:2]), bytes([0xEA, 0x60]))
        self.assertEqual(res.symbols["two"], 0xC001)

    def test_include(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "inc.inc").write_text("ANSWER = $2A\n", encoding="utf-8")
            (td / "sub").mkdir()
            # include ищется сначала рядом с включающим файлом -> "../inc.inc"
            (td / "sub" / "more.inc").write_text('.include "../inc.inc"\n    nop\n', encoding="utf-8")
            (td / "main.s").write_text('.include "sub/more.inc"\n    lda #ANSWER\n', encoding="utf-8")
            from nesdevstation.asm6502 import assemble
            res = assemble([td / "main.s"])
            self.assertEqual(bytes(res.segments["CODE"][:3]), bytes([0xEA, 0xA9, 0x2A]))

    def test_include_not_found(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "main.s").write_text('.include "nope.inc"\n', encoding="utf-8")
            from nesdevstation.asm6502 import assemble
            with self.assertRaises(AsmError) as ctx:
                assemble([Path(td) / "main.s"])
            self.assertIn("не найден", str(ctx.exception))


class TestErrors(unittest.TestCase):
    def assertAsmError(self, src, fragment):
        with self.assertRaises(AsmError) as ctx:
            assemble_text(src)
        self.assertIn(fragment, ctx.exception.message)

    def test_undefined_symbol(self):
        self.assertAsmError("lda Missing\n", "неизвестный символ")

    def test_branch_out_of_range(self):
        self.assertAsmError("beq far\n.res 200, $EA\nfar: nop\n", "ветвление вне диапазона")

    def test_illegal_mode(self):
        self.assertAsmError("lda ($10)\n", "нет косвенного режима")
        self.assertAsmError("inc #$01\n", "нет непосредственного режима")
        self.assertAsmError("jmp ($1234,x)\n", "нет режима")

    def test_imm_range(self):
        self.assertAsmError("lda #$1234\n", "вне диапазона")

    def test_bad_mnemonic(self):
        self.assertAsmError("foo #1\n", "неизвестная инструкция")

    def test_duplicate_label(self):
        self.assertAsmError("a: nop\na: rts\n", "повторное определение")

    def test_duplicate_constant(self):
        self.assertAsmError("X = 1\nX = 2\n", "повторное определение")

    def test_segment_overflow(self):
        with self.assertRaises(AsmError) as ctx:
            assemble_text(".res 20, 0\n", segments={"CODE": (0xC000, 0x10)})
        self.assertIn("переполнен", ctx.exception.message)

    def test_overlap(self):
        self.assertAsmError(".org $C000\n.byte 1\n.org $C000\n.byte 2\n", "перекрытие")

    def test_local_label_without_parent(self):
        self.assertAsmError("@x: nop\n", "без родительской")

    def test_zp_value_too_big(self):
        self.assertAsmError("X = $1234\nlda z:X\n", "не помещается в zero page")


if __name__ == "__main__":
    unittest.main()
