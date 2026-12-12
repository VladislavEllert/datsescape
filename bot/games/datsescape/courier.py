"""Независимые курьеры с общей картой и разными целями разведки."""
from math import dist

from bot.games.datsescape.api import STEPS, Arena, Mouse, mouse_cmd
from bot.games.datsescape.diver import _loot, _value
from bot.games.datsescape.world import World, path_to


def _supply(m: Mouse, item: list) -> int:
    value = _value(m, item)
    if item[1] and not m.cheese:
        value += 65 if m.hp <= 50 else 28
    for name, bonus in (("cap", 35), ("boots", 30), ("belt", 22)):
        if name in item[2] and not m.equipment.get(name):
            value += bonus
    return value


def courier(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    from bot.games.datsescape.hunter import _go, _open_path
    from bot.games.datsescape.strategies import _ball_lanes

    center = (world.size[0] // 2, world.size[1] // 2) if world.size else world.center()
    if center is None:
        return [], False
    lanes = _ball_lanes(arena, world)
    loot = _loot(arena, world)
    for name, cells in arena.items.items():
        for cell in cells:
            loot.setdefault(cell, [0, 0, set()])[2].add(name if name == "boots" else name.removesuffix("s"))
    blocked = lanes | world.spawn | world.own_spawn
    occupied = {m.pos for m in arena.mice} | {e.pos for e in arena.enemies}
    occupied.update(c for c, until in world.blocked_goal.items() if until > arena.turn)
    targets = set()
    ends = set()
    cmds = []
    # Здоровые разведчики без груза первыми резервируют направления.
    for m in sorted(arena.mice, key=lambda mouse: (mouse.coins, -mouse.hp, mouse.id)):
        stop = (occupied - {m.pos}) | ends
        if world.in_spawn(m.id):
            path = _open_path(world, m.pos, center, lanes | world.spawn | world.hazards)
            _go(cmds, m, path, stop, ends)
            continue
        if m.hp <= 75 and m.cheese and m.pos not in lanes:
            cmds.append(mouse_cmd(m.id, heal=1))
            continue
        fragile = m.hp <= 50 and not m.equipment.get("cap")
        avoid = blocked.copy()
        if fragile:
            avoid.update(c for c in world.hazards if arena.turn - world.hazard_turn.get(c, -99) > 3)
        parent, cost = world.dijkstra(m.pos, avoid=avoid, new_cost=3 if fragile else 1,
                                      max_cost=220, penalty=world.hazard_cost())
        exits = [c for c in cost if c not in stop and abs(c[0] - center[0]) <= 2
                 and abs(c[1] - center[1]) <= 2]
        if exits:
            _go(cmds, m, path_to(parent, min(exits, key=cost.get)), stop, ends)
            continue
        # Цена крюка включает обратный путь, если добыча уводит от центра.
        radius = dist(m.pos, center)
        offers = []
        for cell, item in loot.items():
            if cell not in cost or cell in stop or cell in targets or cell == m.pos:
                continue
            value = _supply(m, item)
            detour = cost[cell] + dist(cell, center) - radius
            if value and cost[cell] <= 65 and detour < value:
                offers.append((detour - value, cell))
        if offers:
            goal = min(offers)[1]
            targets.add(goal)
            if _go(cmds, m, path_to(parent, goal), stop, ends):
                continue

        # Цель — неизвестный сосед достижимой клетки. Последний шаг
        # раскрывает коридор или даёт wall в moves, даже в тупике.
        best = None
        for cell, length in cost.items():
            score = length + 5 * dist(cell, center) + 2 * world.visits.get(cell, 0)
            if best and score >= best[0]:
                continue
            for dx, dy in STEPS:
                probe = (cell[0] + dx, cell[1] + dy)
                if (probe in world.free or probe in world.walls or probe in avoid
                        or probe in stop or probe in world.hazards):
                    continue
                crowded = any(dist(probe, other) < 9 for other in targets)
                candidate = (score + (25 if crowded else 0), cell, probe)
                if best is None or candidate < best:
                    best = candidate
        if best:
            _, cell, probe = best
            targets.add(probe)
            _go(cmds, m, path_to(parent, cell) + [probe], stop, ends)
    return cmds, False
