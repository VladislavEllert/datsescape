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


# --- runner: v2 после тестового раунда 1 (11.12) ---------------------------------
# Наблюдения test-1: ни одна из 223 команд не эвакуировала монету; 2/3 наших ходов
# обрезались collision (цель на клетке, где стоит чужая мышь); шары убили 9 мышей.
# Отсюда: всем отрядом пробиваемся к центру, по пути подбираем монеты и мешки,
# не заканчиваем ход на клетке с мышью, обходим полосы шаров, бьём рывком тех,
# кого можно добить или у кого есть монеты.

from bot.games.datsescape.api import FACING  # noqa: E402

COIN_DETOUR = 25      # насколько далеко отклоняемся за монетой, пока выход не найден
CENTER_WEIGHT = 1.0   # вес расстояния до центра при выборе фронтира
ROUND_TURNS = 900
BALL_REACH = 7        # шар 6 клеток за ход + 1 запаса (v2–v3 считали 5)


def _ball_lanes(arena: Arena, world: World) -> set:
    """Клетки, которые шар может пересечь за этот ход, с отскоком от стен.
    Организаторы 11.12: шар катится 6 клеток за ход (не 4, как в PDF); берём 7 с запасом.
    Шары из памяти (видели 1–3 хода назад) сначала докатываем до текущего хода.
    Неактивный шар (только что ударил) тоже катится, поэтому учитываем все."""
    lanes = set()
    now = [(arena.turn, b.pos, b.facing) for b in arena.balls]
    old = [b for b in world.balls_seen if b[0] < arena.turn]
    for t0, pos, facing in now + old:
        dx, dy = FACING.get(facing, (0, 0))
        if not (dx or dy):
            continue
        p = pos
        skip = (arena.turn - t0) * 6
        for i in range(skip + BALL_REACH):
            n = (p[0] + dx, p[1] + dy)
            if n in world.walls:
                dx, dy = -dx, -dy
                n = (p[0] + dx, p[1] + dy)
                if n in world.walls:
                    break
            p = n
            if i >= skip - 1:
                lanes.add(p)
        if not skip:
            lanes.add(pos)
    return lanes


def _hit_damage(attacker_facing: str, target_facing: str) -> int:
    if attacker_facing == target_facing:
        return 50  # бьём в спину
    a, t = FACING[attacker_facing], FACING[target_facing]
    if a[0] == -t[0] and a[1] == -t[1]:
        return 20  # в лоб
    return 30


def _try_dash(m: Mouse, arena: Arena, world: World) -> dict | None:
    if m.dash_cooldown > 0:
        return None
    d = FACING.get(m.facing)
    if not d:
        return None
    reach = 8 + 2 * m.equipment.get("boots", 0)
    best = None
    for e in arena.enemies:
        if m.id not in e.seen_by or e.immunity > 0:
            continue
        vx, vy = e.pos[0] - m.pos[0], e.pos[1] - m.pos[1]
        k = vx * d[0] + vy * d[1]
        if k < 1 or (vx, vy) != (d[0] * k, d[1] * k):
            continue
        boost = False
        if k - 1 > reach:
            if k - 1 <= reach + 3 and m.cheese > 0:
                boost = True
            else:
                continue
        cells = [(m.pos[0] + d[0] * i, m.pos[1] + d[1] * i) for i in range(1, k + 1)]
        if any(c in world.walls for c in cells[:-1]):
            continue
        dmg = 0 if e.equipment.get("armor", 0) else _hit_damage(m.facing, e.facing)
        kill = dmg >= e.hp
        value = 15 * e.coins + (10 if kill else 0) + dmg / 10
        if dmg and (best is None or value > best[0]):
            best = (value, mouse_cmd(m.id, path=cells, target=e.id, boost=boost))
    return best[1] if best else None


HUNT = False          # охота: поворот к врагу на линии и сближение (runner_hunt)
HUNT_RADIUS = 14


