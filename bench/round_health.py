"""Годится ли раунд для сравнения версий: потерянные ходы, сеть, темп убийств по размеру отряда.

    python -m bench.round_health runs/<run> [runs/<run> ...]

Убийства считаем по своим рывкам (урон >= HP и цель пропала из обзора), расхождение с
лидербордом до нескольких штук. Официальный счёт даёт bench.leaderboard.
"""
from __future__ import annotations

import collections
import gzip
import json
import sys
from pathlib import Path

OPPOSITE = {"up": "down", "down": "up", "left": "right", "right": "left"}


def load(run: str) -> list[dict]:
    p = Path(run) / "ticks.jsonl"
    f = p.open() if p.exists() else gzip.open(f"{p}.gz", "rt")
    with f:
        return [json.loads(line) for line in f]


def network(rows: list[dict], ticks: list[dict]) -> None:
    turns = [t["turn"] for t in ticks]
    recalls = {t["turn"] for t in ticks if t.get("recall") and not t.get("error")}
    gaps = [(a, b) for a, b in zip(turns, turns[1:]) if b - a > 1 and a not in recalls]
    api = sorted(t["api_ms"] for t in ticks)
    late = sum("is for turn" in str(t.get("error")) for t in ticks)
    double = sum("already submitted" in str(t.get("error")) for t in ticks)
    print(f"  ходы {turns[0]}-{turns[-1]}, записано {len(ticks)}, отзывов {len(recalls)}, "
          f"потеряно вне отзывов {sum(b - a - 1 for a, b in gaps)}, "
          f"крупные {[g for g in gaps if g[1] - g[0] > 4]}")
    print(f"  опозданий {late}, второй отправитель {double}, сбоев арены {len(rows) - len(ticks)}, "
          f"api_ms медиана/p95/max {api[len(api) // 2]}/{api[int(.95 * len(api))]}/{api[-1]}, "
          f"calc_ms max {max(t['calc_ms'] for t in ticks)}")


def by_size(ticks: list[dict]) -> None:
    turns, kills, deaths, dashes = (collections.Counter() for _ in range(4))
    for a, b in zip(ticks, ticks[1:]):
        if b["turn"] != a["turn"] + 1:
            continue
        mice = a["arena"].get("mice") or []
        n = len(mice)
        turns[n] += 1
        enemies = {e["id"]: e for e in a["arena"].get("enemy") or []}
        visible = {e["id"] for e in b["arena"].get("enemy") or []}
        moves = {m["mouseId"]: m for m in b["arena"].get("moves") or []}
        hit = collections.Counter()
        for c in a["commands"]:
            if "target" not in c:
                continue
            dashes[n] += 1
            if moves.get(c["id"], {}).get("completed") and c["target"] in enemies:
                ours = next(m for m in mice if m["id"] == c["id"])["facing"]
                theirs = enemies[c["target"]]["facing"]
                hit[c["target"]] += 50 if ours == theirs else 20 if OPPOSITE[ours] == theirs else 30
        kills[n] += sum(h >= enemies[e]["hp"] and e not in visible for e, h in hit.items())
        deaths[n] += max(0, n - len(b["arena"].get("mice") or []))
    print(f"  убийств по записи {sum(kills.values())}")
    for n in sorted(turns):
        print(f"  мышей {n}: ходов {turns[n]}, убийств на 100 ходов {100 * kills[n] / turns[n]:.1f}, "
              f"рывков {100 * dashes[n] / turns[n]:.0f}, смертей {deaths[n]}")


def main() -> None:
    for run in sys.argv[1:]:
        rows = load(run)
        ticks = [r for r in rows if r["kind"] == "tick"]
        print(run)
        if ticks:
            network(rows, ticks)
            by_size(ticks)


if __name__ == "__main__":
    main()
