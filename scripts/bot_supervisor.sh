#!/usr/bin/env bash
# Держит бота DatsEscape живым всю ночь: один процесс бота = один раунд.
# Бот играет только из последнего тега v* (проверенная выкатка), а не из рабочей папки:
# там в это время может работать итерация, и недописанный код не должен попасть в раунд.
# Перед каждым раундом код тега выкладывается в .live/<тег>/ (git archive), бот запускается
# оттуда; .env и runs/ остаются в корне репо. После раунда пушит логи.
#   nohup scripts/bot_supervisor.sh >> logs/supervisor.log 2>&1 &
set -u
cd "$(dirname "$0")/.."
ROOT=$(pwd -P)
mkdir -p logs .live

# Если бот прошлого супервизора ещё доигрывает раунд, ждём его, чтобы не было двух процессов на токене.
if pgrep -f "bot.games.datsescape.run" > /dev/null; then
  echo "$(date '+%F %T') жду, пока доиграет бот прошлого супервизора"
  while pgrep -f "bot.games.datsescape.run" > /dev/null; do sleep 5; done
  scripts/push_runs.sh
fi

while true; do
  TAG=$(git tag -l 'v*' --sort=-v:refname | head -1)
  LIVE="$ROOT/.live/$TAG"
  if [ ! -d "$LIVE/bot" ]; then
    rm -rf "$LIVE.tmp" && mkdir -p "$LIVE.tmp" \
      && git archive "$TAG" bot | tar -x -C "$LIVE.tmp" \
      && mv "$LIVE.tmp" "$LIVE"
  fi
  echo "$(date '+%F %T') старт бота: $(cat "$LIVE/bot/games/datsescape/CHAMPION") @ $TAG ($(git rev-parse --short "$TAG^{commit}"))"
  # -P: не добавлять текущую папку в sys.path, чтобы пакет bot брался из .live/<тег>, а не из рабочей папки.
  PYTHONUNBUFFERED=1 PYTHONPATH="$LIVE" .venv/bin/python -P -m bot.games.datsescape.run --exit-on-round-end >> logs/bot.log 2>&1
  echo "$(date '+%F %T') бот вышел с кодом $?"
  scripts/push_runs.sh
  sleep 5
done
