#!/usr/bin/env bash
# Ночная обёртка для Codex Андрея (docs/handoff.md): раз в 20 минут смотрит, чья смена.
# Пока owner не codex — ничего не запускает и лимит Codex не тратит.
# Когда owner: codex и в git появился неразобранный прогон runs/*/ticks.jsonl.gz — запускает один такт по prompts/codex-orchestrator.md.
# Если codex exec упал по лимиту, сам возвращает смену Claude коммитом handoff.
#   CODEX_FLAGS="..." scripts/codex_watch.sh
# CODEX_FLAGS — флаги codex exec, дающие доступ к сети и git push (например, полный доступ без песочницы).
set -u
cd "$(dirname "$0")/.."
LOG=logs/codex_watch.log
mkdir -p logs
STOP_AT="2026-12-12T11:00:00Z"

owner() { git show origin/main:docs/handoff.md 2>/dev/null | sed -n 's/^owner: *//p' | head -1; }

handoff_to_claude() {
  git pull -q --rebase --autostash origin main
  now=$(date -u '+%Y-%m-%d %H:%M UTC')
  sed -i.bak -e "s/^owner: .*/owner: claude/" -e "s/^since: .*/since: $now/" \
    -e "s/^reason: .*/reason: лимит Codex исчерпан (codex exec упал), сменил codex_watch.sh/" docs/handoff.md
  rm -f docs/handoff.md.bak
  git commit -q -m "handoff: codex -> claude (лимит Codex)" -- docs/handoff.md && git push -q origin main
}

while true; do
  [ "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \> "$STOP_AT" ] && { echo "$(date '+%F %T') конец ночи" | tee -a "$LOG"; exit 0; }
  git fetch -q origin
  if [ "$(owner)" = "codex" ]; then
    git pull -q --rebase --autostash origin main
    latest=$(ls -d runs/*datsescape*/ticks.jsonl.gz 2>/dev/null | sort | tail -1 | cut -d/ -f2)
    if [ -z "$latest" ] || grep -q "$latest" docs/night-log.md; then
      echo "$(date '+%F %T') смена codex, нового прогона нет" >> "$LOG"
      sleep 300; continue
    fi
    echo "$(date '+%F %T') смена codex: такт" | tee -a "$LOG"
    out=$(codex exec ${CODEX_FLAGS:-} "$(cat prompts/codex-orchestrator.md)" 2>&1 | tee -a "$LOG")
    if echo "$out" | tail -40 | grep -qiE "usage limit|rate limit|quota|limit reached|exceeded"; then
      echo "$(date '+%F %T') похоже на лимит Codex, отдаю смену claude" | tee -a "$LOG"
      git fetch -q origin
      [ "$(owner)" = "codex" ] && handoff_to_claude
      sleep 1200
    else
      sleep 60
    fi
  else
    echo "$(date '+%F %T') смена $(owner), жду" >> "$LOG"
    sleep 1200
  fi
done
