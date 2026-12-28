"""Сборка исполняемого файла NES-Dev-Station (PyInstaller).

Один файл, без окна консоли. Работает на Windows, macOS и Linux
(на macOS/Linux результат — бинарник без расширения .exe).

Запуск:   python tools/build_exe.py [--name NES-Dev-Station] [--onedir]
Нужен пакет pyinstaller:  python -m pip install pyinstaller
Результат: dist/NES-Dev-Station(.exe)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_icon import make_ico  # noqa: E402

IS_WINDOWS = sys.platform.startswith("win")
IS_MACOS = sys.platform == "darwin"


def main(argv=None) -> int:
    # GitHub-раннеры (и старые консоли) могут быть в cp1252 — иначе крашится print с кириллицей.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    ap = argparse.ArgumentParser(description="Сборка исполняемого файла NES-Dev-Station")
    ap.add_argument("--name", default="NES-Dev-Station", help="имя исполняемого файла")
    ap.add_argument("--onedir", action="store_true", help="папка с exe вместо одного файла (стартует быстрее)")
    args = ap.parse_args(argv)

    work = ROOT / "build" / "pyinstaller"
    dist = ROOT / "dist"

    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onedir" if args.onedir else "--onefile",
        "--name", args.name,
    ]
    if IS_WINDOWS or IS_MACOS:
        cmd += ["--windowed"]
    if IS_WINDOWS:
        icon = make_ico(ROOT / "assets" / "icon.ico")
        cmd += ["--icon", str(icon)]
    cmd += [
        "--add-data", f"{ROOT / 'runtime'}{os.pathsep}runtime",
        "--hidden-import", "nesdevstation.gui.app",
        "--hidden-import", "nesdevstation.gui.sprite_editor",
        "--hidden-import", "nesdevstation.gui.character_editor",
        "--hidden-import", "nesdevstation.gui.palette_editor",
        "--hidden-import", "nesdevstation.gui.screen_editor",
        "--exclude-module", "unittest",
        "--distpath", str(dist), "--workpath", str(work), "--specpath", str(work),
        str(ROOT / "launcher.py"),
    ]
    print("PyInstaller:", " ".join(cmd))
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    subprocess.run(cmd, check=True, cwd=str(ROOT), env=env)

    suffix = ".exe" if IS_WINDOWS else ""
    exe = dist / (f"{args.name}/{args.name}{suffix}" if args.onedir else f"{args.name}{suffix}")
    if not exe.is_file():
        print("ОШИБКА: исполняемый файл не найден:", exe, file=sys.stderr)
        return 1
    print(f"ГОТОВО: {exe}  ({exe.stat().st_size / 1024 / 1024:.1f} МБ)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
