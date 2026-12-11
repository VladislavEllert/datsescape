"""Стратегии DatsEscape. Сигнатура: (arena, world, deadline) -> (команды мышей, recall).

`explore` — базовая легальная стратегия для обкатки API: собрать видимые монеты,
иначе разведывать фронтир, с полным карманом идти к оценке центра. Боя и уклонения
от шаров пока нет; улучшения выбирать по docs/knowledge/datsescape-scope.md.
"""
from __future__ import annotations

from typing import Callable

from bot.games.datsescape.api import Arena, Mouse, mouse_cmd
from bot.games.datsescape.world import World, path_to

Strategy = Callable[[Arena, World, float], tuple[list[dict], bool]]


def _capacity(m: Mouse) -> int:
    return 5 + 2 * m.equipment.get("belt", 0)


def _dist(a, b) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def explore(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    cmds: list[dict] = []
    taken: set = set()       # цели, уже отданные другим мышам этого хода
    ends: set = set()        # конечные клетки, чтобы мыши не спорили за одну
    frontier = world.frontier()
    center = world.center()
    for m in sorted(arena.mice, key=lambda m: -m.coins):
        parent, dist = world.bfs(m.pos, avoid=world.hazards)
        reach = [c for c in parent if c != m.pos]
        goal = None
        if m.coins >= _capacity(m) and center is not None:
            goal = min(reach, key=lambda c: _dist(c, center), default=None)
        if goal is None:
            coins = [c for c in world.coins if c in parent and c not in taken]
            if coins:
                goal = min(coins, key=dist.__getitem__)
        if goal is None:
            options = [c for c in frontier if c in parent and c not in taken and c != m.pos]
            if options:
                # ближе и менее исхоженные клетки
                goal = min(options, key=lambda c: dist[c] + 3 * world.visits.get(c, 0))
        if goal is None:
            continue
        taken.add(goal)
        path = path_to(parent, goal)[: m.speed]
        while path and path[-1] in ends:
            path.pop()
        if path:
            ends.add(path[-1])
            cmds.append(mouse_cmd(m.id, path=path))
    return cmds, False


def idle(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    return [], False


STRATEGIES: dict[str, Strategy] = {"explore": explore, "idle": idle}
