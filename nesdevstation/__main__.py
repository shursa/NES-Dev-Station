"""CLI NES-Dev-Station.

Без аргументов (двойной клик по NES-Dev-Station.exe) открывается графический конструктор.

    python -m nesdevstation                      — открыть конструктор
    python -m nesdevstation gui [проект]         — открыть конструктор (сразу с проектом)
    python -m nesdevstation new <папка>          — создать проект из шаблона «Hello NES»
    python -m nesdevstation build <проект> [--out папка] [--frames N]
                                            — собрать ROM + превью
    python -m nesdevstation run <rom.nes> [--frames N] [--png файл.png]
                                            — прокрутить ROM в мини-эмуляторе и сохранить кадр
    python -m nesdevstation selftest [папка]     — самопроверка (создать проект, собрать, выполнить)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .asm6502 import AsmError
from .builder import SCREEN_H, SCREEN_W, frame_to_pixels
from .emulator.nes import NES
from .png import write_png
from .project import ProjectError, build_project, create_starter_project


def _out(*args) -> None:
    """Печать, безопасная для windowed-EXE (у которого может не быть stdout)."""
    try:
        print(*args)
    except Exception:
        pass


def cmd_gui(args) -> int:
    from .gui.app import run
    run(getattr(args, "project", None))
    return 0


def cmd_new(args) -> int:
    root = Path(args.dir)
    if (root / "project.json").exists():
        _out(f"В папке {root} уже есть проект.")
        return 1
    proj = create_starter_project(root, title=args.title, name=args.name)
    _out(f"Создан проект «{proj.title}»: {root.resolve()}")
    _out(f"  тайлов фона: {len(proj.tiles)}, спрайтов: {len(proj.sprites)}")
    _out(f"  собрать: python -m nesdevstation build {root}")
    return 0


def cmd_build(args) -> int:
    out = Path(args.out) if args.out else None
    try:
        res = build_project(Path(args.project), out_dir=out, preview_frames=args.frames)
    except (ProjectError, AsmError, ValueError) as e:
        _out("ОШИБКА СБОРКИ:", e)
        return 1
    syms = res.symbols
    _out(f"ROM:      {res.rom_path} ({len(res.rom)} байт, iNES: 16 + PRG 32768 + CHR-RAM 8192)")
    _out(f"Векторы:  reset=${syms['reset']:04X}, nmi=${syms['nmi']:04X}, irq=${syms['irq']:04X}")
    if res.preview_path:
        _out(f"Превью:   {res.preview_path} (кадр {res.frames_run})")
    return 0


def cmd_run(args) -> int:
    rom_path = Path(args.rom)
    nes = NES(rom_path.read_bytes())
    frame = nes.run_frames(args.frames, render_last=True)
    png = Path(args.png) if args.png else rom_path.with_name(rom_path.stem + "_frame.png")
    write_png(png, SCREEN_W, SCREEN_H, frame_to_pixels(frame))
    colors = sorted(set(frame))
    _out(f"{rom_path.name}: выполнено кадров {args.frames}, mapper {nes.mapper}, "
         f"зеркалирование {nes.mirroring}; цветов на экране: {len(colors)}")
    _out(f"кадр сохранён: {png}")
    return 0


def cmd_selftest(args) -> int:
    from .selftest import run_selftest
    ok, report = run_selftest(args.out)
    _out(report)
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nesdevstation", description="NES-Dev-Station: движок и конструктор для NES")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gui = sub.add_parser("gui", help="открыть графический конструктор")
    p_gui.add_argument("project", nargs="?", help="папка проекта (необязательно)")
    p_gui.set_defaults(func=cmd_gui)

    p_new = sub.add_parser("new", help="создать проект из шаблона")
    p_new.add_argument("dir", help="папка для нового проекта")
    p_new.add_argument("--title", help="название игры")
    p_new.add_argument("--name", help="имя ROM-файла (латиница)")
    p_new.set_defaults(func=cmd_new)

    p_build = sub.add_parser("build", help="собрать проект (ROM + превью)")
    p_build.add_argument("project", help="папка проекта с project.json")
    p_build.add_argument("--out", help="папка для результата (по умолчанию <проект>/build)")
    p_build.add_argument("--frames", type=int, default=12, help="кадров до превью (по умолчанию 12)")
    p_build.set_defaults(func=cmd_build)

    p_run = sub.add_parser("run", help="выполнить ROM в мини-эмуляторе и сохранить кадр")
    p_run.add_argument("rom", help="файл .nes")
    p_run.add_argument("--frames", type=int, default=12, help="сколько кадров прокрутить (по умолчанию 12)")
    p_run.add_argument("--png", help="куда сохранить кадр (по умолчанию <rom>_frame.png)")
    p_run.set_defaults(func=cmd_run)

    p_self = sub.add_parser("selftest", help="самопроверка сборки")
    p_self.add_argument("out", nargs="?", help="рабочая папка для отчёта selftest.txt")
    p_self.set_defaults(func=cmd_selftest)
    return parser


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["gui"]          # двойной клик по EXE — открываем конструктор
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
