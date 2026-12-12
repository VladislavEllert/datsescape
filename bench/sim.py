"""Грубый симулятор похода к центру на карте из записи (только наш отряд, без врагов и шаров).

    python -m bench.sim --strategy diver [--run runs/<run>] [--turns 600] [--seeds 5]

Карта — все клетки и стены, которые видел отряд в записи; неизвестное внутри круга — проход с
вероятностью FILL (лабиринт получается проще настоящего, поэтому числа оптимистичны), в центре
выход 5×5. Мерим, как быстро и с какими потерями отряд доходит до центра и сдаёт монеты. Скрытые люки и телепорты расставляются случайно с
частотой из записей test-3/test-4 (люк ~1% клеток, телепорт ~0,8%), кроме 25 клеток у спавна.
Обзор упрощён: клетки в квадрате ±7 перед головой и по бокам, без учёта стен.
Для сравнения стратегий между собой, а не для абсолютных чисел.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from pathlib import Path

from bench.round_summary import load
from bot.games.datsescape.api import FACING, parse_arena
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.world import World

CENTER, RADIUS = (455, 455), 442   # тесты 11.12: центр и радиус по границе карты
FILL = 0.68
HATCH_P = 0.010
TELE_P = 0.008
VIEW = 7


class Sim:
    def __init__(self, run: Path, seed: int, seven: bool = False):
        _, rows = load(run)
        ticks = [t for t in rows if t.get("kind") == "tick"]
        self.free, self.walls, self.coins = set(), set(), {}
        for t in ticks:
            a = t["arena"]
            self.free |= {tuple(c) for c in a.get("cells") or []}
            self.walls |= {tuple(c) for c in a.get("walls") or []}
            self.free |= {tuple(m["position"]) for m in a.get("mice") or []}
            for c in a.get("coins") or []:
                self.coins[tuple(c[:2])] = 1
        self.free -= self.walls
        # спавны походов: позиции отряда в первом ходу каждого похода
        self.spawns, prev = [], {}
        for t in ticks:
            ids = {m["id"]: tuple(m["position"]) for m in t["arena"].get("mice") or []}
            jump = any(abs(p[0] - prev[i][0]) + abs(p[1] - prev[i][1]) > 15 for i, p in ids.items() if i in prev)
            if len(ids) in (5, 7) and (not prev or jump):
                self.spawns.append(sorted(ids.values()))
            prev = ids
        rnd = random.Random(seed)
        self.rnd = rnd
        # неизвестное внутри круга: проход с вероятностью FILL (в записях стен ~29% видимого)
        known = self.free | self.walls
        for x in range(int(CENTER[0] - RADIUS), int(CENTER[0] + RADIUS) + 1):
            for y in range(int(CENTER[1] - RADIUS), int(CENTER[1] + RADIUS) + 1):
                c = (x, y)
                if c in known or math.hypot(x - CENTER[0], y - CENTER[1]) > RADIUS:
                    continue
                (self.free if rnd.random() < FILL else self.walls).add(c)
        self.exit = {(CENTER[0] + dx, CENTER[1] + dy) for dx in range(-2, 3) for dy in range(-2, 3)}
        self.free |= self.exit
        self.walls -= self.exit
        # телепорт переносит только в связную часть карты (в записях есть замкнутые карманы
        # из-за неразведанных стен, в настоящем лабиринте их нет)
        start = self.spawns[0][0]
        self.main, q = {start}, [start]
        for p in q:
            for dx, dy in FACING.values():
                n = (p[0] + dx, p[1] + dy)
                if n in self.free and n not in self.main:
                    self.main.add(n)
                    q.append(n)
        near = {(p[0] + dx, p[1] + dy) for sp in self.spawns for p in sp
                for dx in range(-25, 26) for dy in range(-25, 26)} | self.exit
        cand = sorted(self.free - near)
        self.hatch = {c for c in cand if rnd.random() < HATCH_P}
        self.tele = {c for c in cand if c not in self.hatch and rnd.random() < TELE_P}
        self.off: dict = {}  # ловушка -> ход, до которого выключена
        self.turn, self.trip = 10, 0
        self.mice: dict = {}
        self.respawn_at = None
        self.stats = {"hatch": 0, "tele": 0, "deaths": 0, "trips": 0, "coins": 0, "min_r": 1e9,
                      "evac": 0, "coins_evac": 0, "first_evac": None, "new_steps": 0,
                      "hatch_old": 0}
        self.walked: set = set()
        self.center = (455, 455)
        if seven:
            # Extend legacy spawns using the nearest traversable tiles.
            for sp in self.spawns:
                if len(sp) == 7:
                    continue
                x, y = sp[0]
                nearby = [(i, j) for i in range(x-5, x+6) for j in range(y-5, y+6)
                          if (i, j) in self.free and (i, j) not in sp]
                nearby.sort(key=lambda c: sum(math.dist(c, p) for p in sp))
                if len(nearby) < 2:
                    raise ValueError("Cannot expand spawn")
                sp.extend(nearby[:2])
        self.spawn_trip()

    def spawn_trip(self):
        sp = self.spawns[self.trip % len(self.spawns)]
        self.trip += 1
        self.stats["trips"] += 1
        self.mice = {f"m{i}": {"id": f"m{i}", "position": list(p), "facing": "up", "speed": 5, "hp": 100,
                               "pocket": {"coins": 0, "cheese": 0}, "equipment": {},
                               "dashCooldown": 0, "immunityTurns": 0} for i, p in enumerate(sp)}

    def arena(self, moves):
        cells, walls = set(), set()
        for m in self.mice.values():
            x, y = m["position"]
            fx, fy = FACING[m["facing"]]
            for dx in range(-VIEW, VIEW + 1):
                for dy in range(-VIEW, VIEW + 1):
                    if dx * fx + dy * fy < 0:
                        continue
                    c = (x + dx, y + dy)
                    if c in self.free:
                        cells.add(c)
                    elif c in self.walls:
                        walls.add(c)
        return {"roundId": "sim", "turnNo": self.turn, "nextTurnIn": 1.0, "size": [911, 911],
                "mice": list(self.mice.values()), "cells": [list(c) for c in cells],
                "walls": [list(c) for c in walls],
                "coins": [[c[0], c[1], 1] for c in self.coins if c in cells], "moves": moves}

    def step(self, cmds):
        moves, ends = [], {}
        for c in cmds:
            m = self.mice.get(c["id"])
            if m is None or "target" in c:
                continue
            if c.get("heal") and m["pocket"]["cheese"]:
                m["hp"] = min(100, m["hp"] + 50)
                m["pocket"]["cheese"] -= 1
                continue
            if c.get("facing"):
                m["facing"] = c["facing"]
                continue
            pos = tuple(m["position"])
            steps, reason = 0, None
            for q in c.get("path") or []:
                q = tuple(q)
                if q not in self.free:
                    reason = "wall"
                    break
                fresh = q not in self.walked
                if fresh:
                    self.walked.add(q)
                    self.stats["new_steps"] += 1
                d = (q[0] - pos[0], q[1] - pos[1])
                m["facing"] = next(f for f, v in FACING.items() if v == d)
                pos, steps = q, steps + 1
                if q in self.hatch and self.off.get(q, 0) < self.turn:
                    reason = "trap"
                    self.off[q] = self.turn + 5
                    m["hp"] -= 50
                    self.stats["hatch"] += 1
                    self.stats["hatch_old"] += not fresh
                    break
                if q in self.tele and self.off.get(q, 0) < self.turn:
                    reason = "teleport"
                    self.off[q] = self.turn + 5
                    near = [(q[0] + dx, q[1] + dy) for dx in range(-10, 11) for dy in range(-10, 11)
                            if (q[0] + dx, q[1] + dy) in self.main]
                    pos = self.rnd.choice(near)
                    self.stats["tele"] += 1
                    break
            ends[m["id"]] = pos
            moves.append({"mouseId": m["id"], "action": "move", "steps": steps, "reason": reason,
                          "position": list(pos), "alive": m["hp"] > 0})
        # конечные клетки: при споре стоим на месте (упрощение)
        taken = {tuple(m["position"]) for mid, m in self.mice.items() if mid not in ends}
        for mid, pos in ends.items():
            if pos in taken:
                pos = tuple(self.mice[mid]["position"])
            taken.add(pos)
            self.mice[mid]["position"] = list(pos)
        for mid in list(self.mice):
            m = self.mice[mid]
            p = tuple(m["position"])
            if m["hp"] <= 0:
                del self.mice[mid]
                self.stats["deaths"] += 1
                continue
            if p in self.exit:
                self.stats["evac"] += 1
                self.stats["coins_evac"] += m["pocket"]["coins"]
                if self.stats["first_evac"] is None:
                    self.stats["first_evac"] = self.turn
                del self.mice[mid]
                continue
            if p in self.coins:
                del self.coins[p]
                m["pocket"]["coins"] += 1
                self.stats["coins"] += 1
            self.stats["min_r"] = min(self.stats["min_r"], math.hypot(p[0] - self.center[0], p[1] - self.center[1]))
        if not self.mice:
            if self.respawn_at is None:
                self.respawn_at = self.turn + 5
            elif self.turn >= self.respawn_at:
                self.respawn_at = None
                self.spawn_trip()
        self.turn += 1
        return moves


def run_sim(strategy: str, run: Path, turns: int, seed: int, seven: bool = False) -> dict:
    sim = Sim(run, seed, seven)
    world, moves, last = World(), [], []
    fn = STRATEGIES[strategy]
    # врагов в симуляторе нет, а центр в игре оценивается по их спавнам: даём точки спавнов
    world.round_id = "sim"
    world.edge_pts |= {p for sp in sim.spawns for p in sp}
    max_ms = 0.0
    depth = []
    for _ in range(turns):
        a = parse_arena(sim.arena(moves))
        world.update(a)
        world.note_moves(a.moves, last)
        t0 = time.perf_counter()
        cmds, _ = fn(a, world, time.monotonic() + 0.9) if a.mice else ([], False)
        max_ms = max(max_ms, (time.perf_counter() - t0) * 1000)
        moves = sim.step(cmds)
        last = cmds
        if sim.mice:
            depth.append(min(math.hypot(m["position"][0] - 455, m["position"][1] - 455) for m in sim.mice.values()))
    s = dict(sim.stats)
    s["min_r"] = round(s["min_r"])
    s["points"] = 15 * s["coins_evac"] + s["evac"]
    s["mean_front_r"] = round(sum(depth) / max(1, len(depth)))
    s["max_ms"] = round(max_ms, 1)
    return s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="diver")
    ap.add_argument("--run", default="runs/20261211-230747-datsescape-runner_hunt")
    ap.add_argument("--turns", type=int, default=600)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--seven", action="store_true", help="Expand legacy squads to seven mice")
    args = ap.parse_args()
    for seed in range(args.seeds):
        print(json.dumps({"strategy": args.strategy, "seed": seed,
                          **run_sim(args.strategy, Path(args.run), args.turns, seed, args.seven)}))


if __name__ == "__main__":
    main()
