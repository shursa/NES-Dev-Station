"""Точка входа для сборки EXE (PyInstaller). Запускает CLI/конструктор NES-Dev-Station."""

import sys

from nesdevstation.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
