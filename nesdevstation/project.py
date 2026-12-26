"""Формат проекта NES-Dev-Station.

Проект — это папка:

    project.json        метаданные, палитры, список исходников
    gfx/tiles.json      фоновые тайлы 8x8 (таблица шаблонов $0000, до 256 шт.)
    gfx/sprites.json    спрайтовые тайлы 8x8 (таблица шаблонов $1000, до 256 шт.)
    gfx/screen.json     стартовый экран: 30x32 номеров тайлов + палитры 15x16
                        (палитра на каждую область 2x2 тайла)
    src/main.s          код игры (GameInit, GameUpdate)

Тайлы хранятся в человекочитаемом виде: 8 строк по 8 символов
('.' — цвет 0, '1'..'3' — цвета 1..3). Палитры — 4 фоновые и 4 спрайтовые
по 4 цвета (индексы цветов NES 0..63).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .assets import (
    BG_CHR_SIZE,
    SPR_CHR_SIZE,
    Nametable,
    palette_bytes,
    tile_from_rows,
    tile_to_rows,
)
from .builder import BuildResult, RomAssets, build_rom

PROJECT_FORMAT = 1
SCREEN_COLS = 32
SCREEN_ROWS = 30
SCREEN_PAL_ROWS = 15
SCREEN_PAL_COLS = 16
MAX_TILES = 256
MAX_METATILES = 256
META_COLS = SCREEN_COLS // 2      # экран 16x15 метатайлов 16x16 пикселей
META_ROWS = SCREEN_ROWS // 2

DEFAULT_BG_PALETTES = [
    [0x02, 0x16, 0x2A, 0x30],
    [0x0F, 0x27, 0x0F, 0x30],
    [0x0F, 0x11, 0x21, 0x30],
    [0x0F, 0x1A, 0x2A, 0x30],
]
DEFAULT_SPR_PALETTES = [
    [0x02, 0x28, 0x0F, 0x30],
    [0x0F, 0x16, 0x30, 0x28],
    [0x0F, 0x2A, 0x30, 0x28],
    [0x0F, 0x21, 0x30, 0x28],
]


class ProjectError(Exception):
    """Ошибка чтения/проверки проекта (текст пригоден для показа пользователю)."""


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ProjectError(f"файл не найден: {path.name}") from None
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ProjectError(f"{path.name}: некорректный JSON ({e})") from None


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _blank_grid(rows: int, cols: int, value: int = 0) -> list[list[int]]:
    return [[value] * cols for _ in range(rows)]


def _as_rect(grid, rows: int, cols: int, value: int, fill, what: str) -> list[list[int]]:
    """Приводит двумерный список к размеру rows x cols (недостающее заполняет value)."""
    if not isinstance(grid, list):
        raise ProjectError(f"{what}: ожидается двумерный список")
    out = _blank_grid(rows, cols, value)
    for r, row in enumerate(grid[:rows]):
        if not isinstance(row, list):
            raise ProjectError(f"{what}: строка {r} — не список")
        for c, v in enumerate(row[:cols]):
            try:
                out[r][c] = int(v) & fill
            except (TypeError, ValueError):
                raise ProjectError(f"{what}: элемент [{r}][{c}] — не число") from None
    return out


def _tiles_from_json(data: dict, what: str) -> list[bytes]:
    raw = data.get("tiles")
    if not isinstance(raw, list):
        raise ProjectError(f"{what}: нет списка 'tiles'")
    if len(raw) > MAX_TILES:
        raise ProjectError(f"{what}: {len(raw)} тайлов, а максимум {MAX_TILES}")
    tiles: list[bytes] = []
    for i, item in enumerate(raw):
        try:
            if isinstance(item, str):
                item = item.splitlines()
            tiles.append(tile_from_rows([str(r) for r in item]))
        except (ValueError, KeyError) as e:
            raise ProjectError(f"{what}: тайл {i}: {e}") from None
    return tiles


def _tiles_to_json(tiles: list[bytes]) -> dict:
    return {"tiles": [tile_to_rows(t) for t in tiles]}


@dataclass
class Metatile:
    """Блок 16x16 пикселей: 4 фоновых тайла 2x2 (TL, TR, BL, BR) + номер палитры 0..3."""
    tiles: list[int] = field(default_factory=lambda: [0, 0, 0, 0])
    palette: int = 0


def _metatiles_from_json(data: dict) -> list[Metatile]:
    raw = data.get("metatiles") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        raise ProjectError("gfx/metatiles.json: нет списка 'metatiles'")
    if len(raw) > MAX_METATILES:
        raise ProjectError(f"gfx/metatiles.json: {len(raw)} метатайлов, а максимум {MAX_METATILES}")
    out: list[Metatile] = []
    for i, item in enumerate(raw):
        try:
            if isinstance(item, dict):
                tiles = [int(t) & 0xFF for t in item.get("tiles", [])]
                pal = int(item.get("palette", 0)) & 0x03
            else:
                tiles = [int(t) & 0xFF for t in list(item)[:4]]
                pal = int(item[4]) & 0x03 if len(item) > 4 else 0
        except (TypeError, ValueError):
            raise ProjectError(f"gfx/metatiles.json: метатайл {i} — не число") from None
        out.append(Metatile(tiles=(tiles + [0, 0, 0, 0])[:4], palette=pal))
    return out


def _metatiles_to_json(metatiles: list[Metatile]) -> dict:
    return {"metatiles": [{"tiles": list(m.tiles), "palette": int(m.palette)} for m in metatiles]}


@dataclass
class Project:
    root: Path
    name: str = "game"
    title: str = "My Game"
    mirroring: str = "vertical"
    palette_bg: list[list[int]] = field(default_factory=lambda: [list(p) for p in DEFAULT_BG_PALETTES])
    palette_spr: list[list[int]] = field(default_factory=lambda: [list(p) for p in DEFAULT_SPR_PALETTES])
    tiles: list[bytes] = field(default_factory=list)          # фоновые тайлы
    sprites: list[bytes] = field(default_factory=list)        # спрайтовые тайлы
    screen_tiles: list[list[int]] = field(default_factory=lambda: _blank_grid(SCREEN_ROWS, SCREEN_COLS))
    screen_palettes: list[list[int]] = field(default_factory=lambda: _blank_grid(SCREEN_PAL_ROWS, SCREEN_PAL_COLS))
    metatiles: list[Metatile] = field(default_factory=list)
    map_meta: list[list[int]] = field(default_factory=lambda: _blank_grid(META_ROWS, META_COLS))
    sources: list[str] = field(default_factory=lambda: ["src/main.s"])

    # ------------------------------------------------------------- метатайлы
    def apply_meta_map(self) -> None:
        """Пересобирает экран (screen_tiles/screen_palettes) из карты метатайлов."""
        if not self.metatiles:
            return
        for mr in range(META_ROWS):
            for mc in range(META_COLS):
                idx = self.map_meta[mr][mc]
                mt = self.metatiles[idx] if 0 <= idx < len(self.metatiles) else Metatile()
                r0, c0 = mr * 2, mc * 2
                self.screen_tiles[r0][c0], self.screen_tiles[r0][c0 + 1] = mt.tiles[0], mt.tiles[1]
                self.screen_tiles[r0 + 1][c0], self.screen_tiles[r0 + 1][c0 + 1] = mt.tiles[2], mt.tiles[3]
                self.screen_palettes[mr][mc] = mt.palette

    def derive_metas(self) -> bool:
        """Раскладывает текущий экран на метатайлы 2x2 с дедупликацией.

        Возвращает False, если уникальных блоков больше 256 (тогда карта не создаётся).
        """
        index: dict[tuple, int] = {}
        metas: list[Metatile] = []
        grid = _blank_grid(META_ROWS, META_COLS)
        for mr in range(META_ROWS):
            for mc in range(META_COLS):
                r0, c0 = mr * 2, mc * 2
                tiles = [
                    self.screen_tiles[r0][c0], self.screen_tiles[r0][c0 + 1],
                    self.screen_tiles[r0 + 1][c0], self.screen_tiles[r0 + 1][c0 + 1],
                ]
                pal = int(self.screen_palettes[mr][mc]) & 0x03
                key = (tuple(tiles), pal)
                if key not in index:
                    if len(metas) >= MAX_METATILES:
                        return False
                    index[key] = len(metas)
                    metas.append(Metatile(tiles=tiles, palette=pal))
                grid[mr][mc] = index[key]
        self.metatiles = metas
        self.map_meta = grid
        return True

    # ------------------------------------------------------------------ файлы
    def save(self) -> None:
        root = Path(self.root)
        root.mkdir(parents=True, exist_ok=True)
        if self.metatiles:
            self.apply_meta_map()
        else:
            self.derive_metas()
        files = {"tiles": "gfx/tiles.json", "sprites": "gfx/sprites.json", "screen": "gfx/screen.json"}
        if self.metatiles:
            files.update({"metatiles": "gfx/metatiles.json", "map": "gfx/map.json"})
        _write_json(root / "project.json", {
            "format": PROJECT_FORMAT,
            "name": self.name,
            "title": self.title,
            "mirroring": self.mirroring,
            "palette": {"bg": self.palette_bg, "spr": self.palette_spr},
            "files": files,
            "sources": list(self.sources),
        })
        _write_json(root / "gfx" / "tiles.json", _tiles_to_json(self.tiles))
        _write_json(root / "gfx" / "sprites.json", _tiles_to_json(self.sprites))
        _write_json(root / "gfx" / "screen.json", {
            "tiles": self.screen_tiles,
            "palettes": self.screen_palettes,
        })
        if self.metatiles:
            _write_json(root / "gfx" / "metatiles.json", _metatiles_to_json(self.metatiles))
            _write_json(root / "gfx" / "map.json", {
                "cols": META_COLS, "rows": META_ROWS, "metatiles": self.map_meta,
            })

    @classmethod
    def load(cls, root) -> "Project":
        root = Path(root)
        meta = _read_json(root / "project.json")
        if not isinstance(meta, dict):
            raise ProjectError("project.json: ожидается объект")
        files = meta.get("files") or {}
        palette = meta.get("palette") or {}
        proj = cls(
            root=root,
            name=str(meta.get("name") or "game"),
            title=str(meta.get("title") or "My Game"),
            mirroring=str(meta.get("mirroring") or "vertical"),
            sources=[str(s) for s in (meta.get("sources") or ["src/main.s"])],
        )
        if proj.mirroring not in ("vertical", "horizontal"):
            raise ProjectError("project.json: mirroring должен быть 'vertical' или 'horizontal'")
        try:
            proj.palette_bg = _as_rect(palette.get("bg", DEFAULT_BG_PALETTES), 4, 4, 0x3F, 0x3F, "палитра bg")
            proj.palette_spr = _as_rect(palette.get("spr", DEFAULT_SPR_PALETTES), 4, 4, 0x3F, 0x3F, "палитра spr")
        except ProjectError:
            raise
        proj.tiles = _tiles_from_json(_read_json(root / files.get("tiles", "gfx/tiles.json")), "gfx/tiles.json")
        proj.sprites = _tiles_from_json(_read_json(root / files.get("sprites", "gfx/sprites.json")), "gfx/sprites.json")
        screen = _read_json(root / files.get("screen", "gfx/screen.json"))
        proj.screen_tiles = _as_rect(screen.get("tiles", []), SCREEN_ROWS, SCREEN_COLS, 0, 0xFF, "экран: tiles")
        proj.screen_palettes = _as_rect(screen.get("palettes", []), SCREEN_PAL_ROWS, SCREEN_PAL_COLS, 0, 0x03, "экран: palettes")
        meta_path = root / files.get("metatiles", "gfx/metatiles.json")
        map_path = root / files.get("map", "gfx/map.json")
        if meta_path.is_file() and map_path.is_file():
            proj.metatiles = _metatiles_from_json(_read_json(meta_path))
            mdata = _read_json(map_path)
            if not isinstance(mdata, dict):
                raise ProjectError("gfx/map.json: ожидается объект")
            proj.map_meta = _as_rect(mdata.get("metatiles", []), META_ROWS, META_COLS, 0, 0xFF, "карта метатайлов")
            proj.apply_meta_map()
        else:
            proj.derive_metas()          # старый проект без карты: раскладываем экран на метатайлы
        return proj

    # ---------------------------------------------------------------- ассеты
    def nametable(self) -> Nametable:
        nt = Nametable()
        for row in range(SCREEN_ROWS):
            for col in range(SCREEN_COLS):
                nt.put(col, row, self.screen_tiles[row][col])
        for pr in range(SCREEN_PAL_ROWS):
            for pc in range(SCREEN_PAL_COLS):
                nt.set_palette(pc * 2, pr * 2, self.screen_palettes[pr][pc])
        return nt

    def to_assets(self) -> RomAssets:
        if len(self.tiles) > MAX_TILES:
            raise ProjectError(f"фоновых тайлов {len(self.tiles)}, а максимум {MAX_TILES}")
        if len(self.sprites) > MAX_TILES:
            raise ProjectError(f"спрайтовых тайлов {len(self.sprites)}, а максимум {MAX_TILES}")
        bg = b"".join(self.tiles)
        spr = b"".join(self.sprites)
        return RomAssets(
            palette=palette_bytes(self.palette_bg, self.palette_spr),
            bg_chr=bg + bytes(BG_CHR_SIZE - len(bg)),
            spr_chr=spr + bytes(SPR_CHR_SIZE - len(spr)),
            nametable=self.nametable().to_bytes(),
        )


def build_project(project_dir, out_dir=None, *, preview_frames: int = 12, preview: bool = True) -> BuildResult:
    """Загружает проект, собирает ROM и (по умолчанию) превью-кадр в <проект>/build."""
    project = Project.load(Path(project_dir))
    root = Path(project_dir).resolve()
    out = Path(out_dir) if out_dir else root / "build"
    sources = [root / s for s in project.sources]
    for src in sources:
        if not src.is_file():
            raise ProjectError(f"не найден исходник игры: {src}")
    return build_rom(
        project.name, sources, project.to_assets(), out,
        mirroring=project.mirroring, preview_frames=preview_frames, preview=preview,
    )


# ---------------------------------------------------------------------------
# Шаблон стартового проекта («Hello NES»)
# ---------------------------------------------------------------------------
STARTER_BRICK = [
    "22222222",
    "11111111",
    "11111111",
    "11121112",
    "22222222",
    "11111111",
    "11111111",
    "11211121",
]
STARTER_SMILEY = [
    "..1111..",
    ".111111.",
    "12211221",
    "12211221",
    "11111111",
    "12111121",
    "11222211",
    ".111111.",
]
STARTER_TEXT = [
    (2, "NES-DEV-STATION"),
    (5, "HELLO, NES!"),
    (8, "STEP 2: EXE + EDITOR"),
    (11, "6502 + CHR-RAM + NMI"),
    (14, "MAPPER 0 - NROM-256"),
    (17, "SPRITE:"),
]

STARTER_MAIN_ASM = """; ============================================================================
; NES-Dev-Station — стартовый код игры.
; Движок вызывает: GameInit (один раз при старте) и GameUpdate (каждый кадр).
; OAM_BUF — буфер спрайтов: 64 спрайта по 4 байта: Y-1, номер тайла, атрибуты, X.
; ============================================================================

