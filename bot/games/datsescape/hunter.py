"""v4 `hunter`: охота на внешнем кольце вместо похода к центру.

Наблюдения test-2..test-4 (11.12):
- монет никто не сдаёт, очки лидеров — только убийства (~100 за раунд, смертей ~20, trapHits ~0);
- враги видны почти только у края карты (r > 400 при R ≈ 438), там же спавны без ловушек;
- наши мыши за 900 ходов не подходили к центру ближе r ≈ 250 и ловили 100+ люков/телепортов;
- рывок может идти с поворотами: правило требует только, чтобы последний шаг (в клетку цели)
  совпадал с направлением головы. Таких возможностей на записях в 3–4 раза больше, чем прямых.

Ход по приоритету:
1. Рывки: для каждой готовой мыши все видимые ею цели, до которых клетка «цель минус
   направление головы» достижима за дальность рывка. Сначала наборы рывков, которые убивают
   (суммарный урон одного хода ≥ HP), потом одиночные удары, если они оставляют цель на ≤ 50 HP
   или бьют сбоку/сзади.
2. Мышь в стартовой зоне выходит из неё (с 11-го хода спавн отнимает 10% HP за ход).
3. Лечение сыром при HP ≤ 50.
4. Погоня: видимый враг в радиусе, рывок будет готов к подходу. Останавливаемся за 2 клетки,
   последний шаг смотрит на врага, чтобы на следующем ходу он был в обзоре.
5. Патруль: туда, где недавно видели врагов, иначе фронтир внешнего кольца.
Все пути — Dijkstra, где непроверенная клетка (возможный люк) стоит дороже пройденной.
"""
from __future__ import annotations

import heapq
from itertools import combinations

from bot.games.datsescape.api import FACING, Arena, Mouse, mouse_cmd
from bot.games.datsescape.strategies import _ball_lanes, _hit_damage, runner
from bot.games.datsescape.world import World, path_to

NEW_COST = 3          # шаг по непроверенной клетке против 1 по пройденной
SEARCH_COST = 90      # обрезка Dijkstra для движения
HUNT_RADIUS = 30      # погоня: стоимость пути до врага
CHASERS_PER_ENEMY = 2
# v21: раненый враг (HP ≤ 50) убивается одним ударом в спину/сбоку, а кредит за убийство даёт
# только урон хода смерти. test-6: раненых врагов видели ~600 раз за раунд, атаковали 115;
# чаще всего рядом были только наши мыши на перезарядке, остальные патрулировали в стороне.
WOUNDED_HP = 50
WOUNDED_RADIUS = 60
WOUNDED_CHASERS = 4
FACE_RADIUS = 12      # стоящая мышь разворачивается к ближайшему видимому врагу в этом радиусе
TRAIL_TURNS = 25      # сколько ходов помним, где видели врага
RING_BAND = 25        # патрулируем фронтир не глубже R - RING_BAND: test-3 при R≈438 на r 380–420
                      # 41 люк, на r 420–440 — 6 при большем числе наших ходов там
HEAL_HP = 50
DASH_REACH = 11  # баланс 12.12: было 8. Враги рвутся на 9–11 клеток без сапог и сыра с test-49, дальше — ни разу


def _dash_options(m: Mouse, arena: Arena, world: World, occupied: set, lanes: set,
                  blocked: set) -> list[dict]:
    """Все рывки мыши m в этом ходу: путь до клетки перед целью + клетка цели."""
    d = FACING.get(m.facing)
    if not d or m.dash_cooldown > 0:
        return []
    reach = DASH_REACH + 2 * m.equipment.get("boots", 0)
    max_reach = reach + (3 if m.cheese > 0 else 0)
    targets = [e for e in arena.enemies if m.id in e.seen_by and e.immunity == 0]
    if not targets:
        return []
    # шаги по пути главнее, непроверенные клетки — тай-брейк (люк обрывает и рывок)
    parent, cost = _dash_search(world, m.pos, blocked - {m.pos}, max_reach)
    out = []
    for e in targets:
        ap = (e.pos[0] - d[0], e.pos[1] - d[1])
        if ap == m.pos:
            path, steps = [e.pos], 0
        else:
            if ap not in cost or ap in occupied or ap in lanes:
                continue
            steps = cost[ap] // 100
            path = path_to(parent, ap) + [e.pos]
        if steps > max_reach:
            continue
        straight = all(path[i][0] - (path[i - 1][0] if i else m.pos[0]) == d[0] and
                       path[i][1] - (path[i - 1][1] if i else m.pos[1]) == d[1] for i in range(len(path)))
        if world.no_bent_dash and not straight:
            continue
        out.append({"m": m, "e": e, "dmg": _hit_damage(m.facing, e.facing), "path": path,
                    "boost": steps > reach, "end": ap, "steps": steps})
    return out


