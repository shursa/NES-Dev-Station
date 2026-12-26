# NES-Dev-Station

Конструктор игр для NES (Nintendo Entertainment System). Рисуешь спрайты мышкой,
жмёшь «Играть» — получаешь ROM-файл `.nes`, который запускается в эмуляторе и на
настоящей приставке.

Проект вырос из желания сделать ремейк Super Mario Bros. и обойтись без
ассемблера: движок, сборщик ROM и эмулятор для превью уже внутри.

![Скриншот](docs/screenshot.png)

## Скачать

Сборки лежат в [Releases](https://github.com/shursa/NES-Dev-Station/releases/latest):

- **Windows** — `NES-Dev-Station-Setup.exe` (установщик) или `NES-Dev-Station-windows.exe` (портативный, без установки);
- **macOS** — `NES-Dev-Station-macos.zip` (распаковать и открыть `NES-Dev-Station.app`);
- **Linux** — `NES-Dev-Station-linux` (`chmod +x` и запустить).

Python ставить не нужно — всё упаковано в один файл. Сборки без подписи, поэтому
Windows SmartScreen или Gatekeeper при первом запуске могут спросить подтверждение.

## Что умеет

- редактор тайлов и спрайтов 8×8;
- редактор палитр: 4 фоновые и 4 спрайтовые палитры, 64 цвета NES;
- сборка ROM в один клик (iNES, mapper 0, NROM-256 — 32 КБ PRG + CHR-RAM);
- встроенный эмулятор: можно сразу поиграть в своё творение с клавиатуры;
- экспорт `.nes` для Mesen, FCEUX, картриджа или реальной консоли.

## Как начать

1. Запусти приложение и выбери «Пример Hello» или «Новый проект».
2. Во вкладке «Спрайты» порисуй тайлы (ЛКМ — рисовать, ПКМ — стирать).
3. Во вкладке «Палитры» перекрась цвета: выбери ячейку палитры и кликни цвет из таблицы 64 цветов NES.
4. Нажми «Играть» (F6) — проект сохранится, ROM соберётся и запустится.
5. «Экспорт .nes…» — получить готовый файл.

## Для разработчиков

Нужен только Python 3.10+ (стандартная библиотека, без зависимостей):

```bash
python -m nesdevstation                        # запустить конструктор
python -m nesdevstation build examples/hello   # собрать пример в hello.nes
python -m unittest discover -s tests -t .      # тесты
```

Собрать EXE (PyInstaller): `python tools/build_exe.py`.

Архитектура — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), планы — в [docs/ROADMAP.md](docs/ROADMAP.md).

## Лицензия

MIT — делай что хочешь, [LICENSE](LICENSE).
