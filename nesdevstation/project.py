"""Формат проекта NES-Dev-Station.

Проект — это папка:

    project.json        метаданные, палитры, список исходников
    gfx/tiles.json      фоновые тайлы 8x8 (таблица шаблонов $0000, до 256 шт.)
    gfx/sprites.json    спрайтовые тайлы 8x8 (таблица шаблонов $1000, до 256 шт.)
    gfx/screen.json     стартовый экран: 30x32 номеров тайлов + палитры 15x16
                        (палитра на каждую область 2x2 тайла)
    gfx/metatiles.json  метатайлы 16x16 (4 фоновых тайла + палитра)
    gfx/map.json        карта 16x15 метатайлов
    gfx/characters.json персонажи: кадры-пиксели, размер, палитра (необязательный)
    src/main.s          код игры (GameInit, GameUpdate)

Тайлы хранятся в человекочитаемом виде: 8 строк по 8 символов
('.' — цвет 0, '1'..'3' — цвета 1..3). Палитры — 4 фоновые и 4 спрайтовые
по 4 цвета (индексы цветов NES 0..63). Кадры персонажей при сохранении
автоматически режутся на спрайтовые тайлы 8x8 (см. characters.py).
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
from .characters import (
    Character,
    CharacterError,
    characters_from_json,
    characters_to_asm,
    characters_to_json,
    frame_from_rows,
    frame_metasprite,
    sync_tiles,
)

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
    characters: list[Character] = field(default_factory=list)
    character_tiles: list[int] = field(default_factory=list)   # пул спрайтовых тайлов персонажей
    character_meta: list = field(default_factory=list)         # метаспрайты (строятся при синхронизации)
    sources: list[str] = field(default_factory=lambda: ["src/main.s"])

    # ------------------------------------------------------------- персонажи
    def sync_character_tiles(self) -> None:
        """Пересобирает спрайтовые тайлы и метаспрайты по кадрам персонажей.

        Тайлы персонажей живут в общем наборе `sprites` (таблица шаблонов $1000),
        одинаковые клетки 8x8 хранятся один раз, пустые ссылаются на пустой тайл.
        Бросает ProjectError, если тайлов не хватает или кадры некорректны.
        """
        try:
            sprites, owned, tile_map = sync_tiles(
                self.sprites, self.character_tiles, self.characters, MAX_TILES)
        except CharacterError as e:
            raise ProjectError(str(e)) from None
        meta = [
            [frame_metasprite(frame, ch.palette, tile_map) for frame in ch.frames]
            for ch in self.characters
        ]
        self.sprites = sprites
        self.character_tiles = owned
        self.character_meta = meta

    def character_tile_use(self) -> dict[int, list[tuple[int, int]]]:
        """Какие тайлы заняты персонажами: тайл -> [(персонаж, кадр), ...]."""
        use: dict[int, list[tuple[int, int]]] = {}
        for ci, frames in enumerate(self.character_meta):
            for fi, entries in enumerate(frames):
                for _dy, tile, _attr, _dx in entries:
                    use.setdefault(tile, [])
                    if (ci, fi) not in use[tile]:
                        use[tile].append((ci, fi))
        return use

    def characters_asm(self) -> str:
        """Таблицы персонажей для assets.s (CharCount, CharTable, кадры)."""
        return characters_to_asm(self.characters, self.character_meta, _character_ids(self.characters))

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
        self.sync_character_tiles()
        files = {"tiles": "gfx/tiles.json", "sprites": "gfx/sprites.json", "screen": "gfx/screen.json"}
        if self.metatiles:
            files.update({"metatiles": "gfx/metatiles.json", "map": "gfx/map.json"})
        char_path = root / "gfx" / "characters.json"
        if self.characters:
            files["characters"] = "gfx/characters.json"
        else:
            try:
                char_path.unlink()
            except OSError:
                pass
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
        if self.characters:
            _write_json(char_path, characters_to_json(self.characters, self.character_tiles))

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
        char_path = root / files.get("characters", "gfx/characters.json")
        if "characters" in files or char_path.is_file():
            data = _read_json(char_path)
            try:
                proj.characters, proj.character_tiles = characters_from_json(data)
            except ValueError as e:
                raise ProjectError(f"gfx/characters.json: {e}") from None
        proj.sync_character_tiles()      # тайлы персонажей всегда соответствуют кадрам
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
        self.sync_character_tiles()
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
            characters_asm=self.characters_asm(),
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
# Стартовый персонаж «hero»: 16x16, два кадра (ноги врозь / ноги вместе).
# Цвета: 1 — красный (кепка, одежда), 2 — белый (глаза), 3 — жёлтый (лицо, руки);
# палитра 1 спрайтов: $0F, $16, $30, $28.
STARTER_HERO_FRAME_0 = [
    "................",
    ".....111111.....",
    "....11111111....",
    "....11111111....",
    "....33333333....",
    "....32233223....",
    "....33333333....",
    ".....333333.....",
    "....11111111....",
    "...3311111133...",
    "...3311111133...",
    "....11111111....",
    "....111..111....",
    "....111..111....",
    "....111..111....",
    "...1111..1111...",
]
STARTER_HERO_FRAME_1 = STARTER_HERO_FRAME_0[:12] + [
    ".....111111.....",
    ".....111111.....",
    "......1111......",
    ".....111111.....",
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
;
; В проекте есть персонаж «hero» (16x16, 2 кадра). Конструктор сам собирает
; его таблицы в DATA: CharCount, CharTable, Char_hero_0, Char_hero_1.
; Рисуем героя спрайтами процедурой движка draw_character (см. nes.inc).
; ============================================================================

.segment "CODE"

player_x   = $80        ; экранный X героя (левый верхний угол)
player_y   = $81        ; экранный Y героя
anim_frame = $82        ; номер кадра анимации

GameInit:
    lda #120            ; ставим героя под надписью SPRITE:
    sta player_x
    lda #148
    sta player_y
    lda #$00
    sta anim_frame
    jsr draw_player
    rts

GameUpdate:
    inc player_x        ; двигаем героя вправо на 1 пиксель за кадр
    lda frame_count     ; каждые 8 кадров — следующий кадр анимации
    lsr a
    lsr a
    lsr a
    sta anim_frame
    jsr draw_player
    rts

; Нарисовать героя (персонаж 0) в слотах OAM, начиная с нулевого.
draw_player:
    lda #CharCount
    beq @done           ; в проекте нет персонажей — рисовать нечего
    lda player_x
    sta ms_x
    lda player_y
    sta ms_y
    lda #$00
    sta ms_slot         ; первый слот OAM
    lda anim_frame
    sta ms_frame        ; draw_character сам возьмёт кадр по модулю
    lda #$00            ; персонаж 0 — hero
    jsr draw_character
@done:
    rts
"""


