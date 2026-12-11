#!/usr/bin/env bash
# Держит бота DatsEscape живым всю ночь: один процесс бота = один раунд.
# После раунда пушит логи и запускает бота заново, поэтому новая версия стратегии
# (код + bot/games/datsescape/CHAMPION) подхватывается со следующего раунда без ручного перезапуска.
#   nohup scripts/bot_supervisor.sh > logs/supervisor.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
mkdir -p logs
while true; do
  echo "$(date '+%F %T') старт бота: $(cat bot/games/datsescape/CHAMPION) @ $(git rev-parse --short HEAD)"
  PYTHONUNBUFFERED=1 .venv/bin/python -m bot.games.datsescape.run --exit-on-round-end >> logs/bot.log 2>&1
  echo "$(date '+%F %T') бот вышел с кодом $?"
  scripts/push_runs.sh
  sleep 5
done
