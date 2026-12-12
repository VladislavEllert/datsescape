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
    return _route(arena, world, collect_bags=False)


def scavenger(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    """Собирать скрытую добычу до выхода из внешних коридоров."""
    return _route(arena, world, collect_bags=True)


def _assign_cheese(arena, world, plans, blocked, occupied, center):
    """Распределить видимый сыр на один ход. Маска занятых мышей даёт до 32 состояний."""
    cells = arena.cheese.keys() - occupied
    if not cells:
        return {}
    offers = {}
    avoid = blocked | world.hazards
    for i, (m, _, _) in enumerate(plans):
        if m.cheese >= 2 + 2 * m.equipment.get("belt", 0):
            continue
        if not any(dist(m.pos, cell) <= m.speed for cell in cells):
            continue
        # В основном поиске стоимость учитывает риск и не равна числу шагов.
        parent, steps = world.dijkstra(m.pos, avoid=avoid, new_cost=1, max_cost=m.speed)
        for cell in sorted(cells & steps.keys()):
            path = path_to(parent, cell)
            risk = sum(p not in world.safe for p in path)
            detour = len(path) + dist(cell, center) - dist(m.pos, center)
            priority = (int(not m.cheese and m.hp <= 50), int(not m.cheese),
                        m.coins, -risk, -detour)
            offers.setdefault(cell, []).append((i, m.id, path, priority))

    # Каждая клетка участвует один раз. Для одной маски храним лучший набор путей.
    states = {0: ((0, 0, 0, 0, 0), {})}
    for options in offers.values():
        for mask, (score, paths) in list(states.items()):
            for i, mid, path, priority in options:
                if mask & (1 << i):
                    continue
                new = mask | (1 << i)
                total = tuple(a + b for a, b in zip(score, priority))
                if new not in states or total > states[new][0]:
                    states[new] = total, {**paths, mid: path}
    return max(states.values(), key=lambda pair: (len(pair[1]), pair[0]))[1]


def _safe_leg(world, m, path, lanes, stop):
    """Шар закрывает путь на один ход. Ищем обход с возвратом на маршрут."""
    leg = path[:m.speed]
    for i, cell in enumerate(leg):
        if cell in lanes:
            break
    else:
        return leg

    avoid = lanes | world.spawn | world.own_spawn | world.hazards
    parent, _ = world.dijkstra(m.pos, avoid=avoid, new_cost=1, max_cost=m.speed)
    for cell in reversed(leg[i + 1:]):
        if cell in parent and cell not in stop:
            return path_to(parent, cell)
    # Не разворачиваемся к другой ветке из-за временной преграды.
    # Если уже на линии шара, по возможности уходим в соседнее укрытие.
    if m.pos in lanes and not any(p not in stop for p in leg[:i]):
        escape = [p for p in parent if p not in lanes and p not in stop]
        if escape:
            return path_to(parent, min(escape, key=lambda p: dist(p, leg[-1])))
    return leg[:i]


def _route(arena: Arena, world: World, collect_bags: bool, *,
           carriers: set[str] | None = None, reserved=()) -> tuple[list[dict], bool]:
    from bot.games.datsescape.strategies import _ball_lanes
    from bot.games.datsescape.hunter import _go, _open_path

    center = (world.size[0] // 2, world.size[1] // 2) if world.size else world.center()
    if center is None:
        return [], False
    lanes = _ball_lanes(arena, world)
    loot = _loot(arena, world)
    if collect_bags:
        # В 107/110 наблюдений при входе на внешне пустой мешок появился лут.
        # Удаляем невидимые цели спустя 12 ходов и при повторном обзоре.
        visible = set(arena.cells)
        hidden = {b.pos for b in arena.bags if not (b.coins or b.cheese or any(b.items.values()))}
        # Мешок может появиться после прохода или смерти на знакомой клетке.
        # Остаток после подбора одной мышью ещё полезен другой.
        for cell, turn in list(world.hidden_bags.items()):
            if arena.turn - turn > 12 or (cell in visible and cell not in hidden):
                del world.hidden_bags[cell]
                world.bag_visitors.pop(cell, None)
        world.hidden_bags.update(dict.fromkeys(hidden, arena.turn))
        for mouse in arena.mice:
            if mouse.pos in world.hidden_bags:
                world.bag_visitors.setdefault(mouse.pos, set()).add(mouse.id)
        for cell in world.hidden_bags:
            loot.setdefault(cell, [0, 0, set()])
    for name, cells in arena.items.items():
        for cell in cells:
            loot.setdefault(cell, [0, 0, set()])[2].add(name if name == "boots" else name.removesuffix("s"))
    # Дальний поиск по постоянной карте. Линии шаров действуют только на
    # исполняемую часть пути, включая подбор сыра и выход.
    blocked = world.spawn | world.own_spawn
    if not collect_bags:
        blocked = blocked | lanes
    occupied = {m.pos for m in arena.mice} | {e.pos for e in arena.enemies}
    occupied.update(c for c, until in world.blocked_goal.items() if until > arena.turn)
    targets = set()
    ends = set(reserved)
    cmds = []
    plans = []

    def advance(mouse, path, occupied_ends):
        leg = _safe_leg(world, mouse, path, lanes, occupied_ends) if collect_bags else path
        return _go(cmds, mouse, leg, occupied_ends, ends)

    # Здоровые разведчики без груза первыми резервируют направления.
    for m in sorted(arena.mice, key=lambda mouse: (mouse.coins, -mouse.hp, mouse.id)):
        if carriers is not None and m.id not in carriers:
            continue
        stop = (occupied - {m.pos}) | ends
        if world.in_spawn(m.id):
            path = _open_path(world, m.pos, center, lanes | world.spawn | world.hazards)
            _go(cmds, m, path, stop, ends)
            continue
        if m.hp <= 75 and m.cheese and m.pos not in lanes:
            # С 25 HP один кусок оставляет ровно 75 HP, удар шара смертелен.
            pieces = min(m.cheese, 2 if m.hp < 50 else 1)
            cmds.append(mouse_cmd(m.id, heal=pieces))
            continue
        fragile = m.hp <= 50 and not m.equipment.get("cap")
        avoid = blocked.copy()
        if carriers is not None:
            # Route around the squad instead of losing the entire move in a queue.
            avoid.update(occupied - {m.pos})
            avoid.update(ends)
        if fragile:
            avoid.update(c for c in world.hazards if arena.turn - world.hazard_turn.get(c, -99) > 3)
        new_cost = 3 if fragile else 1
        if collect_bags and m.coins:
            new_cost += min(m.coins, 5) if fragile else 1
        parent, cost = world.dijkstra(m.pos, avoid=avoid, new_cost=new_cost,
                                      max_cost=220, penalty=world.hazard_cost())
        exits = [c for c in cost if c not in stop and abs(c[0] - center[0]) <= 2
                 and abs(c[1] - center[1]) <= 2]
        if exits:
            advance(m, path_to(parent, min(exits, key=cost.get)), stop)
            continue
        plans.append((m, parent, cost))

    if collect_bags:
        supply = _assign_cheese(arena, world, plans, blocked | lanes, occupied | ends, center)
        for mid, path in supply.items():
            ends.add(path[-1])
            cmds.append(mouse_cmd(mid, path=path))
    else:
        supply = {}
    for m, parent, cost in plans:
        if m.id in supply:
            continue
        stop = (occupied - {m.pos}) | ends
        # Цена крюка включает обратный путь, если добыча уводит от центра.
        radius = dist(m.pos, center)
        offers = []
        for cell, item in loot.items():
            if cell not in cost or cell in stop or cell in targets or cell == m.pos:
                continue
            value = _supply(m, item)
            if collect_bags:
                if cell in world.hazards:
                    continue
                if cell in world.hidden_bags and m.id not in world.bag_visitors.get(cell, ()):
                    empty_slots = sum(not m.equipment.get(k) for k in ("belt", "boots", "armor", "cap"))
                    space = 5 + 2 * m.equipment.get("belt", 0) - m.coins
                    value += 7 * empty_slots + 5 * min(3, max(0, space))
                if item[1] and not m.cheese:
                    value += 25
            detour = cost[cell] + dist(cell, center) - radius
            if value and cost[cell] <= 65 and detour < value:
                offers.append((detour - value, cell))
        if offers:
            goal = min(offers)[1]
            targets.add(goal)
            if advance(m, path_to(parent, goal), stop):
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
                if (probe in world.free or probe in world.walls or probe in blocked
                        or probe in stop or probe in world.hazards):
                    continue
                crowded = any(dist(probe, other) < 9 for other in targets)
                candidate = (score + (25 if crowded else 0), cell, probe)
                if best is None or candidate < best:
                    best = candidate
        if best:
            _, cell, probe = best
            targets.add(probe)
            advance(m, path_to(parent, cell) + [probe], stop)
    return cmds, False
