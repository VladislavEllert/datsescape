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
RECOVERY_WAIT_SECONDS="${RECOVERY_WAIT_SECONDS:-60}"
PY=".venv/bin/python"
mkdir -p runs
[ -f runs/leaderboard.md ] || printf "# Leaderboard\n\nЧемпион: greedy\n\n| дата | гипотеза | очки/тик кандидата | очки/тик чемпиона | решение |\n|---|---|---|---|---|\n" > runs/leaderboard.md

retry_temporary_failure() {
  local status
  for attempt in 1 2 3; do
    if "$@"; then
      return 0
    else
      status=$?
    fi
    if [[ "$status" != 75 || "$attempt" == 3 ]]; then
      return "$status"
    fi
    echo "Временный сбой, повтор через $RECOVERY_WAIT_SECONDS с" >&2
    sleep "$RECOVERY_WAIT_SECONDS" || return
  done
}

play_and_score() {
  local strategy="$1" archive="$2" output run_dir
  cmp -s "bot/games/$GAME/strategies.py" "$archive/strategies.py" || return 1
  local status=0
  output=$("$PY" -m "bot.games.$GAME.run" --strategy "$strategy" --ticks "$PLAY_TICKS") || status=$?
  printf '%s\n' "$output" >&2
  if ((status != 0)); then
    return "$status"
  fi
  cmp -s "bot/games/$GAME/strategies.py" "$archive/strategies.py" || return 1
  run_dir=$(sed -n 's/^run: //p' <<< "$output")
  "$PY" - "$run_dir" "$GAME" "$strategy" "$PLAY_TICKS" "$archive" <<'EOF'
import sys
from pathlib import Path

from bench.report import summarize

run_dir, game, strategy, ticks, archive = sys.argv[1:]
row = summarize(Path(run_dir)) if run_dir else None
if (not row or row["game"] != game or row["strategy"] != strategy
        or row["ticks"] != int(ticks) or row["errors"]):
    sys.exit(f"Нет полного замера: {run_dir}")
(Path(archive) / f"{strategy}.run").write_text(f"{run_dir}\n", encoding="utf-8")
print(row["points_per_tick"])
EOF
}

retry_temporary_failure "$PY" -m "bot.games.$GAME.run" --dry

agent_result=$(mktemp)
trap 'rm -f "$agent_result"' EXIT

completed=0
for i in $(seq 1 "$ITERATIONS"); do
  echo "=== итерация $i"
  : > "$agent_result"
  if ! codex -a never exec --sandbox workspace-write -o "$agent_result" - < <(
    sed "s/\$GAME/$GAME/g" prompts/improve.md
    if [[ "$GAME" == snake3d && "${SNAKE3D_OPTIMIZE:-0}" == 1 ]]; then
      printf '\nТекущий режим Snake3D: улучшение стратегии. Используй историю запусков и выбери одну новую гипотезу по шагам выше.\n'
    elif [[ "$GAME" == snake3d ]]; then
      printf '\nТекущий режим Snake3D: контрольный запуск.\n'
    fi
  ); then
    echo "Итерация $i пропущена: сбой Codex" >&2
    continue
  fi
  hypothesis=$(tr '\n|' ' /' < "$agent_result")
  mkdir -p runs/candidates
  archive=$(mktemp -d "runs/candidates/$GAME-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
  cp "bot/games/$GAME/strategies.py" "$archive/strategies.py"
  git rev-parse HEAD > "$archive/base-commit"
  printf '%s\n' "$hypothesis" > "$archive/hypothesis.txt"
  echo "Снимок стратегии: $archive"
  if ! c=$(retry_temporary_failure play_and_score candidate "$archive") ||
     ! g=$(retry_temporary_failure play_and_score greedy "$archive"); then
    echo "Итерация $i пропущена: нет полного замера" >&2
    continue
  fi
  echo "candidate=$c champion=$g"
  result=$(awk -v c="$c" -v g="$g" 'BEGIN{print (c>g+0.05*(g<0?-g:g))?"принят":"отклонён"}')
  printf '| %s | %s [исходник](%s/strategies.py) | %s | %s | %s |\n' "$(date +'%F %H:%M')" "$hypothesis" "${archive#runs/}" "$c" "$g" "$result" >> runs/leaderboard.md
  completed=$((completed + 1))
done
echo "Полных сравнений: $completed из $ITERATIONS"
((completed > 0))
