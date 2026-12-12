# datsescape

Бот команды для онлайн-геймтона DatsEscape (DatsTeam, 11–12 декабря 2026). Программа в цикле получает состояние игры по HTTP JSON API, считает ходы алгоритмом и отправляет их на сервер. Цель — 1-е место в финальных раундах.

Правила и API: `docs/datsescape-rules.md` (пересказ), оригиналы — `docs/datsescape/DatsEscape.pdf` и `docs/datsescape/openapi.yml`. Суть: отряд из 10 мышей в круглом лабиринте с туманом войны собирает монеты и эвакуирует их в центр, ход 1,5 с, 900 ходов, лимит 3 запроса в секунду. Какие алгоритмы берём под эту механику — `docs/knowledge/datsescape-scope.md`.

## Память проекта
Контекст лежит в `.memory-bank/`, начни с `index.md`:
- `product.md` — цель, признак готовности;
- `tech.md` — стек, архитектура, команды;
- `progress.md` — что сделано, что дальше, блокеры;
- `decisions.md` — принятые решения и почему.

Регламент и расписание — `docs/hackathon.md`. Алгоритмы и источники — `docs/knowledge/README.md`.

После заметной работы обнови `progress.md`, новые решения запиши в `decisions.md` (скилл `/mb-update`).

## Команды
- Установка: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- Токен: `cp .env.example .env`, вписать токен в `.env`.
- Бот DatsEscape: `.venv/bin/python -m bot.games.datsescape.run --strategy explore` (`--dry` — только проверить связь и расписание)
- Ночью конвейер ведёт один оркестратор за раз — Claude, Astra или Codex, смена передаётся коммитом `handoff:` по `docs/handoff.md`; кто ведёт сейчас — строка `owner:` там же.
- Ночью: `scripts/bot_supervisor.sh` (бот по раунду на процесс, стратегия из `bot/games/datsescape/CHAMPION`), конвейер улучшений — `prompts/orchestrator.md` (оркестратор) и `prompts/improve.md` (итерация), журнал — `docs/night-log.md`.
- Сводка прогона: `.venv/bin/python -m bench.round_summary [runs/<run>]`; лидерборд: `.venv/bin/python -m bench.leaderboard --team "<команда>"`; проверка стратегии на записях: `.venv/bin/python -m bench.replay_check`
- Тренировочный бот Snake3D: `.venv/bin/python -m bot.games.snake3d.run --strategy greedy`
- Логи раундов в git (для визуализатора и симулятора): `scripts/push_runs.sh 600` пушит сжатые `runs/*/ticks.jsonl.gz` каждые 10 минут; читать: `gzip -dc runs/<run>/ticks.jsonl.gz`
- Сравнение стратегий по логам: `.venv/bin/python -m bench.report`
- Тесты: `.venv/bin/python -m pytest -q`

## Готово, когда
- В игре: бот DatsEscape стабильно ходит каждый тик без ошибок API, а у каждой новой стратегии есть измеренный счёт против текущей лучшей.

## Ограничения
- Токен команды только в `.env`. Регламент прямо запрещает публиковать его в репозиториях, а повторно он не выдаётся. Репо приватное (решения не утекают к соперникам), но токен в git всё равно не кладём.
- Тестовые и финальные раунды идут на разных серверах. Перед финалом меняем `DATS_BASE_URL` на финальный.
- Стратегию меняем, только если её счёт измерен и лучше текущей; без замера не выкатываем на финал.
- Не больше 3 запросов в секунду на токен (лимит из правил). Клиент держит его через `rate_limit=3`; второй процесс с тем же токеном делит этот лимит, поэтому параллельно с ботом на одном токене ничего не запускаем.
