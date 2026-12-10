#!/usr/bin/env bash
# Ночной цикл самоулучшения: агент делает кандидата -> кандидат играет -> сравнение с чемпионом.
# Черновик: адаптируем под DatsEscape после выхода документации (как запускать раунд, сколько играть).
#
#   GAME=snake3d PLAY_TICKS=300 ITERATIONS=20 scripts/improve_loop.sh
set -euo pipefail
cd "$(dirname "$0")/.."

GAME="${GAME:-snake3d}"
PLAY_TICKS="${PLAY_TICKS:-300}"
ITERATIONS="${ITERATIONS:-20}"
PY=".venv/bin/python"
mkdir -p runs
[ -f runs/leaderboard.md ] || printf "# Leaderboard\n\nЧемпион: greedy\n\n| дата | гипотеза | очки/тик кандидата | очки/тик чемпиона | решение |\n|---|---|---|---|---|\n" > runs/leaderboard.md

score() {  # средние очки за тик последнего запуска стратегии
  "$PY" - "$GAME" "$1" <<'EOF'
import sys
from pathlib import Path
from bench.report import summarize
game, strat = sys.argv[1], sys.argv[2]
rows = [r for d in sorted(Path("runs").glob("*")) if (r := summarize(d)) and r["game"] == game and r["strategy"] == strat]
print(rows[-1]["points_per_tick"] if rows else 0)
EOF
}

for i in $(seq 1 "$ITERATIONS"); do
  echo "=== итерация $i"
  claude -p "$(sed "s/\$GAME/$GAME/g" prompts/improve.md)" --permission-mode acceptEdits || { echo "агент упал"; continue; }
  "$PY" -m "bot.games.$GAME.run" --strategy candidate --ticks "$PLAY_TICKS" || true
  "$PY" -m "bot.games.$GAME.run" --strategy greedy --ticks "$PLAY_TICKS" || true
  c=$(score candidate); g=$(score greedy)
  echo "candidate=$c champion=$g"
  echo "| $(date +%F' '%H:%M) | $(git log -1 --format=%s) | $c | $g | $(awk "BEGIN{print ($c>$g*1.05)?\"принят\":\"отклонён\"}") |" >> runs/leaderboard.md
  # Повышение кандидата в чемпиона делаем вручную или следующей итерацией агента по leaderboard,
  # чтобы ночью не закрепить случайный выброс шумного сервера.
done
