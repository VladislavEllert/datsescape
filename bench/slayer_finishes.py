"""Добивания Slayer по соседним снимкам одного раунда.

    python -m bench.slayer_finishes runs/<run> [runs/<run> ...]

Считаем цели, а не рывки. Исчезновение из обзора не считаем убийством.
"""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from bench.round_summary import load
from bot.games.datsescape.api import FACING, parse_arena
from bot.games.datsescape.strategies import _hit_damage


def finishes(rows):
    counts = Counter()
    ticks = [t for t in rows if t.get("kind") == "tick"]
    for t, u in zip(ticks, ticks[1:]):
        if (t["round"] != u["round"] or u["turn"] != t["turn"] + 1
                or t.get("error") or t.get("recall") or t["status"] != 200):
            continue
        targets = {c["id"]: c["target"] for c in t["commands"] if "target" in c}
        if not targets:
            continue
        arena = parse_arena(t["arena"])
        following = {e.id: e for e in parse_arena(u["arena"]).enemies}
        for e in arena.enemies:
            if e.equipment.get("armor") or e.id not in targets.values():
                continue
            attackers = [m.facing for m in arena.mice if targets.get(m.id) == e.id]
            damage = {f: sum(_hit_damage(a, f) for a in attackers) for f in FACING}
            if damage[e.facing] < e.hp:
                continue
            counts["attempts"] += 1
            counts["dashes"] += len(attackers)
            if min(damage.values()) >= e.hp:
                counts["covered"] += 1
                counts["covered_multi"] += len(attackers) > 1
                continue
            state = "cooling" if e.dash_cooldown else "ready"
            counts[state] += 1
            seen = following.get(e.id)
            if seen and seen.pos == e.pos and seen.facing != e.facing:
                counts[state + "_turned"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+")
    total = Counter()
    for run in parser.parse_args().runs:
        counts = finishes(load(run)[1])
        total.update(counts)
        print(run.name, dict(counts))
    print("Всего", dict(total))


if __name__ == "__main__":
    main()
