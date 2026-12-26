"""Самопроверка сборки (используется для проверки собранного EXE без GUI).

Создаёт проект из шаблона, собирает ROM, запускает его в мини-эмуляторе и
проверяет, что экран и спрайт на месте, а спрайт движется. Результат пишется
в файл selftest.txt (удобно для windowed-EXE, у которого нет консоли).
"""

from __future__ import annotations

import tempfile
import traceback
from pathlib import Path

from .emulator.nes import NES
from .project import build_project, create_starter_project


def run_selftest(out_dir=None) -> tuple[bool, str]:
    work = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="nesdevstation_selftest_"))
    lines = ["NES-Dev-Station selftest"]
    ok = False
    try:
        work.mkdir(parents=True, exist_ok=True)
        proj_dir = work / "demo"
        create_starter_project(proj_dir, title="Selftest", name="selftest")
        res = build_project(proj_dir, preview_frames=12)
        lines.append(f"project: {proj_dir}")
        lines.append(f"rom: {res.rom_path} ({len(res.rom)} bytes)")
        assert len(res.rom) == 16 + 32768, "неверный размер ROM"
        assert res.rom[:4] == b"NES\x1a", "нет сигнатуры iNES"
        assert res.preview_path and res.preview_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "превью не PNG"

        f1 = NES(res.rom).run_frames(12)
        yellow = [i for i, c in enumerate(f1) if c == 0x28]
        assert yellow, "спрайт-смайлик не найден на экране"
        x1 = min(i % 256 for i in yellow)
        white = sum(1 for c in f1 if c == 0x30)
        assert white > 1000, "текст не отрисован"
        f2 = NES(res.rom).run_frames(18)
        yellow2 = [i for i, c in enumerate(f2) if c == 0x28]
        x2 = min(i % 256 for i in yellow2)
        assert x2 - x1 == 6, f"спрайт не движется: {x1} -> {x2}"
        lines.append(f"frame12: sprite_x={x1}, white_pixels={white}")
        lines.append(f"frame18: sprite_x={x2} (+6 px за 6 кадров)")
        lines.append("RESULT: OK")
        ok = True
    except Exception:
        lines.append(traceback.format_exc())
        lines.append("RESULT: FAIL")
    report = "\n".join(lines) + "\n"
    try:
        (work / "selftest.txt").write_text(report, encoding="utf-8")
    except OSError:
        pass
    return ok, report
