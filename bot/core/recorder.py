"""Запись каждого тика в runs/<run_id>/ticks.jsonl — датасет для реплеев и сравнения стратегий."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any


def git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except Exception:
        return "nogit"


class Recorder:
    def __init__(self, game: str, strategy: str, params: dict | None = None, root: str = "runs"):
        self.run_id = time.strftime("%Y%m%d-%H%M%S") + f"-{game}-{strategy}"
        self.dir = Path(root) / self.run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        meta = {"game": game, "strategy": strategy, "params": params or {},
                "git_sha": git_sha(), "started_at": time.time()}
        (self.dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        self._f = open(self.dir / "ticks.jsonl", "a", encoding="utf-8")

    def tick(self, **fields: Any) -> None:
        fields.setdefault("ts", time.time())
        self._f.write(json.dumps(fields, ensure_ascii=False) + "\n")
        self._f.flush()

    def close(self) -> None:
        self._f.close()
