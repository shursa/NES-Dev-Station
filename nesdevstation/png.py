"""Минимальный PNG-энкодер на стандартной библиотеке (без Pillow)."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path


def _chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def encode_png(width: int, height: int, pixels) -> bytes:
    """pixels — плоская последовательность (r, g, b) длиной width*height."""
    if len(pixels) != width * height:
        raise ValueError("encode_png: неверное число пикселей")
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # фильтр None
        row = pixels[y * width:(y + 1) * width]
        for r, g, b in row:
            raw += bytes((r, g, b))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + _chunk(b"IEND", b"")
    )


def write_png(path, width: int, height: int, pixels) -> None:
    Path(path).write_bytes(encode_png(width, height, pixels))
