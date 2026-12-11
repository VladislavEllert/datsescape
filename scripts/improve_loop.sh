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

play_and_score() {
  local strategy="$1" output run_dir
  output=$("$PY" -m "bot.games.$GAME.run" --strategy "$strategy" --ticks "$PLAY_TICKS" | tee /dev/stderr) || return
  run_dir=$(sed -n 's/^run: //p' <<< "$output")
  "$PY" - "$run_dir" "$GAME" "$strategy" "$PLAY_TICKS" <<'EOF'
import sys
from pathlib import Path

from bench.report import summarize

run_dir, game, strategy, ticks = sys.argv[1:]
row = summarize(Path(run_dir)) if run_dir else None
if (not row or row["game"] != game or row["strategy"] != strategy
        or row["ticks"] != int(ticks) or row["errors"]):
    sys.exit(f"Нет полного замера: {run_dir}")
print(row["points_per_tick"])
EOF
}

"$PY" -m "bot.games.$GAME.run" --dry

agent_result=$(mktemp)
trap 'rm -f "$agent_result"' EXIT

for i in $(seq 1 "$ITERATIONS"); do
  echo "=== итерация $i"
  : > "$agent_result"
  codex -a never exec --sandbox workspace-write -o "$agent_result" - < <(
    sed "s/\$GAME/$GAME/g" prompts/improve.md
  )
  hypothesis=$(tr '\n|' ' /' < "$agent_result")
  c=$(play_and_score candidate)
  g=$(play_and_score greedy)
  echo "candidate=$c champion=$g"
  result=$(awk -v c="$c" -v g="$g" 'BEGIN{print (c>g+0.05*(g<0?-g:g))?"принят":"отклонён"}')
  printf '| %s | %s | %s | %s | %s |\n' "$(date +'%F %H:%M')" "$hypothesis" "$c" "$g" "$result" >> runs/leaderboard.md
done
