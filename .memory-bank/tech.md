# Техника

## Стек
Python 3.12+, requests, numpy, scipy (`linear_sum_assignment`), numba (BFS на больших сетках); по необходимости ortools (CP-SAT, routing), optuna (подбор весов). Зависимости в `requirements.txt`, окружение `.venv`.

## Архитектура
Подробно — `docs/architecture.md`. Коротко:
- `bot/core/` — клиент (`client.py`), запись тиков (`recorder.py`). Общие для всех игр.
- `bot/strategies/` — общие алгоритмы (поиск на сетке 2D/3D).
- `bot/games/<game>/` — адаптер API (`api.py`, вся схема полей тут), стратегии (`strategies.py`, реестр `STRATEGIES`), запуск (`run.py`).
- `bench/report.py` — сравнение стратегий по `runs/`.
- `prompts/improve.md` + `scripts/improve_loop.sh` — ночной цикл самоулучшения.
- `docs/knowledge/` — база знаний по алгоритмам и источникам.

## Команды и окружение
`.env` (не в git): `DATS_TOKEN`, `DATS_BASE_URL` (HTTP быстрее HTTPS, так советуют организаторы), `DATS_AUTH_HEADER` (`X-Auth-Token`). Шаблон — `.env.example`.
Команды — в `AGENTS.md`.

## Перенос DatsEscape

Супервизор на маке выбирает самый старший тег v* по номеру и распаковывает его в .live/. Код main может опережать тег. Сжатые записи доступны через bench.round_summary. В реплее карта восстанавливается по реально отправленным командам соседних ходов. Временный наблюдатель Astra жил вне репозитория и остановлен. scripts/codex_watch.sh реагирует только на owner codex. Настройки CLI, .env и .venv локальные. Начинать с [progress.md](progress.md) и docs/handoff.md. В логах Windows код тега указан в params.build.
