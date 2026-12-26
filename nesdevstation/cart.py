"""Сборка картриджа iNES (Ines 1.0).

Шаг 1: только mapper 0 (NROM) — как у оригинального Super Mario Bros.
  * NROM-256: 32 КБ PRG-ROM (без переключения банков) + 8 КБ CHR-RAM
    (тайлы загружаются в PPU при старте игры; CHR-ROM не нужен).
  * Зеркалирование видеопамяти: vertical (платформеры со скроллом по X)
    или horizontal.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CartConfig:
    mapper: int = 0
    prg_banks: int = 2          # банки по 16 КБ; 2 = 32 КБ (NROM-256)
    chr_banks: int = 0          # 0 = CHR-RAM 8 КБ; 1 = CHR-ROM 8 КБ
    mirroring: str = "vertical"  # "vertical" | "horizontal"
    battery: bool = False
    four_screen: bool = False

    @property
    def prg_size(self) -> int:
        return self.prg_banks * 16384

    @property
    def chr_size(self) -> int:
        return self.chr_banks * 8192


def build_ines(prg: bytes, cfg: CartConfig | None = None, chr_data: bytes = b"") -> bytes:
    """Возвращает содержимое файла .nes (заголовок iNES + PRG + CHR)."""
    cfg = cfg or CartConfig()
    if not (0 <= cfg.mapper <= 255):
        raise ValueError("номер маппера должен быть в диапазоне 0..255")
    if not (1 <= cfg.prg_banks <= 255):
        raise ValueError("число PRG-банков должно быть в диапазоне 1..255")
    if cfg.mirroring not in ("vertical", "horizontal"):
        raise ValueError("mirroring должен быть 'vertical' или 'horizontal'")
    if len(prg) != cfg.prg_size:
        raise ValueError(f"размер PRG {len(prg)} не совпадает с {cfg.prg_banks} банками ({cfg.prg_size} байт)")
    if cfg.chr_banks == 0:
        if chr_data:
            raise ValueError("CHR-RAM (chr_banks=0) не должен сопровождаться данными CHR")
    elif len(chr_data) != cfg.chr_size:
        raise ValueError(f"размер CHR {len(chr_data)} не совпадает с {cfg.chr_banks} банками ({cfg.chr_size} байт)")

    flags6 = 0
    flags6 |= (cfg.mapper & 0x0F) << 4
    if cfg.mirroring == "vertical":
        flags6 |= 0x01
    if cfg.battery:
        flags6 |= 0x02
    if cfg.four_screen:
        flags6 |= 0x08
    flags7 = cfg.mapper & 0xF0

    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,  # "NES\x1A"
        cfg.prg_banks,
        cfg.chr_banks,
        flags6,
        flags7,
        0, 0, 0, 0, 0, 0, 0, 0,
    ])
    return header + prg + chr_data
