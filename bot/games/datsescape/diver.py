"""v5 `diver`: отряд колонной идёт к выходу в центре и сдаёт монеты.

Разбор test-2..test-4 (11.12, docs/night-log.md, v5):
- выход достижим: в test-4 лидер POSTроители взял 107 очков за 7 сданных монет, а одна
  сданная монета (15) стоит как 15 убийств;
- наши мыши не подходили к центру ближе r ≈ 260 при R ≈ 442, потому что каждая шла по новым
  клеткам сама: на новой клетке люк 0,9–1,3% за шаг и телепорт 0,4–0,9%, на пройденной люк
  0,03–0,4%; на единицу продвижения к центру мышь делает 1,8 шага по новым клеткам. Мышь
  переживает 1 люк (50% HP), второй убивает: ≈ 210 новых шагов ≈ 115 клеток к центру, отсюда
  предел r ≈ 260–330;
- до центра ≈ 440 × 1,8 ≈ 800 новых шагов ≈ 7–8 люков. Поодиночке не доходит никто, колонной
  люки достаются только ведущему, а запас всей колонны 5 мышей ≈ 10 люков (+50 HP за сыр).
  Поэтому ныряют все пять: у колонны из трёх запас ≈ 6 люков, это ниже ожидаемых 7–8.

Ход:
1. Рывки: наборы на убийство и одиночные удары ≥30 (v6), без буста: сыр нужен на лечение.
2. Мыши в стартовой зоне выходят из неё к центру.
3. Лечение при HP ≤ 50, с монетами при HP ≤ 75. Под шаром носитель сначала
   уходит на соседнюю проверенную клетку, если она свободна и вне траектории.
4. Выход известен: монеты рядом (если хватает ходов), затем на клетку выхода.
5. Добыча рядом: монеты, сыр, мешки с экипировкой в пустые слоты.
6. У центра, пока выход не найден: заканчиваем ходы на непроверенных клетках у центра
   (выход — зона 5×5, сработает, только если закончить ход на ней).
7. Ведущий идёт к фронтиру, взвешивая путь и расстояние до центра. В пределах одной группы
   здоровья мышь без монет ведёт колонну по новым клеткам, прикрывая носителей монет.
   Остальные идут за ней преимущественно по уже пройденным клеткам. Для носителя
   с 50 HP или меньше непроверенная клетка стоит 18 вместо 10.

`diver_split`: три мыши ныряют, две охотятся по v4 `hunter`. Когда ныряльщиков не осталось,
охотники ныряют сами (новый отряд появится только после гибели всех).
"""
from __future__ import annotations

import math
from dataclasses import replace

from bot.games.datsescape.api import FACING, Arena, Mouse, mouse_cmd
from bot.games.datsescape.world import World, path_to

# hunter и strategies импортируем внутри функций: strategies регистрирует diver при импорте,
# и прямой `import diver` первым иначе даёт круговой импорт

DIVERS = 5
LEAD_NEW_COST = 2       # ведущий: новая клетка против 1 за пройденную
FOLLOW_NEW_COST = 10    # колонна: почти только по пройденным клеткам
CARRIER_NEW_COST = 18   # раненый носитель может погибнуть от одного люка
LEAD_SEARCH = 600      # дальний фронтир конкурирует с ближним даже при небольшом продвижении
FOLLOW_SEARCH = 300
LEADER_RADIUS_BONUS = 12  # преимущество действующей ведущей в своей группе
CENTER_W = 5.0          # вес евклидова расстояния до центра при выборе фронтира
SWEEP_NEAR = 20         # с какого расстояния до центра ищем выход
SWEEP_R = 10            # клетки-кандидаты выхода: по Чебышёву от оценки центра
EXIT_MARGIN = 20        # запас ходов, чтобы успеть сдать монеты до конца раунда
ROUND_TURNS = 900
ITEM_VALUE = {"cap": 6, "boots": 6, "armor": 4, "belt": 3}  # кепка = ещё один люк


def _end_cell(c: dict, pos) -> tuple:
    p = c.get("path")
    if not p:
        return pos
    if "target" in c:
        return tuple(p[-2]) if len(p) > 1 else pos
    return tuple(p[-1])