.segment "CODE"

GameInit:
    ; спрайт 0: смайлик (тайл 0 из набора спрайтов, спрайтовая палитра 0)
    lda #147            ; OAM Y = экранный Y - 1
    sta OAM_BUF+0
    lda #$00            ; номер спрайтового тайла
    sta OAM_BUF+1
    lda #$00            ; палитра 0, без отражений, перед фоном
    sta OAM_BUF+2
    lda #120            ; OAM X
    sta OAM_BUF+3
    rts

GameUpdate:
    inc OAM_BUF+3       ; двигаем спрайт вправо на 1 пиксель за кадр
    rts
"""


def make_starter_project(title: str = "My Game", name: str = "mygame", root=".") -> Project:
    """Создаёт модель стартового проекта: текстовый экран, кирпичи и спрайт-смайлик."""
    from .font import FONT

    tiles: list[bytes] = [bytes(16)]                       # тайл 0 — пустой
    index: dict[bytes, int] = {tiles[0]: 0}

    def add_rows(rows) -> int:
        data = tile_from_rows(rows)
        if data not in index:
            index[data] = len(tiles)
            tiles.append(data)
        return index[data]

    brick = add_rows(STARTER_BRICK)
    screen = _blank_grid(SCREEN_ROWS, SCREEN_COLS)
    palettes = _blank_grid(SCREEN_PAL_ROWS, SCREEN_PAL_COLS)
    for row in (0, 29):
        for col in range(SCREEN_COLS):
            screen[row][col] = brick
            palettes[row >> 1][col >> 1] = 1
    for row, text in STARTER_TEXT:
        col = (SCREEN_COLS - len(text)) // 2
        for i, ch in enumerate(text):
            screen[row][col + i] = add_rows(FONT[ch])

    proj = Project(
        root=Path(root),
        name=name,
        title=title,
        palette_bg=[list(p) for p in DEFAULT_BG_PALETTES],
        palette_spr=[list(p) for p in DEFAULT_SPR_PALETTES],
        tiles=tiles,
        sprites=[tile_from_rows(STARTER_SMILEY)],
        screen_tiles=screen,
        screen_palettes=palettes,
    )
    proj.derive_metas()                  # карта метатайлов 16x15 для редактора экрана
    return proj


_CYR_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
}


def safe_name(name: str) -> str:
    """Имя проекта/ROM-файла: латиница (кириллица транслитерируется), цифры, '-' и '_'."""
    out: list[str] = []
    for ch in name.strip().lower():
        if ch in _CYR_TO_LAT:
            out.append(_CYR_TO_LAT[ch])
        elif ch.isascii() and (ch.isalnum() or ch in "-_"):
            out.append(ch)
        else:
            out.append("_")
    s = "".join(out)
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_-") or "game"


def create_starter_project(root, title: str | None = None, name: str | None = None) -> Project:
    """Создаёт на диске готовый проект по шаблону «Hello NES» (с кодом игры)."""
    root = Path(root)
    title = title or root.name or "My Game"
    name = name or safe_name(title)
    proj = make_starter_project(title=title, name=name, root=root)
    proj.save()
    src = root / "src" / "main.s"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(STARTER_MAIN_ASM, encoding="utf-8")
    return proj
