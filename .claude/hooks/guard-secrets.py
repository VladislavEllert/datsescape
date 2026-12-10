#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit): не даёт записать похожий на настоящий секрет в файл проекта.

Секретам место в .env (он в .gitignore) — туда писать можно.
Для тестов и примеров используй очевидные заглушки вроде sk-ant-XXXX.
"""
import json
import re
import sys
from pathlib import Path

PATTERNS = {
    "ключ Anthropic": r"sk-ant-[A-Za-z0-9_-]{20,}",
    "ключ OpenAI": r"sk-(proj-)?[A-Za-z0-9_-]{32,}",
    "токен GitHub": r"(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60,}",
    "ключ AWS": r"AKIA[0-9A-Z]{16}",
    "приватный ключ": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "токен Hugging Face": r"hf_[A-Za-z0-9]{30,}",
    "токен Slack": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    "токен Telegram-бота": r"\b\d{8,10}:AA[A-Za-z0-9_-]{33}\b",
    "ключ Google API": r"AIza[0-9A-Za-z_-]{35}",
}

try:
    data = json.load(sys.stdin)
except Exception:
    sys.exit(0)

inp = data.get("tool_input") or {}
name = Path(inp.get("file_path") or "").name
if name == ".env" or name.startswith(".env.") and not name.endswith((".example", ".sample", ".template")):
    sys.exit(0)

texts = [inp.get("content") or "", inp.get("new_string") or ""]
texts += [(e or {}).get("new_string") or "" for e in inp.get("edits") or []]
blob = "\n".join(texts)

for label, pattern in PATTERNS.items():
    if re.search(pattern, blob):
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    f"harness-lite: в тексте похоже есть {label}. Секреты держим в .env "
                    "и читаем из окружения. Если это тестовое значение — замени на явную заглушку."
                ),
            }
        }, ensure_ascii=False))
        break
sys.exit(0)