def _roles(arena: Arena, world: World, n: int) -> dict[str, str]:
    """Роль фиксируется на поход: первые n мышей по id ныряют, остальные охотятся."""
    if world.exit_cells or n >= 5:
        return {m.id: "dive" for m in arena.mice}
    roles = {}
    for m in sorted(arena.mice, key=lambda m: m.id):
        t0 = world.first_seen.get(m.id, (arena.turn, m.pos))[0]
        key = (m.id, t0)
        if key not in world.roles:
            k = sum(1 for (_, t), r in world.roles.items() if t == t0 and r == "dive")
            world.roles[key] = "dive" if k < n else "hunt"
        roles[m.id] = world.roles[key]
    if "dive" not in roles.values():
        roles = {mid: "dive" for mid in roles}
    return roles


def _make(n: int):
    def strategy(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
        from bot.games.datsescape.hunter import hunter

        roles = _roles(arena, world, n)
        divers = [m for m in arena.mice if roles[m.id] == "dive"]
        hunters = [m for m in arena.mice if roles[m.id] != "dive"]
        cmds: list[dict] = []
        ends: set = set()
        if hunters:
            hc, _ = hunter(replace(arena, mice=hunters), world, deadline,
                           extra_occupied={m.pos for m in divers})
            pos = {m.id: m.pos for m in hunters}
            cmds += hc
            moving = {c["id"] for c in hc if c.get("path")}
            ends |= {_end_cell(c, pos[c["id"]]) for c in hc}
            ends |= {m.pos for m in hunters if m.id not in moving}
        if divers:
            cmds += _dive(arena, world, divers, ends)
        return cmds, False
    return strategy


diver = _make(DIVERS)
diver_split = _make(3)


def _loot(arena: Arena, world: World) -> dict:
    loot: dict = {}
    for c, n in world.coins.items():
        loot[c] = [n, 0, set()]
    for c, n in world.cheese.items():
        loot.setdefault(c, [0, 0, set()])[1] += n
    for b in arena.bags:
        e = loot.setdefault(b.pos, [0, 0, set()])
        e[0] += b.coins
        e[1] += b.cheese
        e[2] |= {k for k, v in b.items.items() if v}
    return loot


def _value(m: Mouse, item: list) -> int:
    belt = m.equipment.get("belt", 0)
    v = 0
    if item[0] and m.coins < 5 + 2 * belt:
        v += 15 * min(item[0], 5 + 2 * belt - m.coins)
    if item[1] and m.cheese < 2 + 2 * belt:
        v += 6
    v += sum(ITEM_VALUE.get(k, 0) for k in item[2] if not m.equipment.get(k, 0))
    return v


def _best_loot(m: Mouse, loot: dict, cost: dict, bad: set, coins_only: bool = False):
    best = None
    for c, item in loot.items():
        if c not in cost or c in bad or c == m.pos:
            continue
        v = 15 * min(item[0], max(0, 5 + 2 * m.equipment.get("belt", 0) - m.coins)) if coins_only \
            else _value(m, item)
        if v <= 0 or cost[c] > min(60, 3 * v):
            continue
        key = cost[c] - v
        if best is None or key < best[0]:
            best = (key, c)
    return best[1] if best else None


def _open_bfs(world: World, start, avoid: set, depth: int):
    """BFS по всему, что не стена (неизвестные клетки тоже): у центра клетки выхода
    могут не приходить в cells[]."""
    parent = {start: None}
    dist = {start: 0}
    q = [start]
    for p in q:
        if dist[p] >= depth:
            continue
        for dx, dy in FACING.values():
            n = (p[0] + dx, p[1] + dy)
            if n in parent or n in world.walls or n in avoid:
                continue
            parent[n] = p
            dist[n] = dist[p] + 1
            q.append(n)
    return parent, dist


def _cheb(a, b) -> int:
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def _sweep(world: World, m: Mouse, center, avoid: set, bad: set, radius: int = SWEEP_R):
    """Путь к ближайшей непроверенной клетке у центра (на ней наша мышь ещё не стояла)."""
    parent, dist = _open_bfs(world, m.pos, avoid - {m.pos}, 15)
    cand = [c for c in dist if c != m.pos and c not in bad and _cheb(c, center) <= radius
            and not world.visits.get(c)]
    if not cand:
        return None
    goal = min(cand, key=lambda c: (_cheb(c, center), dist[c]))
    return path_to(parent, goal)


def _turn_to_unknown(m: Mouse, world: World) -> dict | None:
    known = world.free | world.walls
    best = max(FACING, key=lambda f: sum(
        (m.pos[0] + FACING[f][0] * i, m.pos[1] + FACING[f][1] * i) not in known for i in range(1, 8)))
    return mouse_cmd(m.id, facing=best) if best != m.facing else None


def _dive(arena: Arena, world: World, divers: list[Mouse], ends: set) -> list[dict]:
    from bot.games.datsescape.hunter import HEAL_HP, _dash_options, _go, _open_path, _plan_dashes
    from bot.games.datsescape.strategies import _ball_lanes

    cmds: list[dict] = []
    lanes = _ball_lanes(arena, world)
    occupied = {e.pos for e in arena.enemies} | {m.pos for m in arena.mice}
    blocked_ends = {cell for cell, until in world.blocked_goal.items() if until > world.turn}
    in_spawn = {m.id for m in divers if world.in_spawn(m.id)}

    # 1. рывки: убийства и сильные одиночные удары, без буста
    options = []
    for m in divers:
        blocked = world.hazards | world.spawn
        if m.id not in in_spawn:
            blocked = blocked | world.own_spawn
        options += [o for o in _dash_options(m, arena, world, occupied, lanes, blocked)
                    if not o["boost"] and o["end"] not in ends]
    done: set = set()
    # v6: и одиночные удары ≥30 (бок/спина): в test-7 одиночный охотник шёл рядом с колонной
    # десятки ходов и добил троих, а 2ae стоял у него за спиной с готовым рывком и не бил
    for o in _plan_dashes(options, in_spawn):
        cmds.append(mouse_cmd(o["m"].id, path=o["path"], target=o["e"].id))
        done.add(o["m"].id)
        ends.add(o["end"])

    center = world.center()
    if center is None:
        return cmds
    exits = world.exit_cells
    turns_left = ROUND_TURNS - arena.turn
    avoid_base = world.hazards | lanes | world.spawn
    # ловушки не исключаем из графа, а делаем дорогими (люк в узком коридоре запирал колонну)
    penalty = world.hazard_cost()
    avoid_walk = lanes | world.spawn | world.own_spawn
    loot = _loot(arena, world)
    taken: set = set()
    vacated: set = set()
    rest = [m for m in divers if m.id not in done]

    # 2. выйти из стартовой зоны
    for m in rest:
        if m.id in in_spawn:
            stop = occupied - {m.pos} | ends | blocked_ends
            if not _go(cmds, m, _open_path(world, m.pos, center, avoid_base), stop, ends):
                ends.add(m.pos)
    out = [m for m in rest if m.id not in in_spawn]
    if not out:
        return cmds

    def dc(p) -> float:
        return math.hypot(p[0] - center[0], p[1] - center[1])

    def lead_key(m: Mouse):
        health_group = 2 if m.hp >= 100 else 1 if m.hp > 50 else 0
        radius_bonus = LEADER_RADIUS_BONUS if m.id == world.leader else 0
        return health_group, not m.coins, radius_bonus - dc(m.pos)

    leader = max(out, key=lead_key)
    world.leader = leader.id
    order = [leader] + sorted((m for m in out if m is not leader),
                              key=lambda m: abs(m.pos[0] - leader.pos[0]) + abs(m.pos[1] - leader.pos[1]))
    lead_goal = None
    frontier = None
    for m in order:
        is_lead = m is leader
        stop = (occupied - vacated - {m.pos}) | ends | world.hazards | blocked_ends
        # 3. лечение
        # Шар наносит 75 урона: с грузом лучше потратить сыр до удара.
        heal_hp = 75 if m.coins else HEAL_HP
        if m.hp <= heal_hp and m.cheese > 0:
            if m.coins and m.pos in lanes and not m.equipment.get("cap"):
                neighbors = {(m.pos[0] + dx, m.pos[1] + dy) for dx, dy in FACING.values()}
                escape = min(
                    (neighbors & world.safe & world.free) - stop - avoid_walk,
                    key=lambda cell: (dc(cell), cell),
                    default=None,
                )
                if escape is not None and _go(cmds, m, [escape], stop, ends):
                    vacated.add(m.pos)
                    if is_lead:
                        lead_goal = escape
                    continue
            cmds.append(mouse_cmd(m.id, heal=1))
            ends.add(m.pos)
            if is_lead:
                lead_goal = m.pos
            continue
        avoid = (avoid_base | world.own_spawn) - {m.pos}
        follow_new_cost = CARRIER_NEW_COST if m.coins and m.hp <= 50 else FOLLOW_NEW_COST
        parent, cost = world.dijkstra(m.pos, avoid=avoid_walk - {m.pos}, penalty=penalty,
                                      new_cost=LEAD_NEW_COST if is_lead else follow_new_cost,
                                      max_cost=LEAD_SEARCH if is_lead else FOLLOW_SEARCH)
        bad = stop | taken
        goal = None
        path = None
        # 4. выход известен: монеты рядом, потом сдача
        reach = [e for e in exits if e in cost]
        if reach:
            e = min(reach, key=cost.__getitem__)
            if turns_left > cost[e] // max(1, m.speed) + EXIT_MARGIN:
                goal = _best_loot(m, loot, cost, bad, coins_only=True)
            if goal is None:
                free_exits = [x for x in reach if x not in ends]
                if free_exits:
                    goal = min(free_exits, key=cost.__getitem__)
                else:  # все известные клетки выхода заняты этим ходом: соседние клетки зоны
                    path = _sweep(world, m, e, avoid, bad, radius=2)
                    goal = e if path is None else None
        # 5. добыча рядом
        if goal is None and path is None:
            goal = _best_loot(m, loot, cost, bad)
        # 6. поиск выхода у центра
        if goal is None and path is None and not exits and dc(m.pos) <= SWEEP_NEAR:
            path = _sweep(world, m, center, avoid, bad)
        # 7. ведущий к фронтиру, остальные за ним
        if goal is None and path is None:
            if is_lead or lead_goal is None:
                if frontier is None:
                    frontier = world.frontier()
                goal = _frontier_goal(world, m, cost, center, bad, frontier)
                if goal is None:
                    cand = [c for c in cost if c not in bad and c != m.pos]
                    if cand:
                        goal = min(cand, key=lambda c: cost[c] + CENTER_W * dc(c) + 3 * world.visits.get(c, 0))
                    if is_lead:
                        # ведущему некуда идти (карман после телепорта): колонна идёт сама
                        lead_goal = None
                        if goal is not None and _go(cmds, m, path_to(parent, goal), stop, ends):
                            vacated.add(m.pos)
                        else:
                            ends.add(m.pos)
                        continue
            else:
                # Сближаемся с колонной, предпочитая путь, который приближает к выходу.
                goal = min(
                    (c for c in cost if c != m.pos and c not in bad),
                    key=lambda c: (
                        cost[c]
                        + 4 * (abs(c[0] - lead_goal[0]) + abs(c[1] - lead_goal[1]))
                        + 2 * dc(c)
                    ),
                    default=m.pos,
                )
        if goal is not None and path is None:
            if goal in loot or goal in exits:
                taken.add(goal)
            path = path_to(parent, goal)
        elif path:
            taken.add(path[-1])
        if path and _go(cmds, m, path, stop, ends):
            vacated.add(m.pos)
            if is_lead:
                lead_goal = tuple(cmds[-1]["path"][-1])
            continue
        if is_lead:
            lead_goal = m.pos
        turn = _turn_to_unknown(m, world)
        if turn:
            cmds.append(turn)
        ends.add(m.pos)
    return cmds


def _frontier_goal(world: World, m: Mouse, cost: dict, center, bad: set, frontier: set):
    cand = [c for c in frontier if c in cost and c not in bad and c != m.pos]
    if not cand:
        return None
    return min(cand, key=lambda c: cost[c] + CENTER_W * math.hypot(c[0] - center[0], c[1] - center[1])
               + 3 * world.visits.get(c, 0))