def _dash_search(world: World, start, avoid: set, max_steps: int):
    """Dijkstra с весом 100 за шаг и +1 за непроверенную клетку, не дальше max_steps шагов."""
    parent = {start: None}
    cost = {start: 0}
    heap = [(0, start)]
    limit = 101 * max_steps
    while heap:
        c, p = heapq.heappop(heap)
        if c > cost[p] or c // 100 >= max_steps:
            continue
        for dx, dy in FACING.values():
            n = (p[0] + dx, p[1] + dy)
            if n not in world.free or n in avoid:
                continue
            nc = c + (100 if n in world.safe else 101)
            if nc > limit or nc >= cost.get(n, 1 << 30):
                continue
            cost[n] = nc
            parent[n] = p
            heapq.heappush(heap, (nc, n))
    return parent, cost


def _plan_dashes(options: list[dict], in_spawn: set, *, aggressive=False) -> list[dict]:
    """Сначала убийства (наборы до 3 рывков по одной цели), затем полезные одиночные удары."""
    chosen: list[dict] = []
    used_m: set = set()
    used_end: set = set()
    by_enemy: dict[str, list[dict]] = {}
    for o in options:
        by_enemy.setdefault(o["e"].id, []).append(o)

    def total(group, e) -> int:
        dmg = sorted(o["dmg"] for o in group)
        if e.equipment.get("armor", 0):
            dmg = dmg[:-1]  # броня съест один удар, считаем худший случай
        return sum(dmg)

    while True:
        best = None
        for eid, opts in by_enemy.items():
            opts = [o for o in opts if o["m"].id not in used_m and o["end"] not in used_end]
            if not opts:
                continue
            e = opts[0]["e"]
            for k in (1, 2, 3, 4):
                found = None
                for group in combinations(opts, k):
                    if len({o["m"].id for o in group}) < k or len({o["end"] for o in group}) < k:
                        continue
                    if total(group, e) >= e.hp:
                        key = (k, sum(o["boost"] for o in group), sum(o["steps"] for o in group))
                        if found is None or key < found[0]:
                            found = (key, group)
                if found:
                    key = (k, -e.coins, found[0])
                    if best is None or key < best[0]:
                        best = (key, found[1])
                    break
        if best is None:
            break
        if aggressive:
            del by_enemy[best[1][0]["e"].id]
        for o in best[1]:
            chosen.append(o)
            used_m.add(o["m"].id)
            used_end.add(o["end"])
    # одиночные удары без убийства: только без буста и если удар заметный
    hit_hp: dict[str, int] = {o["e"].id: 0 for o in chosen} if aggressive else {}
    rest = sorted((o for o in options if o["m"].id not in used_m and not o["boost"]
                   and o["m"].id not in in_spawn),
                  key=lambda o: (-o["dmg"], o["e"].hp, o["steps"]))
    for o in rest:
        if o["m"].id in used_m or o["end"] in used_end or o["e"].equipment.get("armor", 0):
            continue
        hp = hit_hp.get(o["e"].id, o["e"].hp)
        if hp <= 0:
            continue
        if (o["dmg"] >= 30 or hp - o["dmg"] <= HEAL_HP
                or (aggressive and not o["m"].immunity and o["steps"] <= 4)):
            chosen.append(o)
            used_m.add(o["m"].id)
            used_end.add(o["end"])
            hit_hp[o["e"].id] = hp - o["dmg"]
    return chosen


def _carriers(arena: Arena, world: World) -> set[str]:
    """Два постоянных места на поход. При потерях не отрываем охотников от боя."""
    ids = set()
    for m in sorted(arena.mice, key=lambda m: (-m.coins, -m.speed, m.id)):
        turn = world.first_seen[m.id][0]
        key = (m.id, turn)
        if key not in world.roles:
            count = sum(t == turn and role == "carry" for (_, t), role in world.roles.items())
            world.roles[key] = "carry" if count < 2 else "hunt"
        if world.roles[key] == "carry":
            ids.add(m.id)
    if len(ids) == len(arena.mice):
        return {m.id for m in arena.mice if m.coins}
    return ids


