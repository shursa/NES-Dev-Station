"""Двухпроходный ассемблер 6502 для NES-Dev-Station.

Поддерживаются только официальные опкоды NMOS 6502 (без нелегальных).
Синтаксис близок к ca65, но проще:

    ; комментарий до конца строки
    .include "nes.inc"          подключение файла (ищется рядом с текущим,
                                затем в include_dirs)
    .segment "CODE"             переключение сегмента (адреса и размеры задаёт
                                сборщик); повторный вход в сегмент продолжает
                                запись с того места, где сегмент оставили.
                                До первой директивы .segment работает "CODE".
    .org $FFFA                  смена адреса внутри сегмента
    NAME = выражение            константа
    label:                      метка (можно перед инструкцией в той же строке);
                                `asl a` / `rol a` и т.п. — режим аккумулятора
    @local:                     локальная метка (область — последняя обычная метка)
    lda #<Table                 инструкции; режимы: #imm, zp, zp,x, zp,y, abs,
                                abs,x, abs,y, (zp,x), (zp),y, (abs) для jmp
    .byte $01, $02, "ABC"       байты (числа/выражения/строки)
    .word Label, $1234          слова (little-endian)
    .res 16, $EA                резерв n байт с заполнителем (по умолчанию 0)
    .align 256, $EA             выравнивание адреса с заполнителем

Выражения: $FF (hex), 0xFF, 42 (dec), 'A' (символ), символы, + - * / % & | ^ ~ << >>,
унарные - + ~ < (младший байт) > (старший байт), скобки.

Выбор zero page / absolute: если значение операнда уже известно на первом
проходе и лежит в 0..255 (и такой режим существует у инструкции) — выбирается
zero page, иначе absolute. Префиксы `z:` и `a:` перед выражением форсируют
режим: `lda z:Var`, `lda a:Var`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


# ---------------------------------------------------------------------------
# Таблица опкодов: мнемоника -> режим -> (код, базовые такты)
# Такты используются эмулятором (nesdevstation.emulator.cpu).
# ---------------------------------------------------------------------------
OPS: dict[str, dict[str, tuple[int, int]]] = {
    "adc": {"imm": (0x69, 2), "zp": (0x65, 3), "zpx": (0x75, 4), "abs": (0x6D, 4),
            "absx": (0x7D, 4), "absy": (0x79, 4), "indx": (0x61, 6), "indy": (0x71, 5)},
    "and": {"imm": (0x29, 2), "zp": (0x25, 3), "zpx": (0x35, 4), "abs": (0x2D, 4),
            "absx": (0x3D, 4), "absy": (0x39, 4), "indx": (0x21, 6), "indy": (0x31, 5)},
    "asl": {"acc": (0x0A, 2), "zp": (0x06, 5), "zpx": (0x16, 6), "abs": (0x0E, 6),
            "absx": (0x1E, 7)},
    "bcc": {"rel": (0x90, 2)}, "bcs": {"rel": (0xB0, 2)}, "beq": {"rel": (0xF0, 2)},
    "bmi": {"rel": (0x30, 2)}, "bne": {"rel": (0xD0, 2)}, "bpl": {"rel": (0x10, 2)},
    "bvc": {"rel": (0x50, 2)}, "bvs": {"rel": (0x70, 2)},
    "bit": {"zp": (0x24, 3), "abs": (0x2C, 4)},
    "brk": {"imp": (0x00, 7)},
    "clc": {"imp": (0x18, 2)}, "cld": {"imp": (0xD8, 2)}, "cli": {"imp": (0x58, 2)},
    "clv": {"imp": (0xB8, 2)},
    "cmp": {"imm": (0xC9, 2), "zp": (0xC5, 3), "zpx": (0xD5, 4), "abs": (0xCD, 4),
            "absx": (0xDD, 4), "absy": (0xD9, 4), "indx": (0xC1, 6), "indy": (0xD1, 5)},
    "cpx": {"imm": (0xE0, 2), "zp": (0xE4, 3), "abs": (0xEC, 4)},
    "cpy": {"imm": (0xC0, 2), "zp": (0xC4, 3), "abs": (0xCC, 4)},
    "dec": {"zp": (0xC6, 5), "zpx": (0xD6, 6), "abs": (0xCE, 6), "absx": (0xDE, 7)},
    "dex": {"imp": (0xCA, 2)}, "dey": {"imp": (0x88, 2)},
    "eor": {"imm": (0x49, 2), "zp": (0x45, 3), "zpx": (0x55, 4), "abs": (0x4D, 4),
            "absx": (0x5D, 4), "absy": (0x59, 4), "indx": (0x41, 6), "indy": (0x51, 5)},
    "inc": {"zp": (0xE6, 5), "zpx": (0xF6, 6), "abs": (0xEE, 6), "absx": (0xFE, 7)},
    "inx": {"imp": (0xE8, 2)}, "iny": {"imp": (0xC8, 2)},
    "jmp": {"abs": (0x4C, 3), "ind": (0x6C, 5)},
    "jsr": {"abs": (0x20, 6)},
    "lda": {"imm": (0xA9, 2), "zp": (0xA5, 3), "zpx": (0xB5, 4), "abs": (0xAD, 4),
            "absx": (0xBD, 4), "absy": (0xB9, 4), "indx": (0xA1, 6), "indy": (0xB1, 5)},
    "ldx": {"imm": (0xA2, 2), "zp": (0xA6, 3), "zpy": (0xB6, 4), "abs": (0xAE, 4),
            "absy": (0xBE, 4)},
    "ldy": {"imm": (0xA0, 2), "zp": (0xA4, 3), "zpx": (0xB4, 4), "abs": (0xAC, 4),
            "absx": (0xBC, 4)},
    "lsr": {"acc": (0x4A, 2), "zp": (0x46, 5), "zpx": (0x56, 6), "abs": (0x4E, 6),
            "absx": (0x5E, 7)},
    "nop": {"imp": (0xEA, 2)},
    "ora": {"imm": (0x09, 2), "zp": (0x05, 3), "zpx": (0x15, 4), "abs": (0x0D, 4),
            "absx": (0x1D, 4), "absy": (0x19, 4), "indx": (0x01, 6), "indy": (0x11, 5)},
    "pha": {"imp": (0x48, 3)}, "php": {"imp": (0x08, 3)},
    "pla": {"imp": (0x68, 4)}, "plp": {"imp": (0x28, 4)},
    "rol": {"acc": (0x2A, 2), "zp": (0x26, 5), "zpx": (0x36, 6), "abs": (0x2E, 6),
            "absx": (0x3E, 7)},
    "ror": {"acc": (0x6A, 2), "zp": (0x66, 5), "zpx": (0x76, 6), "abs": (0x6E, 6),
            "absx": (0x7E, 7)},
    "rti": {"imp": (0x40, 6)}, "rts": {"imp": (0x60, 6)},
    "sbc": {"imm": (0xE9, 2), "zp": (0xE5, 3), "zpx": (0xF5, 4), "abs": (0xED, 4),
            "absx": (0xFD, 4), "absy": (0xF9, 4), "indx": (0xE1, 6), "indy": (0xF1, 5)},
    "sec": {"imp": (0x38, 2)}, "sed": {"imp": (0xF8, 2)}, "sei": {"imp": (0x78, 2)},
    "sta": {"zp": (0x85, 3), "zpx": (0x95, 4), "abs": (0x8D, 4), "absx": (0x9D, 5),
            "absy": (0x99, 5), "indx": (0x81, 6), "indy": (0x91, 6)},
    "stx": {"zp": (0x86, 3), "zpy": (0x96, 4), "abs": (0x8E, 4)},
    "sty": {"zp": (0x84, 3), "zpx": (0x94, 4), "abs": (0x8C, 4)},
    "tax": {"imp": (0xAA, 2)}, "tay": {"imp": (0xA8, 2)}, "tsx": {"imp": (0xBA, 2)},
    "txa": {"imp": (0x8A, 2)}, "txs": {"imp": (0x9A, 2)}, "tya": {"imp": (0x98, 2)},
}

# Обратная таблица для эмулятора: код -> (мнемоника, режим, такты)
BY_CODE: dict[int, tuple[str, str, int]] = {
    code: (mnem, mode, cycles)
    for mnem, modes in OPS.items()
    for mode, (code, cycles) in modes.items()
}

MODE_SIZE = {"imp": 1, "acc": 1, "imm": 2, "zp": 2, "zpx": 2, "zpy": 2,
             "abs": 3, "absx": 3, "absy": 3, "ind": 3, "indx": 2, "indy": 2, "rel": 2}

BRANCHES = frozenset(m for m, modes in OPS.items() if "rel" in modes)


class AsmError(Exception):
    """Ошибка ассемблера (с указанием файла и строки, если известны)."""

    def __init__(self, message: str, file: str | None = None, line: int | None = None):
        self.message = message
        self.file = file
        self.line = line
        loc = f"{file}:{line}: " if file else ""
        super().__init__(loc + message)


# ---------------------------------------------------------------------------
# Разбор строк
# ---------------------------------------------------------------------------
_INCLUDE_RE = re.compile(r'^\.include\s+"([^"]+)"\s*$', re.IGNORECASE)
_LABEL_RE = re.compile(r"^(@?[A-Za-z_][A-Za-z0-9_]*)\s*:")
_CONST_RE = re.compile(r"^(@?[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.+)$")

_RE_INDX = re.compile(r"^\((.+),\s*[xX]\s*\)$")
_RE_INDY = re.compile(r"^\((.+)\)\s*,\s*[yY]$")
_RE_IND = re.compile(r"^\((.+)\)$")
_RE_IDXX = re.compile(r"^(.+),\s*[xX]$")
_RE_IDXY = re.compile(r"^(.+),\s*[yY]$")


def _strip_comment(line: str) -> str:
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(line):
        ch = line[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        else:
            if ch == ";":
                break
            if ch in "\"'":
                quote = ch
            out.append(ch)
        i += 1
    return "".join(out)


def _split_args(text: str) -> list[str]:
    """Разбивает список аргументов по запятым верхнего уровня (вне строк и скобок)."""
    items: list[str] = []
    cur: list[str] = []
    depth = 0
    quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(text):
                cur.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch == "(":
            depth += 1
            cur.append(ch)
        elif ch == ")":
            depth -= 1
            cur.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    tail = "".join(cur).strip()
    if tail or items:
        items.append(tail)
    if any(it == "" for it in items):
        raise AsmError(f"пустой аргумент в списке: {text!r}")
    return items


def _parse_string(text: str) -> bytes:
    """Строковый литерал в кавычках -> байты (ASCII/UTF-8)."""
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        raise AsmError(f"некорректная строка: {text}")
    body = text[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            out += {"n": b"\n", "r": b"\r", "t": b"\t", "0": b"\x00"}.get(nxt, nxt.encode("utf-8"))
            i += 2
        else:
            out += ch.encode("utf-8")
            i += 1
    return bytes(out)


# ---------------------------------------------------------------------------
# Выражения
# ---------------------------------------------------------------------------
_TOKEN_RE = re.compile(
    r"""\s*(?:
      (?P<hex>\$[0-9A-Fa-f]+)
    | (?P<num>0[xX][0-9A-Fa-f]+|\d+)
    | (?P<char>'(?:\\.|[^'\\])')
    | (?P<ident>@?[A-Za-z_][A-Za-z0-9_]*)
    | (?P<op><<|>>|[-+*/%&|^~<>()])
    )""",
    re.VERBOSE,
)


def _tokenize(text: str) -> list[tuple[str, object]]:
    tokens: list[tuple[str, object]] = []
    pos = 0
    n = len(text)
    while pos < n:
        if text[pos:].strip() == "":
            break
        m = _TOKEN_RE.match(text, pos)
        if not m:
            raise AsmError(f"непонятное выражение: {text!r} (позиция {pos})")
        pos = m.end()
        if m.lastgroup == "hex":
            tokens.append(("num", int(m.group("hex")[1:], 16)))
        elif m.lastgroup == "num":
            tokens.append(("num", int(m.group("num"), 0)))
        elif m.lastgroup == "char":
            body = m.group("char")[1:-1]
            if body.startswith("\\") and len(body) == 2:
                body = {"n": "\n", "t": "\t", "0": "\x00"}.get(body[1], body[1])
            tokens.append(("num", ord(body)))
        elif m.lastgroup == "ident":
            tokens.append(("ident", m.group("ident")))
        else:
            tokens.append(("op", m.group("op")))
    return tokens


class _ExprParser:
    def __init__(self, tokens: list[tuple[str, object]], lookup):
        self.tokens = tokens
        self.pos = 0
        self.lookup = lookup

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def take(self):
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self):
        value = self.parse_or()
        if self.pos != len(self.tokens):
            raise AsmError(f"лишние символы в выражении: {self.peek()[1]!r}")
        return value

    @staticmethod
    def _bin(a, b, fn):
        if a is None or b is None:
            return None
        return fn(a, b)

    def parse_or(self):
        v = self.parse_xor()
        while self.peek() == ("op", "|"):
            self.take()
            v = self._bin(v, self.parse_xor(), lambda a, b: a | b)
        return v

    def parse_xor(self):
        v = self.parse_and()
        while self.peek() == ("op", "^"):
            self.take()
            v = self._bin(v, self.parse_and(), lambda a, b: a ^ b)
        return v

    def parse_and(self):
        v = self.parse_shift()
        while self.peek() == ("op", "&"):
            self.take()
            v = self._bin(v, self.parse_shift(), lambda a, b: a & b)
        return v

    def parse_shift(self):
        v = self.parse_add()
        while self.peek() in (("op", "<<"), ("op", ">>")):
            op = self.take()[1]
            rhs = self.parse_add()
            v = self._bin(v, rhs, (lambda a, b: a << b) if op == "<<" else (lambda a, b: a >> b))
        return v

    def parse_add(self):
        v = self.parse_mul()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            rhs = self.parse_mul()
            v = self._bin(v, rhs, (lambda a, b: a + b) if op == "+" else (lambda a, b: a - b))
        return v

    def parse_mul(self):
        v = self.parse_unary()
        while self.peek() in (("op", "*"), ("op", "/"), ("op", "%")):
            op = self.take()[1]
            rhs = self.parse_unary()
            if op == "*":
                v = self._bin(v, rhs, lambda a, b: a * b)
            else:
                if rhs == 0:
                    raise AsmError("деление на ноль в выражении")
                v = self._bin(v, rhs, (lambda a, b: a // b) if op == "/" else (lambda a, b: a % b))
        return v

    def parse_unary(self):
        kind, val = self.peek()
        if kind == "op" and val in ("-", "+", "~", "<", ">"):
            self.take()
            v = self.parse_unary()
            if v is None:
                return None
            if val == "-":
                return -v
            if val == "+":
                return v
            if val == "~":
                return ~v
            if val == "<":
                return v & 0xFF
            return (v >> 8) & 0xFF
        return self.parse_primary()

    def parse_primary(self):
        kind, val = self.peek()
        if kind == "num":
            self.take()
            return val
        if kind == "ident":
            self.take()
            return self.lookup(val)
        if kind == "op" and val == "(":
            self.take()
            v = self.parse_or()
            if self.peek() != ("op", ")"):
                raise AsmError("не закрыта скобка в выражении")
            self.take()
            return v
        raise AsmError("ожидается число, символ или '(' в выражении")


# ---------------------------------------------------------------------------
# Операторы (разобранные строки)
# ---------------------------------------------------------------------------
@dataclass
class Stmt:
    file: str
    line: int
    scope: str
    kind: str  # label, const, insn, byte, word, res, align, org, segment
    name: str = ""
    expr: str = ""
    arg2: str = ""
    args: list = field(default_factory=list)
    mnem: str = ""
    operand: str = ""
    seg: str = ""
    addr: int = 0
    size: int = 0
    mode: str = ""
    op_expr: str | None = None


@dataclass
class AsmResult:
    segments: dict[str, bytearray]
    symbols: dict[str, int]
    origins: dict[str, int]


class Assembler:
    def __init__(self, segments: dict[str, tuple[int, int]], include_dirs=()):
        self.segments = dict(segments)
        self.include_dirs = [Path(d) for d in include_dirs]
        self.symbols: dict[str, int] = {}
        self.seg_bytes = {n: bytearray([0xFF]) * sz for n, (_, sz) in self.segments.items()}
        self.seg_used = {n: bytearray(sz) for n, (_, sz) in self.segments.items()}
        self._lines: list[tuple[str, int, str]] = []
        self._scopes: dict[str, str] = {}

    # -- загрузка файлов ----------------------------------------------------
    def _resolve_include(self, name: str, current_dir: Path, file: str, lineno: int) -> Path:
        cand = Path(name)
        candidates = [cand] if cand.is_absolute() else [current_dir / cand]
        candidates += [d / cand for d in self.include_dirs]
        for c in candidates:
            if c.is_file():
                return c
        raise AsmError(f"файл не найден: {name}", file, lineno)

    def _load(self, path: Path, stack: tuple[Path, ...] = ()) -> None:
        rp = path.resolve()
        if rp in stack:
            raise AsmError(f"циклический include: {rp}")
        if not rp.is_file():
            raise AsmError(f"файл не найден: {path}")
        text = rp.read_text(encoding="utf-8-sig")
        for lineno, raw in enumerate(text.splitlines(), 1):
            stripped = _strip_comment(raw).strip()
            m = _INCLUDE_RE.match(stripped)
            if m:
                target = self._resolve_include(m.group(1), rp.parent, str(rp), lineno)
                self._load(target, stack + (rp,))
            else:
                self._lines.append((str(rp), lineno, raw))

    def add_source_text(self, text: str, filename: str = "<string>") -> None:
        for lineno, raw in enumerate(text.splitlines(), 1):
            self._lines.append((filename, lineno, raw))

    # -- разбор строк в операторы -------------------------------------------
    @staticmethod
    def _full_name(name: str, scope: str, file: str, lineno: int) -> str:
        if name.startswith("@"):
            if not scope:
                raise AsmError("локальная метка @... без родительской метки", file, lineno)
            return f"{scope}.{name[1:]}"
        return name

    def _parse(self) -> list[Stmt]:
        stmts: list[Stmt] = []
        for file, lineno, raw in self._lines:
            code = _strip_comment(raw).strip()
            if not code:
                continue
            scope = self._scopes.get(file, "")

            # метки (возможно несколько или метка + инструкция в одной строке)
            while True:
                m = _LABEL_RE.match(code)
                if not m:
                    break
                name = m.group(1)
                full = self._full_name(name, scope, file, lineno)
                if not name.startswith("@"):
                    scope = name
                self._scopes[file] = scope
                stmts.append(Stmt(file, lineno, scope, "label", name=full))
                code = code[m.end():].strip()
                if not code:
                    break
            if not code:
                continue

            # константа NAME = expr
            m = _CONST_RE.match(code)
            if m and not code.startswith("."):
                stmts.append(Stmt(file, lineno, scope, "const",
                                  name=self._full_name(m.group(1), scope, file, lineno),
                                  expr=m.group(2).strip()))
                continue

            if code.startswith("."):
                parts = code.split(None, 1)
                d = parts[0].lower()
                rest = parts[1].strip() if len(parts) > 1 else ""
                try:
                    if d == ".segment":
                        name = rest.strip().strip('"')
                        if not name:
                            raise AsmError(".segment требует имя сегмента")
                        stmts.append(Stmt(file, lineno, scope, "segment", name=name))
                    elif d == ".org":
                        if not rest:
                            raise AsmError(".org требует адрес")
                        stmts.append(Stmt(file, lineno, scope, "org", expr=rest))
                    elif d == ".byte":
                        if not rest:
                            raise AsmError(".byte требует аргументы")
                        args = []
                        for item in _split_args(rest):
                            if item.startswith('"'):
                                args.append(("str", _parse_string(item)))
                            else:
                                args.append(("expr", item))
                        stmts.append(Stmt(file, lineno, scope, "byte", args=args))
                    elif d == ".word":
                        if not rest:
                            raise AsmError(".word требует аргументы")
                        stmts.append(Stmt(file, lineno, scope, "word", args=_split_args(rest)))
                    elif d == ".res":
                        args = _split_args(rest)
                        if len(args) > 2:
                            raise AsmError(".res принимает 1 или 2 аргумента")
                        stmts.append(Stmt(file, lineno, scope, "res", expr=args[0],
                                          arg2=args[1] if len(args) > 1 else "0"))
                    elif d == ".align":
                        args = _split_args(rest)
                        if len(args) > 2:
                            raise AsmError(".align принимает 1 или 2 аргумента")
                        stmts.append(Stmt(file, lineno, scope, "align", expr=args[0],
                                          arg2=args[1] if len(args) > 1 else "0"))
                    elif d == ".include":
                        raise AsmError(".include должен стоять отдельной строкой")
                    else:
                        raise AsmError(f"неизвестная директива {d}")
                except AsmError as e:
                    if e.file is None:
                        raise AsmError(e.message, file, lineno) from None
                    raise
                continue

            parts = code.split(None, 1)
            mnem = parts[0].lower()
            operand = parts[1].strip() if len(parts) > 1 else ""
            if mnem not in OPS:
                raise AsmError(f"неизвестная инструкция '{parts[0]}'", file, lineno)
            stmts.append(Stmt(file, lineno, scope, "insn", mnem=mnem, operand=operand))
        return stmts

    # -- выражения ----------------------------------------------------------
    def _lookup(self, name: str, scope: str, strict: bool):
        key = f"{scope}.{name[1:]}" if name.startswith("@") else name
        if key in self.symbols:
            return self.symbols[key]
        if strict:
            raise AsmError(f"неизвестный символ '{name}'")
        return None

    def _eval(self, text: str, scope: str, strict: bool) -> int | None:
        tokens = _tokenize(text)
        if not tokens:
            raise AsmError("пустое выражение")
        return _ExprParser(tokens, lambda n: self._lookup(n, scope, strict)).parse()

    def _define(self, name: str, value: int, st: Stmt) -> None:
        if name in self.symbols:
            raise AsmError(f"повторное определение символа '{name}'", st.file, st.line)
        self.symbols[name] = value

    def _need_seg(self, seg: str | None, st: Stmt) -> None:
        if seg is None:
            raise AsmError("инструкция/данные до директивы .segment", st.file, st.line)

    # -- выбор режима адресации --------------------------------------------
    def _choose_mode(self, mnem: str, operand: str, scope: str) -> tuple[str, str | None]:
        modes = OPS[mnem]
        o = operand.strip()

        if not o:
            if "acc" in modes and "imp" not in modes:
                return "acc", None
            if "imp" in modes:
                return "imp", None
            raise AsmError(f"инструкции {mnem} нужен операнд")

        # `asl a`, `rol a` и т.п. — аккумулятор (как в ca65)
        if o.lower() == "a" and "acc" in modes:
            return "acc", None

        if mnem in BRANCHES:
            return "rel", o

        if o.startswith("#"):
            if "imm" not in modes:
                raise AsmError(f"у инструкции {mnem} нет непосредственного режима")
            return "imm", o[1:].strip()

        m = _RE_INDX.match(o)
        if m:
            if "indx" not in modes:
                raise AsmError(f"у инструкции {mnem} нет режима (zp,x)")
            return "indx", m.group(1).strip()

        m = _RE_INDY.match(o)
        if m:
            if "indy" not in modes:
                raise AsmError(f"у инструкции {mnem} нет режима (zp),y")
            return "indy", m.group(1).strip()

        m = _RE_IND.match(o)
        if m:
            if "ind" not in modes:
                raise AsmError(f"у инструкции {mnem} нет косвенного режима (abs)")
            return "ind", m.group(1).strip()

        index = ""
        expr = o
        m = _RE_IDXX.match(o)
        if m:
            index, expr = "x", m.group(1).strip()
        else:
            m = _RE_IDXY.match(o)
            if m:
                index, expr = "y", m.group(1).strip()

        force = ""
        if len(expr) >= 2 and expr[0] in "zZaA" and expr[1] == ":":
            force = expr[0].lower()
            expr = expr[2:].strip()

        val = self._eval(expr, scope, strict=False)
        zp_mode = {"": "zp", "x": "zpx", "y": "zpy"}[index]
        abs_mode = {"": "abs", "x": "absx", "y": "absy"}[index]

        if force == "z":
            if zp_mode not in modes:
                raise AsmError(f"у инструкции {mnem} нет zero-page режима с индексом {index!r}")
            return zp_mode, expr
        if force == "a":
            if abs_mode not in modes:
                raise AsmError(f"у инструкции {mnem} нет абсолютного режима с индексом {index!r}")
            return abs_mode, expr
        if val is not None and 0 <= val <= 0xFF and zp_mode in modes:
            return zp_mode, expr
        if abs_mode in modes:
            return abs_mode, expr
        if zp_mode in modes:
            return zp_mode, expr
        raise AsmError(f"у инструкции {mnem} нет подходящего режима адресации")

    # -- проход 1 -----------------------------------------------------------
    def _initial_segment(self) -> str:
        """Сегмент по умолчанию для строк до первой директивы .segment."""
        return "CODE" if "CODE" in self.segments else next(iter(self.segments))

    def _pass1(self, stmts: list[Stmt]) -> None:
        seg: str | None = self._initial_segment()
        pc = self.segments[seg][0]
        # Курсор каждого сегмента: повторное .segment продолжает запись с того
        # места, где сегмент был оставлен (как в ca65), а не начинает заново.
        cursor = {n: start for n, (start, _) in self.segments.items()}
        for st in stmts:
            try:
                if st.kind == "label":
                    self._define(st.name, pc, st)
                elif st.kind == "const":
                    v = self._eval(st.expr, st.scope, strict=True)
                    self._define(st.name, v, st)
                elif st.kind == "segment":
                    if st.name not in self.segments:
                        raise AsmError(f"неизвестный сегмент '{st.name}'")
                    seg = st.name
                    pc = cursor[seg]
                    st.seg = seg
                    st.addr = pc
                elif st.kind == "org":
                    self._need_seg(seg, st)
                    v = self._eval(st.expr, st.scope, strict=True)
                    start, size = self.segments[seg]
                    if not (start <= v < start + size):
                        raise AsmError(f".org ${v:04X} вне сегмента {seg}")
                    pc = v
                    st.seg, st.addr = seg, pc
                elif st.kind == "insn":
                    self._need_seg(seg, st)
                    mode, expr = self._choose_mode(st.mnem, st.operand, st.scope)
                    st.mode, st.op_expr, st.size = mode, expr, MODE_SIZE[mode]
                    st.seg, st.addr = seg, pc
                    pc += st.size
                elif st.kind == "byte":
                    self._need_seg(seg, st)
                    st.size = sum(len(a[1]) if a[0] == "str" else 1 for a in st.args)
                    st.seg, st.addr = seg, pc
                    pc += st.size
                elif st.kind == "word":
                    self._need_seg(seg, st)
                    st.size = 2 * len(st.args)
                    st.seg, st.addr = seg, pc
                    pc += st.size
                elif st.kind == "res":
                    self._need_seg(seg, st)
                    n = self._eval(st.expr, st.scope, strict=True)
                    if n is None or n < 0:
                        raise AsmError(".res: размер должен быть неотрицательным числом")
                    st.size = n
                    st.seg, st.addr = seg, pc
                    pc += n
                elif st.kind == "align":
                    self._need_seg(seg, st)
                    n = self._eval(st.expr, st.scope, strict=True)
                    if n is None or n <= 0 or (n & (n - 1)) != 0:
                        raise AsmError(".align: выравнивание должно быть степенью двойки")
                    st.size = (-pc) % n
                    st.seg, st.addr = seg, pc
                    pc += st.size
                else:  # pragma: no cover
                    raise AsmError(f"внутренняя ошибка: неизвестный тип оператора {st.kind}")
                if seg is not None:
                    start, size = self.segments[seg]
                    if pc > start + size:
                        raise AsmError(
                            f"сегмент {seg} переполнен (нужно до ${pc:04X}, доступно до ${start + size - 1:04X})")
                    cursor[seg] = pc
            except AsmError as e:
                if e.file is None:
                    raise AsmError(e.message, st.file, st.line) from None
                raise

    # -- проход 2 -----------------------------------------------------------
    def _emit(self, seg: str, addr: int, data: bytes, st: Stmt) -> None:
        start, size = self.segments[seg]
        off = addr - start
        if off < 0 or off + len(data) > size:
            raise AsmError(f"выход за пределы сегмента {seg} по адресу ${addr:04X}", st.file, st.line)
        used = self.seg_used[seg]
        for i in range(len(data)):
            if used[off + i]:
                raise AsmError(f"перекрытие адресов в {seg}: ${addr + i:04X} уже занят", st.file, st.line)
        self.seg_bytes[seg][off:off + len(data)] = data
        used[off:off + len(data)] = b"\x01" * len(data)

    def _encode_insn(self, st: Stmt) -> bytes:
        m, mode = st.mnem, st.mode
        if mode in ("imp", "acc"):
            return bytes([OPS[m][mode][0]])
        val = self._eval(st.op_expr or "", st.scope, strict=True)
        assert val is not None
        if mode == "rel":
            off = val - (st.addr + 2)
            if not (-128 <= off <= 127):
                raise AsmError(f"ветвление вне диапазона ({off} байт) к ${val & 0xFFFF:04X}")
            return bytes([OPS[m]["rel"][0], off & 0xFF])
        if mode == "imm":
            if not (-128 <= val <= 0xFF):
                raise AsmError(f"непосредственное значение {val} вне диапазона -128..255")
            return bytes([OPS[m]["imm"][0], val & 0xFF])
        op = OPS[m][mode][0]
        if mode in ("zp", "zpx", "zpy", "indx", "indy"):
            if not (0 <= val <= 0xFF):
                raise AsmError(f"адрес ${val & 0xFFFF:04X} не помещается в zero page")
            return bytes([op, val])
        if mode in ("abs", "absx", "absy", "ind"):
            if not (0 <= val <= 0xFFFF):
                raise AsmError(f"адрес {val} вне диапазона 0..$FFFF")
            return bytes([op, val & 0xFF, (val >> 8) & 0xFF])
        raise AsmError(f"внутренняя ошибка: режим {mode}")  # pragma: no cover

    def _pass2(self, stmts: list[Stmt]) -> None:
        seg: str | None = self._initial_segment()
        pc = self.segments[seg][0]
        cursor = {n: start for n, (start, _) in self.segments.items()}
        for st in stmts:
            try:
                if st.kind in ("label", "const"):
                    continue
                if st.kind == "segment":
                    seg = st.name
                    pc = cursor[seg]
                    continue
                assert seg is not None, "pass1 должен был проверить сегмент"
                if st.kind == "org":
                    v = self._eval(st.expr, st.scope, strict=True)
                    assert v is not None
                    pc = v
                    continue
                if pc != st.addr:
                    raise AsmError(f"внутренняя ошибка: адрес на проходе 2 (${pc:04X} != ${st.addr:04X})")
                if st.kind == "insn":
                    data = self._encode_insn(st)
                elif st.kind == "byte":
                    out = bytearray()
                    for kind, item in st.args:
                        if kind == "str":
                            out += item
                        else:
                            v = self._eval(item, st.scope, strict=True)
                            assert v is not None
                            if not (-128 <= v <= 255):
                                raise AsmError(f"байт {v} вне диапазона -128..255")
                            out.append(v & 0xFF)
                    data = bytes(out)
                elif st.kind == "word":
                    out = bytearray()
                    for item in st.args:
                        v = self._eval(item, st.scope, strict=True)
                        assert v is not None
                        if not (-32768 <= v <= 0xFFFF):
                            raise AsmError(f"слово {v} вне диапазона 0..$FFFF")
                        out += bytes((v & 0xFF, (v >> 8) & 0xFF))
                    data = bytes(out)
                elif st.kind in ("res", "align"):
                    fill = self._eval(st.arg2, st.scope, strict=True)
                    assert fill is not None
                    if not (-128 <= fill <= 255):
                        raise AsmError(f"заполнитель {fill} вне диапазона 0..255")
                    data = bytes([fill & 0xFF]) * st.size
                else:  # pragma: no cover
                    raise AsmError(f"внутренняя ошибка: неизвестный тип оператора {st.kind}")
                if len(data) != st.size:
                    raise AsmError(f"внутренняя ошибка: размер {len(data)} != {st.size}")
                if data:
                    self._emit(seg, pc, data, st)
                pc += st.size
                cursor[seg] = pc
            except AsmError as e:
                if e.file is None:
                    raise AsmError(e.message, st.file, st.line) from None
                raise

    # -- публичный запуск ---------------------------------------------------
    def assemble(self) -> AsmResult:
        stmts = self._parse()
        self._pass1(stmts)
        self._pass2(stmts)
        return AsmResult(
            segments=self.seg_bytes,
            symbols=dict(self.symbols),
            origins={n: start for n, (start, _) in self.segments.items()},
        )


def assemble(sources, include_dirs=(), segments=None) -> AsmResult:
    """Собирает список файлов/текстов.

    sources: пути к файлам (str/Path). Для текста используйте assemble_text.
    segments: имя -> (начальный адрес, размер). По умолчанию один сегмент CODE.
    """
    if segments is None:
        segments = {"CODE": (0xC000, 0x4000)}
    asm = Assembler(segments, include_dirs)
    for src in sources:
        asm._load(Path(src))
    return asm.assemble()


def assemble_text(text: str, segments=None, include_dirs=()) -> AsmResult:
    """Собирает исходник из строки (для тестов и генерации кода)."""
    if segments is None:
        segments = {"CODE": (0xC000, 0x4000)}
    asm = Assembler(segments, include_dirs)
    asm.add_source_text(text)
    return asm.assemble()
