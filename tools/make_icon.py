"""Рисует иконку NES-Dev-Station (пиксель-арт «контроллер NES») и сохраняет .ico.

Только стандартная библиотека: PNG RGBA пишем сами (zlib + struct).
Иконка собирается из логической сетки 32x32 и масштабируется методом ближайшего соседа.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BLUE = (0x00, 0x00, 0xBC, 255)
BLUE_DARK = (0x00, 0x00, 0x7A, 255)
GREY = (0xC4, 0xC4, 0xC4, 255)
GREY_LIGHT = (0xEC, 0xEC, 0xEC, 255)
GREY_DARK = (0x4A, 0x4A, 0x4A, 255)
BLACK = (0x18, 0x18, 0x18, 255)
DPAD_MID = (0x58, 0x58, 0x58, 255)
RED = (0xE4, 0x00, 0x58, 255)
RED_LIGHT = (0xFF, 0x8A, 0xB0, 255)
CLEAR = (0, 0, 0, 0)

N = 32


def _inside_rrect(x: float, y: float, x0: float, y0: float, x1: float, y1: float, r: float) -> bool:
    """Точка (центр пикселя x+0.5, y+0.5) внутри прямоугольника со скруглениями."""
    px, py = x + 0.5, y + 0.5
    if not (x0 <= px <= x1 + 1 and y0 <= py <= y1 + 1):
        return False
    cx = min(max(px, x0 + r), x1 + 1 - r)
    cy = min(max(py, y0 + r), y1 + 1 - r)
    return (px - cx) ** 2 + (py - cy) ** 2 <= r * r + 1e-9


def draw_logical() -> list[list[tuple[int, int, int, int]]]:
    img = [[CLEAR for _ in range(N)] for _ in range(N)]

    def rrect(x0, y0, x1, y1, r, color):
        for y in range(N):
            for x in range(N):
                if _inside_rrect(x, y, x0, y0, x1, y1, r):
                    img[y][x] = color

    def rect(x0, y0, x1, y1, color):
        for y in range(max(0, y0), min(N - 1, y1) + 1):
            for x in range(max(0, x0), min(N - 1, x1) + 1):
                img[y][x] = color

    def circle(cx, cy, r2, color):
        for y in range(N):
            for x in range(N):
                if (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r2:
                    img[y][x] = color

    # фон — синий скруглённый квадрат с тёмной окантовкой
    rrect(0, 0, 31, 31, 6, BLUE_DARK)
    rrect(1, 1, 30, 30, 5, BLUE)

    # корпус контроллера
    rrect(2, 8, 29, 24, 3.5, GREY_DARK)
    rrect(3, 9, 28, 23, 2.5, GREY)
    rect(6, 9, 25, 9, GREY_LIGHT)            # блик сверху
    rect(5, 22, 26, 22, (0x9A, 0x9A, 0x9A, 255))  # тень снизу

    # крестовина D-pad
    rect(9, 11, 10, 20, BLACK)
    rect(5, 15, 14, 16, BLACK)
    rect(9, 15, 10, 16, DPAD_MID)

    # кнопки Select / Start
    rect(14, 19, 16, 20, (0x2E, 0x2E, 0x2E, 255))
    rect(18, 19, 20, 20, (0x2E, 0x2E, 0x2E, 255))

    # кнопки B (слева-снизу) и A (справа-сверху)
    circle(20.5, 17.5, 2.6, RED)
    rect(20, 16, 20, 16, RED_LIGHT)
    circle(24.5, 12.5, 2.6, RED)
    rect(24, 11, 24, 11, RED_LIGHT)
    return img


def scale(img, size: int):
    src = len(img)
    out = []
    for y in range(size):
        sy = min(src - 1, y * src // size)
        out.append([img[sy][min(src - 1, x * src // size)] for x in range(size)])
    return out


def encode_png_rgba(size: int, pixels) -> bytes:
    raw = bytearray()
    for row in pixels:
        raw.append(0)
        for r, g, b, a in row:
            raw += bytes((r, g, b, a))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def make_ico(path, sizes=(256, 64, 48, 32, 16)) -> Path:
    logical = draw_logical()
    blobs = []
    for size in sizes:
        px = logical if size == N else scale(logical, size)
        blobs.append((size, encode_png_rgba(size, px)))
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = bytearray()
    data = bytearray()
    for size, blob in blobs:
        b = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(blob), offset)
        data += blob
        offset += len(blob)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(entries) + bytes(data))
    return path


def _bmp_ico(size: int, pixels) -> bytes:
    """Кадр ICO в классическом (BMP) формате: BITMAPINFOHEADER + BGRA + AND-маска.

    Inno Setup не понимает PNG-сжатые иконки, поэтому для инсталлятора нужна
    иконка в BMP-варианте (16/32/48).
    """
    h = w = size
    bih = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    xor = bytearray()
    for y in range(h - 1, -1, -1):
        for x in range(w):
            r, g, b, a = pixels[y][x]
            xor += bytes((b, g, r, a))
    row_bytes = ((w + 31) // 32) * 4
    and_mask = bytearray()
    for y in range(h - 1, -1, -1):
        row = bytearray(row_bytes)
        for x in range(w):
            if pixels[y][x][3] < 128:              # прозрачный пиксель -> бит 1
                row[x >> 3] |= 0x80 >> (x & 7)
        and_mask += row
    return bih + bytes(xor) + bytes(and_mask)


def make_bmp_ico(path, sizes=(48, 32, 16)) -> Path:
    logical = draw_logical()
    blobs = [(size, _bmp_ico(size, logical if size == N else scale(logical, size))) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries = bytearray()
    data = bytearray()
    for size, blob in blobs:
        b = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", b, b, 0, 0, 1, 32, len(blob), offset)
        data += blob
        offset += len(blob)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(entries) + bytes(data))
    return path


def main() -> None:
    out_dir = ROOT / "assets"
    ico = make_ico(out_dir / "icon.ico")
    bmp_ico = make_bmp_ico(out_dir / "icon_bmp.ico")
    preview = out_dir / "icon_preview.png"
    preview.write_bytes(encode_png_rgba(256, scale(draw_logical(), 256)))
    print("icon (PNG):", ico, ico.stat().st_size, "bytes")
    print("icon (BMP, для Inno Setup):", bmp_ico, bmp_ico.stat().st_size, "bytes")
    print("preview:", preview)


if __name__ == "__main__":
    sys.exit(main())
