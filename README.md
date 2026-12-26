# NES-Dev-Station

Конструктор, в котором можно нарисовать спрайты и собрать из них игру для настоящей
NES. Своя сборка ROM, встроенный эмулятор для превью и экспорт в `.nes` — без Python
и вообще без установки: скачал, запустил, собрал.

[![GitHub release](https://img.shields.io/github/v/release/shursa/NES-Dev-Station)](https://github.com/shursa/NES-Dev-Station/releases/latest)
[![License](https://img.shields.io/github/license/shursa/NES-Dev-Station)](LICENSE)
[![Build](https://img.shields.io/github/actions/workflow/status/shursa/NES-Dev-Station/build.yml)](https://github.com/shursa/NES-Dev-Station/actions)

![NES-Dev-Station](docs/screenshot.png)

## Что умеет

- рисовать тайлы и спрайты 8×8 — две таблицы по 256 тайлов;
- собирать ROM в один клик: iNES, mapper 0, 32 КБ PRG + CHR-RAM — как у оригинального SMB;
- смотреть, что получилось, во встроенном мини-эмуляторе, прямо в окне, с клавиатуры;
- выгружать готовый `.nes` для Mesen, FCEUX или реальной консоли.

## Скачать

Готовые сборки — на странице [Releases](https://github.com/shursa/NES-Dev-Station/releases/latest):

- **Windows** — `NES-Dev-Station-Setup.exe` (установщик) или портативный `NES-Dev-Station.exe`;
- **macOS** — `NES-Dev-Station-macos`;
- **Linux** — `NES-Dev-Station-linux`.

EXE не подписан, поэтому Windows SmartScreen может спросить подтверждение при первом
запуске — это нормально, жми «Выполнить в любом случае».

## С чего начать

1. Открой приложение и нажми **«Пример Hello (в один клик)»** или **«Создать новый проект»**.
2. Во вкладке **«Спрайты»** перекрась смайлик: левая кнопка мыши — рисовать, правая — стереть.
3. Нажми **«Играть»** (F6) — проект сам сохранится, ROM соберётся и запустится превью.
4. **«Экспорт .nes…»** — сохрани ROM и открой его в эмуляторе или залей на картридж.

## Зачем это

Хочу сделать ремейк Super Mario Bros., а заодно — простой движок, где человек без опыта
соберёт свою игру под NES, не вникая в ассемблер и железо. Ограничения консоли движок
учитывает сам: 2 КБ оперативки, 256 тайлов на таблицу, 64 спрайта, четыре палитры —
ошибиться и сломать ROM сложно.

## Разработка

Чистый Python 3.10+ без внешних зависимостей + ядро на 6502-ассемблере.

```bash
python -m nesdevstation                    # открыть конструктор
python -m nesdevstation build examples/hello   # собрать пример в ROM
python -m unittest discover -s tests -t .      # 72 теста
```

Сборка исполняемых файлов и релиза автоматизирована (`.github/workflows/build.yml`),
локально:

```bash
python -m pip install pyinstaller
python tools/build_exe.py                  # dist/NES-Dev-Station.exe
```

Как устроено внутри — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md),
что дальше по плану — в [docs/ROADMAP.md](docs/ROADMAP.md).

## Лицензия

[MIT](LICENSE)
