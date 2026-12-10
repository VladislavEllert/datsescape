#!/usr/bin/env python3
"""SessionStart: подсказывает агенту, где память проекта и в каком она состоянии.

Печатает progress.md (он короткий) — stdout хука SessionStart попадает в контекст.
"""
import os
from pathlib import Path

root = Path(os.environ.get("CLAUDE_PROJECT_DIR", "."))
mb = root / ".memory-bank"

if not mb.is_dir():
    raise SystemExit(0)

lines = ["Память проекта: .memory-bank/ (оглавление в index.md)."]

product = mb / "product.md"
if product.is_file() and "harness-lite:unfilled" in product.read_text(encoding="utf-8"):
    lines.append("Проект ещё не настроен: предложи пользователю запустить /kickoff.")
else:
    agents = root / "AGENTS.md"
    if agents.is_file() and "{{" in agents.read_text(encoding="utf-8"):
        lines.append("В AGENTS.md остались незаполненные {{…}}: допиши их через /kickoff.")

progress = mb / "progress.md"
if progress.is_file():
    text = progress.read_text(encoding="utf-8").strip()
    if len(text) > 4000:
        text = text[:4000] + "\n…(обрезано, полностью в .memory-bank/progress.md)"
    lines += ["", "Текущий progress.md:", text]

print("\n".join(lines))