def _character_ids(characters) -> list[str]:
    """Уникальные ASCII-идентификаторы персонажей для меток ассемблера."""
    used: set[str] = set()
    out: list[str] = []
    for ch in characters:
        base = safe_name(ch.name).replace("-", "_")
        if not base or base[0].isdigit():
            base = "char_" + base
        cand = base
        n = 2
        while cand in used:
            cand = f"{base}_{n}"
            n += 1
        used.add(cand)
        out.append(cand)
    return out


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

    hero = Character(
        name="hero", width=16, height=16, palette=1,
        frames=[frame_from_rows(STARTER_HERO_FRAME_0, 16, 16),
                frame_from_rows(STARTER_HERO_FRAME_1, 16, 16)],
    )
    proj = Project(
        root=Path(root),
        name=name,
        title=title,
        palette_bg=[list(p) for p in DEFAULT_BG_PALETTES],
        palette_spr=[list(p) for p in DEFAULT_SPR_PALETTES],
        tiles=tiles,
        sprites=[],
        screen_tiles=screen,
        screen_palettes=palettes,
        characters=[hero],
    )
    proj.derive_metas()                  # карта метатайлов 16x15 для редактора экрана
    proj.sync_character_tiles()          # герой -> спрайтовые тайлы и метаспрайты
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
