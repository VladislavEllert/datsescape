#!/usr/bin/env python3
"""PreToolUse(Bash): просит подтверждение у человека перед необратимыми командами.

Ничего не запрещает: команда уходит человеку на «да/нет», даже в режимах
без подтверждений. Список короткий намеренно — только то, что трудно откатить.
"""
import json
import re
import sys

RISKY = [
    (r"\bgit\s+push\b[^|;&]*(\s--force\b|\s--force-with-lease\b|\s-f\b|\s\+\S)", "force-push переписывает историю на удалённом репозитории"),
    (r"\bgit\s+reset\s+--hard\b", "git reset --hard удаляет незакоммиченные изменения"),
    (r"\bgit\s+clean\s+-[a-zA-Z]*f", "git clean удаляет неотслеживаемые файлы"),
    (r"\bgit\s+(checkout|restore)\s+(--\s+)?\.(\s|$)", "откат всех незакоммиченных изменений"),
    (r"--no-verify\b", "--no-verify пропускает git-хуки и проверки"),
    (r"\brm\s+-[a-zA-Z]*(rf|fr)[a-zA-Z]*\s+(/|~|\$HOME|\*|\.\.?)(\s|/?$)", "rm -rf по корню, домашней или текущей папке"),
    (r"\b(drop\s+(table|database)|truncate\s+table)\b", "удаление данных в базе"),
]

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)

cmd = (data.get("tool_input") or {}).get("command") or ""
for pattern, why in RISKY:
    if re.search(pattern, cmd, re.IGNORECASE):
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": f"harness-lite: {why}. Нужно подтверждение человека.",
            }
        }, ensure_ascii=False))
        break
sys.exit(0)
