"""Прогон стратегии по записанным аренам: легальность путей и время расчёта.
Не симулятор: ходы не меняют мир, проверяется только, что стратегия не ломается.

    python -m bench.replay_check [--strategy runner] [--runs 3]

Готово, когда bad_paths == 0, errors == 0 и max_ms заметно меньше хода (1500 мс).
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from bench.round_summary import load
from bot.games.datsescape.api import parse_arena
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.world import World


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default=(Path("bot/games/datsescape/CHAMPION").read_text().strip()))
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    strategy = STRATEGIES[args.strategy]
    runs = sorted(Path("runs").glob("*datsescape*"))[-args.runs:]
    world, last, n, bad, errors, max_ms, dashes = World(), [], 0, 0, 0, 0.0, 0
    for run in runs:
        _, rows = load(run)
        for t in rows:
            if t.get("kind") != "tick":
                continue
            a = parse_arena(t["arena"])
            world.update(a)
            world.note_moves(a.moves, last)
            t0 = time.perf_counter()
            try:
                cmds, _ = strategy(a, world, time.monotonic() + 0.9)
            except Exception as e:  # noqa: BLE001
                errors += 1
                print(f"{run.name} turn {a.turn}: {e!r}")
                cmds = []
            max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
            pos = {m.id: m.pos for m in a.mice}
            for c in cmds:
                if c["id"] not in pos:
                    bad += 1
                    continue
                p = [pos[c["id"]]] + [tuple(q) for q in c.get("path", [])]
                speed = next(m.speed for m in a.mice if m.id == c["id"])
                limit = speed if "target" not in c else 8 + 3 + 2 + 1
                if len(p) - 1 > limit or any(abs(p[i][0] - p[i + 1][0]) + abs(p[i][1] - p[i + 1][1]) != 1
                                             for i in range(len(p) - 1)):
                    bad += 1
                dashes += "target" in c
            last, n = cmds, n + 1
    print(json.dumps({"strategy": args.strategy, "runs": [r.name for r in runs], "turns": n,
                      "bad_paths": bad, "errors": errors, "dash_cmds": dashes, "max_ms": round(max_ms, 1)}))
    return 1 if bad or errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
