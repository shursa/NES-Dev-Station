"""Персонажи NES-Dev-Station: холсты 16×16 / 16×24 / 32×32, кадры, нарезка на тайлы.

Кадр персонажа — сетка пикселей width×height с индексами цвета 0..3
(0 — прозрачный). При синхронизации кадры автоматически режутся на спрайтовые
тайлы 8×8:

* одинаковые тайлы хранятся один раз (дедупликация) — и внутри кадра, и между
  кадрами/персонажами, и с уже нарисованными спрайтовыми тайлами;
* пустые клетки 8×8 ссылаются на общий пустой тайл (чтобы число спрайтов в
  кадре было постоянным);
* тайлы, занятые персонажами, учитываются в общем бюджете «256 спрайтовых
  тайлов» и переиспользуются после правок (пул `character_tiles`).

Для каждого кадра строится метаспрайт — список записей (dy, tile, attr, dx),
который движок рисует процедурой draw_character (см. runtime/engine.s).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .assets import pixels_to_tile

CHAR_SIZES: tuple[tuple[int, int], ...] = ((16, 16), (16, 24), (32, 32))
VALID_SIZES = set(CHAR_SIZES)
MAX_CHARACTERS = 256          # номер персонажа передаётся одним байтом
MAX_FRAMES = 255              # число кадров — один байт в таблице персонажа
TILE_BYTES = 16

_ROW_COLORS = {".": 0, " ": 0, "0": 0, "1": 1, "2": 2, "3": 3}


class CharacterError(ValueError):
    """Ошибка данных персонажа (текст пригоден для показа пользователю)."""


@dataclass
class Character:
    """Персонаж: имя, размер холста, спрайтовая палитра (0..3) и кадры-пиксели."""

    name: str = "hero"
    width: int = 16
    height: int = 16
    palette: int = 0
    frames: list[list[list[int]]] = field(default_factory=list)

    def __post_init__(self):
        self.palette = int(self.palette) & 3
        if not self.frames:
            self.frames = [blank_frame(self.width, self.height)]


def blank_frame(width: int = 16, height: int = 16) -> list[list[int]]:
    """Пустой (прозрачный) кадр width×height."""
    return [[0] * width for _ in range(height)]


def copy_frame(frame) -> list[list[int]]:
    return [list(row) for row in frame]


def copy_character(ch: Character) -> Character:
    return Character(
        name=ch.name, width=ch.width, height=ch.height, palette=ch.palette,
        frames=[copy_frame(f) for f in ch.frames],
    )


def resize_frame(frame, width: int, height: int) -> list[list[int]]:
    """Обрезает или дополняет кадр прозрачными пикселями до width×height."""
    out = blank_frame(width, height)
    for y in range(min(height, len(frame))):
        row = frame[y]
        for x in range(min(width, len(row))):
            out[y][x] = int(row[x]) & 3
    return out


def frame_to_rows(frame) -> list[str]:
    """Кадр -> строки из символов '.', '1', '2', '3' (человекочитаемый JSON)."""
    return ["".join(".123"[int(v) & 3] for v in row) for row in frame]


def frame_from_rows(rows, width: int, height: int) -> list[list[int]]:
    """Строки из символов '.', '1', '2', '3' -> кадр; ошибки -> ValueError."""
    if not isinstance(rows, (list, tuple)) or len(rows) != height:
        raise ValueError(f"кадр должен быть {height} строк по {width} символов")
    out: list[list[int]] = []
    for y, row in enumerate(rows):
        s = str(row)
        if len(s) != width:
            raise ValueError(f"строка {y}: нужно {width} символов, а не {len(s)}")
        try:
            out.append([_ROW_COLORS[ch] for ch in s])
        except KeyError as e:
            raise ValueError(f"строка {y}: неизвестный символ {e.args[0]!r} (можно '.', '1', '2', '3')") from None
    return out


def frame_tile_bytes(frame) -> list[bytes]:
    """Все клетки 8×8 кадра (по строкам, слева направо) -> 16-байтовые тайлы."""
    height = len(frame)
    width = len(frame[0]) if height else 0
    out: list[bytes] = []
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            out.append(pixels_to_tile([frame[ty + r][tx:tx + 8] for r in range(8)]))
    return out


def _validate_character(ch: Character, idx: int) -> None:
    where = f"персонаж {idx} («{ch.name}»)"
    if (ch.width, ch.height) not in VALID_SIZES:
        raise CharacterError(f"{where}: размер {ch.width}×{ch.height} не поддерживается "
                             f"(можно 16×16, 16×24, 32×32)")
    if not ch.frames:
        raise CharacterError(f"{where}: нет ни одного кадра")
    if len(ch.frames) > MAX_FRAMES:
        raise CharacterError(f"{where}: кадров {len(ch.frames)}, а максимум {MAX_FRAMES}")
    for fi, frame in enumerate(ch.frames):
        if len(frame) != ch.height or any(len(row) != ch.width for row in frame):
            raise CharacterError(f"{where}, кадр {fi}: ожидается {ch.width}×{ch.height} пикселей")


def sync_tiles(
    sprites: list[bytes],
    owned,
    characters: list[Character],
    max_tiles: int = 256,
) -> tuple[list[bytes], list[int], dict[bytes, int]]:
    """Пересобирает спрайтовые тайлы под текущие кадры персонажей.

    Возвращает (новый список спрайтовых тайлов, новый пул тайлов персонажей,
    карту «байты тайла -> номер тайла»). Исходный список `sprites` не меняется.
    Бросает CharacterError, если тайлов не хватает или данные некорректны.
    """
    if len(characters) > MAX_CHARACTERS:
        raise CharacterError(f"Персонажей {len(characters)}, а максимум {MAX_CHARACTERS}.")
    for i, ch in enumerate(characters):
        _validate_character(ch, i)

    blank = bytes(TILE_BYTES)
    # 1. Какие тайлы нужны (в порядке появления, без повторов).
    needed: list[bytes] = []
    seen: set[bytes] = set()
    for ch in characters:
        for frame in ch.frames:
            for tile in frame_tile_bytes(frame):
                if tile != blank and tile not in seen:
                    seen.add(tile)
                    needed.append(tile)
    if characters:
        needed.append(blank)          # пустой тайл — последним (клетки без рисунка прозрачны)

    owned_in = {int(i) for i in owned if isinstance(i, int) and 0 <= i < len(sprites)}

    # 2. Сначала переиспользуем подходящие тайлы, нарисованные вручную (не из пула).
    existing: dict[bytes, list[int]] = {}
    for i, data in enumerate(sprites):
        if i not in owned_in:
            existing.setdefault(data, []).append(i)

    assigned: dict[bytes, int] = {}
    taken: set[int] = set()
    pending: list[bytes] = []
    for data in needed:
        slots = existing.get(data)
        if slots:
            assigned[data] = slots[0]
            taken.add(slots[0])
        else:
            pending.append(data)

    # 3. Свободные слоты пула: сначала те, где уже лежит нужный тайл (повторная
    #    синхронизация без изменений ничего не двигает), затем любые свободные.
    free_slots = sorted(i for i in owned_in if i not in taken)
    still: list[bytes] = []
    for data in pending:
        match = next((i for i in free_slots if sprites[i] == data), None)
        if match is None:
            still.append(data)
        else:
            assigned[data] = match
            taken.add(match)
            free_slots.remove(match)

    out = list(sprites)
    allocated: set[int] = set(taken & owned_in)
    for k, data in enumerate(still):
        if free_slots:
            slot = free_slots.pop(0)
        else:
            if len(out) >= max_tiles:
                raise CharacterError(
                    f"Не хватает спрайтовых тайлов: занято {len(out)} из {max_tiles}, "
                    f"а новым клеткам персонажа нужно ещё {len(still) - k}. "
                    "Уменьшите число кадров или размер персонажа."
                )
            slot = len(out)
            out.append(blank)
        out[slot] = data
        assigned[data] = slot
        allocated.add(slot)

    # 4. Ненужные слоты пула очищаем; хвостовые — выбрасываем из таблицы.
    for slot in free_slots:
        out[slot] = blank
    while out and (len(out) - 1) in free_slots:
        out.pop()
        free_slots.remove(len(out))

    new_owned = sorted(allocated | set(free_slots))
    return out, new_owned, assigned


def frame_metasprite(frame, palette: int, tile_map: dict[bytes, int]) -> list[tuple[int, int, int, int]]:
    """Кадр -> записи метаспрайта (dy, tile, attr, dx) для всех клеток 8×8."""
    height = len(frame)
    width = len(frame[0]) if height else 0
    attr = int(palette) & 3
    out: list[tuple[int, int, int, int]] = []
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            cell = [frame[ty + r][tx:tx + 8] for r in range(8)]
            out.append((ty, tile_map[pixels_to_tile(cell)], attr, tx))
    return out


def characters_to_json(characters: list[Character], owned) -> dict:
    """Персонажи -> данные gfx/characters.json."""
    return {
        "owned_tiles": [int(i) for i in owned],
        "characters": [
            {
                "name": ch.name,
                "size": [ch.width, ch.height],
                "palette": int(ch.palette) & 3,
                "frames": [frame_to_rows(f) for f in ch.frames],
            }
            for ch in characters
        ],
    }


def characters_from_json(data) -> tuple[list[Character], list[int]]:
    """gfx/characters.json -> (персонажи, пул тайлов); ошибки -> ValueError."""
    if not isinstance(data, dict):
        raise ValueError("ожидается объект")
    raw_chars = data.get("characters") or []
    if not isinstance(raw_chars, list):
        raise ValueError("'characters' должен быть списком")
    if len(raw_chars) > MAX_CHARACTERS:
        raise ValueError(f"персонажей {len(raw_chars)}, а максимум {MAX_CHARACTERS}")
    characters: list[Character] = []
    for i, item in enumerate(raw_chars):
        if not isinstance(item, dict):
            raise ValueError(f"персонаж {i}: ожидается объект")
        size = item.get("size", [16, 16])
        try:
            width, height = int(size[0]), int(size[1])
        except (TypeError, ValueError, IndexError):
            raise ValueError(f"персонаж {i}: некорректный размер {size!r}") from None
        if (width, height) not in VALID_SIZES:
            raise ValueError(f"персонаж {i}: размер {width}×{height} не поддерживается "
                             "(можно 16×16, 16×24, 32×32)")
        try:
            palette = int(item.get("palette", 0)) & 3
        except (TypeError, ValueError):
            raise ValueError(f"персонаж {i}: палитра должна быть числом 0..3") from None
        raw_frames = item.get("frames") or []
        if not isinstance(raw_frames, list) or not raw_frames:
            raise ValueError(f"персонаж {i}: нет кадров")
        if len(raw_frames) > MAX_FRAMES:
            raise ValueError(f"персонаж {i}: кадров {len(raw_frames)}, а максимум {MAX_FRAMES}")
        frames: list[list[list[int]]] = []
        for fi, rows in enumerate(raw_frames):
            try:
                frames.append(frame_from_rows(rows, width, height))
            except ValueError as e:
                raise ValueError(f"персонаж {i}, кадр {fi}: {e}") from None
        name = str(item.get("name") or "").strip() or f"Персонаж {i + 1}"
        characters.append(Character(name=name, width=width, height=height, palette=palette, frames=frames))
    raw_owned = data.get("owned_tiles") or []
    if not isinstance(raw_owned, list):
        raise ValueError("'owned_tiles' должен быть списком")
    owned: list[int] = []
    for v in raw_owned:
        try:
            idx = int(v)
        except (TypeError, ValueError):
            raise ValueError("'owned_tiles': номера тайлов должны быть числами") from None
        if 0 <= idx < 256:
            owned.append(idx)
    return characters, owned


def characters_to_asm(
    characters: list[Character],
    meta: list[list[list[tuple[int, int, int, int]]]],
    ids: list[str],
) -> str:
    """Генерирует таблицы персонажей для assets.s (сегмент DATA).

    Формат:
        CharCount = N
        CharTable:  .word Char_<id>          ; по слову на персонажа
        Char_<id>:  .byte K                  ; число кадров
                    .word Char_<id>_0, ...
        Char_<id>_<f>: .byte M               ; число спрайтов в кадре
                    .byte dy, tile, attr, dx ; M записей
    """
    lines = ["; ---- Персонажи (сгенерировано из gfx/characters.json) ----",
             f"CharCount = {len(characters)}", "CharTable:"]
    if not characters:
        lines.append("    .byte $00                  ; в проекте нет персонажей")
        return "\n".join(lines) + "\n"
    for i, ch in enumerate(characters):
        lines.append(f"    .word Char_{ids[i]}".ljust(30) + f"; {ch.name} ({ch.width}x{ch.height})")
    for i, ch in enumerate(characters):
        ident = f"Char_{ids[i]}"
        lines.append("")
        lines.append(f"{ident}:")
        lines.append(f"    .byte {len(ch.frames)}".ljust(30) + f"; кадров: {len(ch.frames)}")
        for fi in range(len(ch.frames)):
            lines.append(f"    .word {ident}_{fi}")
        for fi, entries in enumerate(meta[i]):
            lines.append("")
            lines.append(f"{ident}_{fi}:")
            lines.append(f"    .byte {len(entries)}".ljust(30)
                         + f"; спрайтов: {len(entries)}, палитра: {ch.palette}")
            for dy, tile, attr, dx in entries:
                lines.append(f"    .byte {dy}, {tile}, {attr}, {dx}".ljust(30) + "; dy, tile, attr, dx")
    return "\n".join(lines) + "\n"
