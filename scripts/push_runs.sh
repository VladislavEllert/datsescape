#!/usr/bin/env bash
# Сжать логи прогонов и запушить их в main, чтобы Андрей (визуализатор, симулятор)
# подхватывал реальные раунды через git pull.
#   scripts/push_runs.sh            # один раз
#   scripts/push_runs.sh 600        # каждые 600 секунд, пока не остановят
# Сырой ticks.jsonl в git не идёт (.gitignore): пушится ticks.jsonl.gz рядом с ним.
# Коммитятся только пути под runs/, остальные изменения в рабочем дереве не трогаются.
set -u
cd "$(dirname "$0")/.."

push_once() {
  # Теги итераций могут ставиться и на другой машине (Codex Андрея, docs/handoff.md):
  # супервизор выбирает последний тег v* локально, поэтому подтягиваем их перед каждым раундом.
  git fetch -q --tags origin || echo "$(date '+%H:%M:%S') runs: git fetch не прошёл"
  for f in runs/*/ticks.jsonl; do
    [ -s "$f" ] || continue
    gzip -c "$f" > "$f.gz.tmp" && mv "$f.gz.tmp" "$f.gz"
  done
  git add runs
  if git diff --cached --quiet -- runs; then
    echo "$(date '+%H:%M:%S') runs: нечего пушить"
    return
  fi
  git commit -q -m "runs: логи прогонов $(date '+%Y-%m-%d %H:%M')" -- runs \
    && git pull -q --rebase --autostash origin main \
    && git push -q origin main \
    && echo "$(date '+%H:%M:%S') runs: запушено"
}

if [ "${1:-}" = "" ]; then
  push_once
else
  while true; do push_once; sleep "$1"; done
fi
