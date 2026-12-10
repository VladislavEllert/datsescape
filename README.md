# datsescape

Бот команды для онлайн-геймтона [DatsEscape](https://gamethon.datsteam.dev/datsescape) (DatsTeam, 11–12 декабря 2026). Цель — первое место.

Правила, API и механика игры появятся в чате 11.12 в 18:00 MSK. Сейчас тут фундамент: HTTP-клиент, запись тиков, общий поиск на сетке, тренировочный бот Snake3D, сравнение стратегий, ночной цикл самоулучшения и база знаний по алгоритмам.

## Быстрый старт

```bash
git clone git@github.com:VladislavEllert/datsescape.git && cd datsescape
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # вписать токен (получить у капитана лично, в git не коммитить)
.venv/bin/python -m pytest -q
.venv/bin/python -m bot.games.snake3d.run --dry        # проверить связь с Snake3D
.venv/bin/python -m bot.games.snake3d.run --strategy greedy --ticks 300
.venv/bin/python -m bench.report
```

## Что где

| Путь | Что |
|---|---|
| [docs/hackathon.md](docs/hackathon.md) | Регламент, расписание в MSK/UTC/CET/PT, чек-лист перед стартом |
| [docs/architecture.md](docs/architecture.md) | Архитектура бота, ночной цикл, план на момент выхода API |
| [docs/past-api-pattern.md](docs/past-api-pattern.md) | Как устроены API прошлых геймтонов (DatsBlack) |
| [docs/tasks/](docs/tasks/) | Текущие задачи участников (Андрей: обкатка конвейера на Snake3D) |
| [docs/knowledge/](docs/knowledge/README.md) | База знаний: тип задачи → алгоритм → библиотека, источники, прошлые геймтоны, ночной цикл, проверенные сниппеты (`snippets/*.py` запускаются как самотесты) |
| `bot/core/` | Клиент API и запись тиков в `runs/` |
| `bot/strategies/` | Общие алгоритмы (BFS/поиск пути на 2D/3D сетке) |
| `bot/games/snake3d/` | Тренировочная игра: адаптер, стратегии, запуск |
| `bench/report.py` | Таблица «стратегия → очки за тик, ошибки, время расчёта» |
| `prompts/improve.md`, `scripts/improve_loop.sh` | Задание и цикл для ночного агента самоулучшения |
| `AGENTS.md`, `.memory-bank/` | Контекст для агентов (Claude Code, Codex) |

## Правила команды
- Токен только в `.env`. Регламент запрещает публиковать его, повторно не выдаётся.
- Новая стратегия — новый ключ в `STRATEGIES`, в бой идёт только после замера против текущей.
- Решения пишем в `.memory-bank/decisions.md`, состояние — в `progress.md`.
