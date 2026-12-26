"""Графические данные NES: тайлы 8x8 (2bpp planar), CHR, палитры, nametable'ы.

Формат тайла NES: 16 байт — 8 байт младших битов (плоскость 0), затем 8 байт
старших (плоскость 1). Пиксель = 2 бита = индекс цвета 0..3 внутри палитры.
"""

from __future__ import annotations

from .font import FONT

TILE_SIZE = 16
BG_CHR_SIZE = 4096      # 256 тайлов (таблица шаблонов $0000)
SPR_CHR_SIZE = 4096     # 256 тайлов (таблица шаблонов $1000)
NAMETABLE_SIZE = 1024   # 960 байт имён + 64 байта атрибутов
PALETTE_SIZE = 32       # 16 байт BG + 16 байт спрайтов

_DEFAULT_COLORS = {".": 0, " ": 0, "0": 0, "1": 1, "2": 2, "3": 3, "#": 3}


def tile_from_rows(rows, colors: dict[str, int] | None = None) -> bytes:
    """8 строк по 8 символов -> 16 байт тайла NES."""
    if colors is None:
        colors = _DEFAULT_COLORS
    if len(rows) != 8 or any(len(r) != 8 for r in rows):
        raise ValueError("тайл должен состоять из 8 строк по 8 символов")
    lo = bytearray(8)
    hi = bytearray(8)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch not in colors:
                raise ValueError(f"неизвестный символ {ch!r} в тайле")
            c = colors[ch]
            bit = 0x80 >> x
            if c & 1:
                lo[y] |= bit
            if c & 2:
                hi[y] |= bit
    return bytes(lo + hi)


def tile_to_rows(data: bytes, chars: str = ".123") -> list[str]:
    """16 байт тайла -> 8 строк по 8 символов ('.', '1', '2', '3')."""
    if len(data) != TILE_SIZE:
        raise ValueError("тайл должен быть 16 байт")
    rows = []
    for y in range(8):
        lo = data[y]
        hi = data[y + 8]
        rows.append("".join(chars[((lo >> (7 - x)) & 1) | (((hi >> (7 - x)) & 1) << 1)] for x in range(8)))
    return rows


def tile_pixels(data: bytes) -> list[list[int]]:
    """16 байт тайла -> сетка 8x8 из индексов цвета 0..3 (для редактора)."""
    pixels: list[list[int]] = []
    for row in tile_to_rows(data):
        pixels.append([0 if ch == "." else int(ch) for ch in row])
    return pixels


def pixels_to_tile(pixels) -> bytes:
    """Сетка 8x8 из индексов цвета 0..3 -> 16 байт тайла."""
    if len(pixels) != 8 or any(len(r) != 8 for r in pixels):
        raise ValueError("тайл должен быть 8x8")
    rows = ["".join(".123"[c & 3] for c in row) for row in pixels]
    return tile_from_rows(rows)


def flip_tile_x(data: bytes) -> bytes:
    """Отражает тайл по горизонтали."""
    return pixels_to_tile([list(reversed(row)) for row in tile_pixels(data)])


def flip_tile_y(data: bytes) -> bytes:
    """Отражает тайл по вертикали."""
    return pixels_to_tile(list(reversed(tile_pixels(data))))


class TileSet:
    """Набор тайлов с автоматической дедупликацией. Тайл 0 по умолчанию пустой."""

    def __init__(self, blank_first: bool = True):
        self.tiles: list[bytes] = []
        self._index: dict[bytes, int] = {}
        if blank_first:
            self.add_tile(bytes(TILE_SIZE))

    def add_tile(self, data: bytes) -> int:
        if len(data) != TILE_SIZE:
            raise ValueError("тайл должен быть 16 байт")
        if data in self._index:
            return self._index[data]
        idx = len(self.tiles)
        if idx > 255:
            raise ValueError("в таблице шаблонов не может быть больше 256 тайлов")
        self.tiles.append(data)
        self._index[data] = idx
        return idx

    def add_rows(self, rows) -> int:
        return self.add_tile(tile_from_rows(rows))

    def add_char(self, ch: str) -> int:
        if ch not in FONT:
            raise KeyError(f"символа {ch!r} нет во встроенном шрифте")
        return self.add_rows(FONT[ch])

    def add_text(self, text: str) -> list[int]:
        return [self.add_char(ch) for ch in text]

    def to_chr(self, size: int) -> bytes:
        data = b"".join(self.tiles)
        if len(data) > size:
            raise ValueError(f"тайлы не помещаются в таблицу шаблонов: {len(data)} > {size} байт")
        return data + bytes(size - len(data))


class Nametable:
    """Экран 32x30 тайлов + таблица атрибутов (палитры областей 2x2 тайла)."""

    COLS = 32
    ROWS = 30

    def __init__(self):
        self.data = bytearray(NAMETABLE_SIZE)

    def put(self, col: int, row: int, tile: int) -> None:
        if 0 <= col < self.COLS and 0 <= row < self.ROWS:
            self.data[row * self.COLS + col] = tile & 0xFF

    def put_text(self, col: int, row: int, tiles) -> None:
        for i, t in enumerate(tiles):
            self.put(col + i, row, t)

    def fill_row(self, row: int, tile: int) -> None:
        for col in range(self.COLS):
            self.put(col, row, tile)

    def set_palette(self, col: int, row: int, pal: int) -> None:
        """Задаёт палитру (0..3) для квадрата 2x2 тайлов с левым верхним углом (col,row)."""
        if col % 2 or row % 2:
            raise ValueError("set_palette: col и row должны быть чётными (область 2x2 тайлов)")
        idx = 0x3C0 + ((row >> 2) << 3) + (col >> 2)
        shift = ((row & 2) << 1) | (col & 2)
        self.data[idx] = (self.data[idx] & ~(3 << shift)) | ((pal & 3) << shift)

    def get_palette(self, col: int, row: int) -> int:
        idx = 0x3C0 + ((row >> 2) << 3) + (col >> 2)
        shift = ((row & 2) << 1) | (col & 2)
        return (self.data[idx] >> shift) & 3

    def to_bytes(self) -> bytes:
        return bytes(self.data)


def palette_bytes(bg4: list[list[int]], spr4: list[list[int]]) -> bytes:
    """4 фоновые и 4 спрайтовые палитры по 4 цвета -> 32 байта для $3F00-$3F1F.

    Важно: цвет 0 фоновой палитры 0 — это общий цвет фона (backdrop) экрана.
    Цвета 0 в остальных палитрах на экране не используются (прозрачны).
    """
    out = bytearray()
    for group in (bg4, spr4):
        if len(group) != 4:
            raise ValueError("нужно ровно 4 палитры")
        for pal in group:
            if len(pal) != 4:
                raise ValueError("в каждой палитре должно быть 4 цвета")
            out += bytes(c & 0x3F for c in pal)
    # Аппаратная особенность NES: ячейка $3F10 (цвет 0 спрайтовой палитры 0)
    # физически совпадает с $3F00 (общий цвет фона). При линейной загрузке
    # 32 байт последней записью затирается фон, поэтому приравниваем их сразу.
    out[16] = out[0]
    return bytes(out)