def hybrid(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    return hunter(arena, world, deadline, carriers=_carriers(arena, world))


def predator(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    """Возвращаем полный отряд только после непрерывной серии пустых обзоров."""
    ids = frozenset(m.id for m in arena.mice)
    isolated = (0 < len(ids) <= 2 and not arena.enemies
                and all(not m.immunity and not world.in_spawn(m.id) for m in arena.mice))
    if not isolated:
        world.isolated_since = None
    elif (ids != world.isolated_ids or world.isolated_since is None
          or arena.turn != world.isolated_turn + 1):
        world.isolated_since = arena.turn
    world.isolated_turn, world.isolated_ids = arena.turn, ids
    if (world.isolated_since is not None and arena.turn < 875
            and arena.turn - world.isolated_since + 1 >= (6 if len(ids) == 1 else 10)):
        world.isolated_since = None
        return [], True
    return hunter(arena, world, deadline, aggressive=True)


def _line_up(m: Mouse, enemy: Mouse, path: list, stop: set) -> list:
    """Выбираем последний шаг вдоль прямого участка до цели для следующего рывка."""
    if m.dash_cooldown > 1 or enemy.immunity > 1:
        return []
    cells = [m.pos] + path
    # На повороте иногда нужен ещё один шаг, иначе цель останется за углом.
    for i in (len(path) - 2, len(path) - 1):
        if not 1 <= i <= m.speed:
            continue
        if cells[i] in stop:
            continue
        direction = (cells[i][0] - cells[i - 1][0], cells[i][1] - cells[i - 1][1])
        if all((b[0] - a[0], b[1] - a[1]) == direction
               for a, b in zip(cells[i:], cells[i + 1:])):
            return path[:i]
    return []


def hunter(arena: Arena, world: World, deadline: float,
           extra_occupied: frozenset | set = frozenset(), *,
           carriers: set[str] | None = None, aggressive=False) -> tuple[list[dict], bool]:
    """extra_occupied — клетки других наших мышей, которых нет в arena.mice (v5 diver_split)."""
    if world.exit and carriers is None and not aggressive:
        return runner(arena, world, deadline)
    carriers = carriers or set()
    cmds: list[dict] = []
    lanes = _ball_lanes(arena, world)
    occupied = {e.pos for e in arena.enemies} | {m.pos for m in arena.mice} | set(extra_occupied)
    in_spawn = {m.id for m in arena.mice if world.in_spawn(m.id)}
    # 1. рывки (в свою стартовую зону снаружи не войти, люки и телепорты обходим)
    options = []
    for m in arena.mice:
        if m.id in carriers and m.coins:
            continue
        blocked = world.hazards | world.spawn
        if m.id not in in_spawn:
            blocked = blocked | world.own_spawn
        options += _dash_options(m, arena, world, occupied, lanes, blocked)
    done: set = set()
    ends: set = set()
    # Пустые сборщики и мыши в спавне участвуют только в добивании.
    attacks = _plan_dashes(options, in_spawn | carriers, aggressive=aggressive)
    damage = {}
    for o in attacks:
        cmds.append(mouse_cmd(o["m"].id, path=o["path"], target=o["e"].id, boost=o["boost"]))
        done.add(o["m"].id)
        ends.add(o["end"])
        if aggressive and not o["e"].equipment.get("armor"):
            eid = o["e"].id
            damage[eid] = damage.get(eid, 0) + o["dmg"]

    center = world.center()
    radius = world.radius()
    turn = arena.turn
    trail = [(c, t) for c, t in world.enemy_trail.items() if turn - t <= TRAIL_TURNS]
    frontier = None
    chasers: dict[str, int] = {}
    goals: list = []
    avoid_base = world.hazards | lanes | world.spawn
    for m in sorted(arena.mice, key=lambda m: (m.dash_cooldown, m.id)):
        if m.id in done or m.id in carriers:
            continue
        mine = m.id in in_spawn
        avoid = avoid_base - {m.pos}
        if not mine:
            avoid = avoid | world.own_spawn
        stop = occupied - {m.pos} | ends

        # 2. выйти из стартовой зоны: к оценке центра, в том числе через неизвестные клетки
        # (сервер обрежет путь о стену, а note_moves её запомнит). test-4: v3 топтался в
        # спавне и получил 30 ударов по 10 HP.
        if mine:
            if center and _go(cmds, m, _open_path(world, m.pos, center, avoid_base), stop, ends):
                continue
            ends.add(m.pos)
            continue

        # 3. лечение
        if m.hp <= HEAL_HP and m.cheese > 0:
            cmds.append(mouse_cmd(m.id, heal=1))
            ends.add(m.pos)
            continue

        parent, cost = world.dijkstra(m.pos, avoid=avoid, new_cost=NEW_COST, max_cost=SEARCH_COST)

        # 4. погоня (раненых — дальше и толпой)
        prey = []
        for e in arena.enemies:
            c = cost.get(e.pos)
            hp = e.hp - damage.get(e.id, 0)
            if hp <= 0:
                continue
            wounded = hp <= WOUNDED_HP
            if c is None or c > (WOUNDED_RADIUS if wounded else HUNT_RADIUS) or e.equipment.get("armor", 0):
                continue
            if chasers.get(e.id, 0) >= (WOUNDED_CHASERS if wounded else CHASERS_PER_ENEMY):
                continue
            arrive = max(1, c // (m.speed * 2))
            if m.dash_cooldown > arrive + 1 or e.immunity > arrive + 1:
                continue
            if aggressive:
                # Убийство стоит одно очко независимо от груза жертвы.
                score = c + hp / 4 - (24 if wounded else 0) + 4 * chasers.get(e.id, 0)
            else:
                score = c + e.hp / 4 - 5 * e.coins - (15 if wounded else 0)
            prey.append((score, e))
        if prey:
            _, e = min(prey, key=lambda t: t[0])
            chasers[e.id] = chasers.get(e.id, 0) + 1
            full = path_to(parent, e.pos)
            if aggressive:
                setup = _line_up(m, e, full, stop)
                if setup and _go(cmds, m, setup, stop, ends):
                    continue
            path = full[: max(0, len(full) - 2)][: m.speed]
            if path and _go(cmds, m, path, stop, ends):
                continue
            # уже рядом: повернуться к врагу, чтобы он был перед головой
            f = _facing_to(m.pos, full[0] if full else e.pos)
            if f and f != m.facing:
                cmds.append(mouse_cmd(m.id, facing=f))
            ends.add(m.pos)
            continue

        # 5. патруль: недавние следы врагов, затем фронтир внешнего кольца
        goal = None
        cand = [(c, t) for c, t in trail if c in cost and c not in stop and cost[c] > 3
                and all(abs(c[0] - g[0]) + abs(c[1] - g[1]) > 6 for g in goals)]
        if cand:
            goal = min(cand, key=lambda ct: cost[ct[0]] + 3 * (turn - ct[1]))[0]
        if goal is None:
            if frontier is None:
                frontier = world.frontier()
            ring = [c for c in frontier if c in cost and c not in stop and c != m.pos
                    and (center is None or radius is None or
                         ((c[0] - center[0]) ** 2 + (c[1] - center[1]) ** 2) ** 0.5 >= radius - RING_BAND)
                    and all(abs(c[0] - g[0]) + abs(c[1] - g[1]) > 10 for g in goals)]
            if ring:
                goal = min(ring, key=lambda c: cost[c] + 2 * world.visits.get(c, 0))
        if goal is None:
            far = [c for c in cost if c not in stop and cost[c] >= 5]
            if far:
                goal = min(far, key=lambda c: world.visits.get(c, 0) * 5 + cost[c])
        if goal is not None:
            goals.append(goal)
            if _go(cmds, m, path_to(parent, goal)[: m.speed], stop, ends):
                continue
        ends.add(m.pos)
        _face_enemy(cmds, m, arena.enemies)
    if carriers - done:
        from bot.games.datsescape.courier import _route
        delivery, _ = _route(arena, world, True, carriers=carriers - done, reserved=ends)
        cmds.extend(delivery)
    return cmds, False


def _face_enemy(cmds: list, m: Mouse, enemies: list) -> None:
    """Стоящая мышь смотрит на ближайшего врага: он в обзоре (цель рывка должна быть видна
    самой мыши) и его удар придётся в лоб (20 вместо 30–50)."""
    near = [e for e in enemies if abs(e.pos[0] - m.pos[0]) + abs(e.pos[1] - m.pos[1]) <= FACE_RADIUS]
    if not near:
        return
    e = min(near, key=lambda e: abs(e.pos[0] - m.pos[0]) + abs(e.pos[1] - m.pos[1]))
    d = FACING.get(m.facing)
    if d and (e.pos[0] - m.pos[0]) * d[0] + (e.pos[1] - m.pos[1]) * d[1] > 0:
        return  # уже перед головой
    f = _facing_to(m.pos, e.pos)
    if f and f != m.facing:
        cmds.append(mouse_cmd(m.id, facing=f))


def _open_path(world: World, start, center, avoid: set, radius: int = 12) -> list:
    """BFS по всему, что не стена (неизвестное тоже), до клетки ближе всего к center."""
    parent = {start: None}
    q = [start]
    best, best_d = start, (start[0] - center[0]) ** 2 + (start[1] - center[1]) ** 2
    depth = {start: 0}
    for p in q:
        if depth[p] >= radius:
            continue
        for dx, dy in FACING.values():
            n = (p[0] + dx, p[1] + dy)
            if n in parent or n in world.walls or n in avoid:
                continue
            parent[n] = p
            depth[n] = depth[p] + 1
            q.append(n)
            d = (n[0] - center[0]) ** 2 + (n[1] - center[1]) ** 2
            if d < best_d:
                best, best_d = n, d
    return path_to(parent, best)


def _facing_to(a, b) -> str | None:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) >= abs(dy) and dx:
        return "right" if dx > 0 else "left"
    if dy:
        return "down" if dy > 0 else "up"
    return None


def _go(cmds: list, m: Mouse, path: list, stop: set, ends: set) -> bool:
    path = path[: m.speed]
    while path and path[-1] in stop:
        path.pop()
    if not path:
        return False
    ends.add(path[-1])
    cmds.append(mouse_cmd(m.id, path=path))
    return True