def _face_enemy(m: Mouse, arena: Arena, world: World) -> dict | None:
    """Рывок готов, враг на прямой без стен в пределах дальности, но не перед головой:
    поворачиваемся к нему, чтобы ударить следующим ходом."""
    if m.dash_cooldown > 0:
        return None
    reach = 8 + 2 * m.equipment.get("boots", 0)
    for e in sorted(arena.enemies, key=lambda e: abs(e.pos[0] - m.pos[0]) + abs(e.pos[1] - m.pos[1])):
        if e.immunity > 1 or e.equipment.get("armor", 0):
            continue
        vx, vy = e.pos[0] - m.pos[0], e.pos[1] - m.pos[1]
        if (vx and vy) or not (vx or vy):
            continue
        k = abs(vx) + abs(vy)
        if k - 1 > reach:
            continue
        d = (vx // k, vy // k)
        if any((m.pos[0] + d[0] * i, m.pos[1] + d[1] * i) in world.walls for i in range(1, k)):
            continue
        f = next(n for n, v in FACING.items() if v == d)
        if f != m.facing:
            return mouse_cmd(m.id, facing=f)
        return None
    return None


def runner(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    cmds: list[dict] = []
    taken: set = set()
    center = world.center()
    lanes = _ball_lanes(arena, world)
    occupied = {e.pos for e in arena.enemies} | {m.pos for m in arena.mice}
    blocked = {c for c, until in world.blocked_goal.items() if until > world.turn}
    avoid = world.hazards | lanes
    loot = dict(world.coins)
    for b in arena.bags:
        if b.coins:
            loot[b.pos] = loot.get(b.pos, 0) + b.coins
    frontier = world.frontier()
    turns_left = ROUND_TURNS - arena.turn
    ends: set = set()

    for m in sorted(arena.mice, key=lambda m: (-m.coins, m.id)):
        dash = _try_dash(m, arena, world)
        if dash:
            cmds.append(dash)
            continue
        if HUNT:
            turn = _face_enemy(m, arena, world)
            if turn:
                cmds.append(turn)
                ends.add(m.pos)
                continue
        parent, dist = world.bfs(m.pos, avoid=avoid - {m.pos})
        bad = occupied - {m.pos} | blocked | ends | taken
        cap = _capacity(m)
        goal = None
        if HUNT and m.dash_cooldown <= 1 and not world.exit:
            prey = [e for e in arena.enemies if e.pos in dist and dist[e.pos] <= HUNT_RADIUS
                    and e.immunity <= 1 and not e.equipment.get("armor", 0)]
            if prey:
                e = min(prey, key=lambda e: dist[e.pos] - 3 * e.coins + e.hp / 25)
                path = path_to(parent, e.pos)[: m.speed]
                while path and (path[-1] in occupied or path[-1] in ends):
                    path.pop()
                if path:
                    ends.add(path[-1])
                    cmds.append(mouse_cmd(m.id, path=path))
                    continue
        if world.exit and world.exit in dist:
            near_loot = [c for c in loot if c in dist and dist[c] <= 15 and c not in bad]
            if m.coins < cap and near_loot and turns_left > dist[world.exit] // max(1, m.speed) + 20:
                goal = min(near_loot, key=dist.__getitem__)
            else:
                goal = world.exit
        if goal is None and m.coins < cap:
            near_loot = [c for c in loot if c in dist and dist[c] <= COIN_DETOUR and c not in bad]
            if near_loot:
                goal = min(near_loot, key=lambda c: dist[c] - 3 * loot[c])
        if goal is None and center is not None:
            cand = [c for c in frontier if c in dist and c not in bad and c != m.pos]
            if not cand:  # фронтира нет: просто ближайшая к центру известная клетка
                cand = [c for c in dist if c not in bad and c != m.pos]
            if cand:
                goal = min(cand, key=lambda c: dist[c] + CENTER_WEIGHT * _dist(c, center)
                           + 2 * world.visits.get(c, 0))
        if goal is None:
            continue
        taken.add(goal)
        path = path_to(parent, goal)[: m.speed]
        while path and (path[-1] in occupied or path[-1] in ends):
            path.pop()
        if path:
            ends.add(path[-1])
            cmds.append(mouse_cmd(m.id, path=path))
        else:
            # стоим: повернуться туда, где больше неизвестного, чтобы открыть обзор
            known = world.free | world.walls
            best = max(FACING, key=lambda f: sum(
                (m.pos[0] + FACING[f][0] * i, m.pos[1] + FACING[f][1] * i) not in known for i in range(1, 8)))
            if best != m.facing:
                cmds.append(mouse_cmd(m.id, facing=best))
            ends.add(m.pos)
    return cmds, False


STRATEGIES["runner"] = runner


def runner_hunt(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    """v3: runner + охота. Test-2: очки дают только убийства (никто не сдал монету),
    лидер Hydra 102 убийства; у нас 6 рывков на 229 врагов в 9 клетках."""
    global HUNT
    HUNT = True
    try:
        return runner(arena, world, deadline)
    finally:
        HUNT = False


STRATEGIES["runner_hunt"] = runner_hunt


# v4: охота на внешнем кольце, рывки с поворотом, обход непроверенных клеток (hunter.py)
from bot.games.datsescape.hunter import hunter, hybrid, predator  # noqa: E402

STRATEGIES["hunter"] = hunter
STRATEGIES["hybrid"] = hybrid
STRATEGIES["predator"] = predator

from bot.games.datsescape.slayer import slayer  # noqa: E402

STRATEGIES["slayer"] = slayer


# v5: весь отряд колонной к выходу в центре, сдача монет (diver.py); diver_split — 3 ныряют, 2 охотятся
from bot.games.datsescape.diver import diver, diver_split  # noqa: E402

STRATEGIES["diver"] = diver
STRATEGIES["diver_split"] = diver_split

from bot.games.datsescape.courier import courier, scavenger  # noqa: E402

STRATEGIES["courier"] = courier
STRATEGIES["scavenger"] = scavenger
