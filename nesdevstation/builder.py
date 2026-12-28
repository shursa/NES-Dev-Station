"""Сборщик ROM: ассеты -> assets.s -> ассемблер -> iNES -> превью в мини-эмуляторе."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .asm6502 import AsmResult, assemble
from .assets import (BG_CHR_SIZE, NAMETABLE_SIZE, PALETTE_SIZE, SPR_CHR_SIZE)
from .cart import CartConfig, build_ines
from .emulator.nes import NES
from .palette import NES_PALETTE
from .paths import ENGINE_ROOT, RUNTIME_DIR, resource_root
from .png import write_png

SCREEN_W = 256
SCREEN_H = 240

# Карта PRG для NROM-256 (32 КБ): $8000-$BFFF — данные, $C000-$FFF9 — код,
# $FFFA-$FFFF — векторы процессора (NMI, RESET, IRQ).
PRG_SEGMENTS: dict[str, tuple[int, int]] = {
    "DATA": (0x8000, 0x4000),
    "CODE": (0xC000, 0x3FFA),
    "VECTORS": (0xFFFA, 0x0006),
}
PRG_BASE = 0x8000
PRG_SIZE = 0x8000


def flatten_prg(result: AsmResult) -> bytes:
    """Раскладывает сегменты по адресам PRG-пространства $8000-$FFFF."""
    prg = bytearray([0xFF]) * PRG_SIZE
    for name, (start, size) in PRG_SEGMENTS.items():
        data = result.segments[name]
        off = start - PRG_BASE
        prg[off:off + size] = data
    return bytes(prg)


@dataclass
class RomAssets:
    """Данные, которые движок загружает в PPU при старте (см. runtime/engine.s)."""

    palette: bytes                                    # 32 байта
    bg_chr: bytes = field(default_factory=lambda: bytes(BG_CHR_SIZE))
    spr_chr: bytes = field(default_factory=lambda: bytes(SPR_CHR_SIZE))
    nametable: bytes = field(default_factory=lambda: bytes(NAMETABLE_SIZE))
    characters_asm: str = ""                          # таблицы персонажей (ассемблерный текст)

    def validate(self) -> None:
        for name, data, size in (
            ("palette", self.palette, PALETTE_SIZE),
            ("bg_chr", self.bg_chr, BG_CHR_SIZE),
            ("spr_chr", self.spr_chr, SPR_CHR_SIZE),
            ("nametable", self.nametable, NAMETABLE_SIZE),
        ):
            if len(data) != size:
                raise ValueError(f"ассет {name}: ожидается {size} байт, получено {len(data)}")


def assets_to_asm(assets: RomAssets) -> str:
    """Генерирует исходник сегмента DATA с таблицами ассетов."""
    assets.validate()
    lines = [
        "; Сгенерировано NES-Dev-Station (builder.py). Не редактировать вручную.",
        '.segment "DATA"',
        "",
    ]

    def emit(label: str, data: bytes, per_line: int = 16) -> None:
        lines.append(f"{label}:")
        for i in range(0, len(data), per_line):
            chunk = data[i:i + per_line]
            lines.append("    .byte " + ", ".join(f"${b:02X}" for b in chunk))
        lines.append("")

    emit("PaletteData", assets.palette)
    emit("BgTilesData", assets.bg_chr)
    emit("SpriteTilesData", assets.spr_chr)
    emit("NametableData", assets.nametable)
    if assets.characters_asm:
        lines.append(assets.characters_asm.rstrip("\n"))
        lines.append("")
    return "\n".join(lines)


def frame_to_pixels(frame: list[int]) -> list[tuple[int, int, int]]:
    """Индексы палитры NES (0..63) -> RGB-пиксели."""
    return [NES_PALETTE[c & 0x3F] for c in frame]


@dataclass
class BuildResult:
    name: str
    rom_path: Path
    preview_path: Path | None
    rom: bytes
    asm: AsmResult
    frames_run: int = 0

    @property
    def symbols(self) -> dict[str, int]:
        return self.asm.symbols


def build_rom(
    name: str,
    game_sources,
    assets: RomAssets,
    out_dir,
    *,
    mirroring: str = "vertical",
    preview_frames: int = 8,
    preview: bool = True,
    runtime_sources=None,
) -> BuildResult:
    """Собирает ROM из ядра движка, кода игры и ассетов.

    game_sources: пути к .s файлам игры (должны определять GameInit и GameUpdate).
    out_dir: куда положить <name>.nes, assets.s и preview.png.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    assets_path = out_dir / "assets.s"
    assets_path.write_text(assets_to_asm(assets), encoding="utf-8")

    if runtime_sources is None:
        runtime_sources = [RUNTIME_DIR / "engine.s"]
    sources = [Path(s) for s in runtime_sources] + [Path(s) for s in game_sources] + [assets_path]
    include_dirs = [RUNTIME_DIR] + sorted({p.parent for p in map(Path, game_sources)})

    result = assemble(sources, include_dirs=include_dirs, segments=PRG_SEGMENTS)
    prg = flatten_prg(result)
    cfg = CartConfig(mapper=0, prg_banks=2, chr_banks=0, mirroring=mirroring)
    rom = build_ines(prg, cfg)

    rom_path = out_dir / f"{name}.nes"
    rom_path.write_bytes(rom)

    preview_path: Path | None = None
    frames_run = 0
    if preview and preview_frames > 0:
        nes = NES(rom)
        frame = nes.run_frames(preview_frames, render_last=True)
        frames_run = preview_frames
        preview_path = out_dir / "preview.png"
        write_png(preview_path, SCREEN_W, SCREEN_H, frame_to_pixels(frame))

    return BuildResult(name=name, rom_path=rom_path, preview_path=preview_path,
                       rom=rom, asm=result, frames_run=frames_run)
