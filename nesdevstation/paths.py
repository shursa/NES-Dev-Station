"""Пути к ресурсам движка. Работают и из исходников, и из собранного EXE (PyInstaller)."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """True, если код выполняется из собранного EXE."""
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """Корень ресурсов: папка репозитория или временная папка распаковки onefile-EXE."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


ENGINE_ROOT = resource_root()
RUNTIME_DIR = ENGINE_ROOT / "runtime"
