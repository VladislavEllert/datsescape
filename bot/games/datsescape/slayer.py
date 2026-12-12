"""`slayer`: охота ради числа убийств, ход выбирается по ожидаемой пользе.

Монеты и центр игнорируем (решение команды 12.12). Все числа ниже сняты с записей
20261212-080740…133534, единица пользы — одно убийство.

Ход:
1. Готовые рывки: наборы ударов по цели сравниваются с лучшей альтернативой каждой мыши
   (подготовка к следующему ходу). По цели на перезарядке рывок не срывается, готовая цель
   уходит своим рывком примерно в 14% случаев.
2. Для остальных мышей перебираем конечные состояния (клетка, направление), в том числе поворот
   на месте и лечение: ожидаемый удар следующим ходом минус ожидаемый урон. Удары врага этого
   хода приходят до движения, поэтому от них помогает только поворот; ход уводит из-под ударов
   следующего хода.
3. Если врагов поблизости нет, отряд идёт к общей цели и держится вместе.
4. Остаток отряда (1–2 мыши) без добивания отзываем, когда новый отряд
   за оставшиеся ходы принесёт больше, чем стоят штраф и простой. Тройка идёт на размен.
"""
from __future__ import annotations

import math
import time
from itertools import combinations

from bot.games.datsescape.api import FACING, Arena, Cell, Mouse, mouse_cmd
from bot.games.datsescape.hunter import (NEW_COST, RING_BAND, SEARCH_COST, TRAIL_TURNS, _dash_options,
                                         _open_path)
from bot.games.datsescape.strategies import _ball_lanes, _hit_damage
from bot.games.datsescape.world import World, path_to

LAST_TURN = 899
RECALL_IDLE = 10      # 6 ходов от запроса отзыва до нового отряда и ещё ~4 на выход из спавна:
                      # в первые 10 ходов отряд убивает вдвое реже (test-45, test-46)
# Убийств за ход по test-45/46. Весь раунд test-46 за вычетом штрафов дал 0,13 за ход, поэтому
# тройку менять выгодно, а четвёрку (0,17) нет.
FRESH_RATE = 0.19
REST_RATE = {1: 0.03, 2: 0.06, 3: 0.08}
DEATH_RATE = 0.04     # смертей за ход у нового отряда
LIFE = 90             # примерно столько ходов новый отряд держит темп
TRADE_CAUTION = 0.1   # доля ожидаемого урона в оценке, когда тройка идёт на размен
PATROL_TURNS = 25     # дольше к одной цели патруля не идём
PATROL_MEMORY = 60
STALE_AFTER = 4       # след не нужен, если через столько ходов клетка пуста
KILL_WAIT = 0.12      # отзыв откладываем, если следующим ходом убьём с такой пользой…
KILL_WAIT_TURNS = 3   # …но не дольше стольких ходов подряд
RECALL_PAUSE = 6      # после отказа ждём 6, 12, 24… ходов и всё это время охотимся
NEAR = 14             # манхэттен, на котором враг участвует в расчёте хода
REACH = 8
COHESION = 8          # отставший от ведущего дальше этого сначала догоняет
GROUP = 12            # кучей считаем своих в этом радиусе: вся пятёрка вместе даёт 14,4 убийства
                      # на 100 ходов, кучка 2–3 мыши — 6,5–8,2
CONTACT = 8           # враг ближе — мышь в бою и к своим не возвращается
KEEP_AWAY = 5         # на перезарядке держимся не ближе: 74% смертей в 1–3 хода после рывка
DASH_COST = 0.02
EARLY_COST = 0.02     # за каждый ход иммунитета, который сгорает из-за несмертельного удара. Раньше такие
                      # удары ждали 2 ходов до конца: на 3–5-м ходу отряда враг рядом в 67–80%
                      # случаев, а рывков 0,3 за ход против 0,95 потом (test-46…52)
IDLE_SHARE = 0.6      # ожидание выгоднее удара, только если подготовка заметно лучше
STUCK_TURNS = 5
SEND_RESERVE = 0.56  # test-51: 15 из 21 команд при nextTurnIn < 0,8 с опоздали
CALC_LIMIT = 0.24     # с на прогнозы, остальное оставляем на статическую оценку и патруль

# Вероятность, что мы добьём врага с таким HP за 8 ходов, если не бить сейчас.
_FOE = ((0, 1.0), (20, 0.5), (30, 0.45), (50, 0.38), (70, 0.17), (80, 0.12), (1000, 0.07))
# Ценность своей мыши с таким HP: ≤50 добивают с вероятностью ~0,7 за ход под ударом.
_OWN = ((0, 0.0), (20, 0.3), (30, 0.38), (50, 0.5), (70, 0.65), (80, 0.72), (1000, 0.82))


def _table(table, hp: int) -> float:
    return next(v for limit, v in table if hp <= limit)


def _visible(free: set, blockers: set, a: Cell, b: Cell) -> bool:
    """Отрезок между центрами клеток. Точное прохождение через угол обзор не закрывает."""
    x, y = a
    dx, dy = b[0] - x, b[1] - y
    nx, ny = abs(dx), abs(dy)
    sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
    ix = iy = 0
    while ix < nx or iy < ny:
        t = (1 + 2 * ix) * ny - (1 + 2 * iy) * nx
        if t <= 0:
            x += sx
            ix += 1
        if t >= 0:
            y += sy
            iy += 1
        if (x, y) != b and ((x, y) not in free or (x, y) in blockers):
            return False
    return True


def _segment(a: Cell, b: Cell) -> set:
    """Клетки между a и b, стоя в которых мышь закроет обзор."""
    cells = set()
    x, y = a
    nx, ny = abs(b[0] - x), abs(b[1] - y)
    sx, sy = (1 if b[0] > x else -1), (1 if b[1] > y else -1)
    ix = iy = 0
    while ix < nx or iy < ny:
        t = (1 + 2 * ix) * ny - (1 + 2 * iy) * nx
        if t <= 0:
            x += sx
            ix += 1
        if t >= 0:
            y += sy
            iy += 1
        cells.add((x, y))
    return cells - {b}


def _man(a: Cell, b: Cell) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


class _Field:
    """Геометрия одного хода: расстояния, обзор и возможность рывка, всё с кешем."""

    def __init__(self, world: World, arena: Arena, lanes: set):
        self.free = world.free
        self.walls_for_path = world.hazards | world.spawn | world.own_spawn
        self.lanes = lanes
        self.enemy_cells = {e.pos for e in arena.enemies}
        self._dist: dict[Cell, dict[Cell, int]] = {}
        self._walk: dict[Cell, dict[Cell, int]] = {}
        self._los: dict[tuple[Cell, Cell], bool] = {}

    def dist(self, start: Cell) -> dict[Cell, int]:
        """Шаги не дальше REACH + 2 (с сапогами). Сквозь мышей проходить можно."""
        d = self._dist.get(start)
        if d is None:
            d = {start: 0}
            q = [start]
            for p in q:
                k = d[p] + 1
                if k > REACH + 2:
                    break
                x, y = p
                for n in ((x, y - 1), (x, y + 1), (x - 1, y), (x + 1, y)):
                    if n not in d and n in self.free and n not in self.walls_for_path:
                        d[n] = k
                        q.append(n)
            self._dist[start] = d
        return d

    def walk(self, start: Cell) -> dict[Cell, int]:
        if start not in self._walk:
            self._walk[start] = _reach_map(self.free, start, 40, self.walls_for_path)
        return self._walk[start]

    def sees(self, a: Cell, b: Cell, blockers: set) -> bool:
        """Стены кешируются, мыши проверяются отдельно: их набор зависит от плана."""
        key = (a, b) if a < b else (b, a)
        ok = self._los.get(key)
        if ok is None:
            ok = self._los[key] = _visible(self.free, set(), a, b)
        return ok and (not blockers or _visible(self.free, blockers - {a, b}, a, b))

    def strike(self, p: Cell, f: str, target: Cell, reach: int, occupied: set, blockers: set) -> bool:
        """Достанет ли рывком цель мышь, стоящая в p с направлением f."""
        v = FACING[f]
        if (target[0] - p[0]) * v[0] + (target[1] - p[1]) * v[1] < 0:
            return False
        ap = (target[0] - v[0], target[1] - v[1])
        if ap != p and (ap in occupied or self.dist(p).get(ap, 99) > reach):
            return False
        return self.sees(p, target, blockers)


def _end_states(field: _Field, m: Mouse, stop: set) -> dict[tuple[Cell, str], int]:
    """Все (клетка, направление) после обычного хода -> число шагов."""
    d = field.dist(m.pos)
    out = {}
    for c, k in d.items():
        if not k or k > m.speed or c in stop:
            continue
        for f, v in FACING.items():
            steps = d.get((c[0] - v[0], c[1] - v[1]), 99) + 1
            if steps <= m.speed:
                out[(c, f)] = steps
    return out


def _path(field: _Field, m: Mouse, end: Cell, facing: str) -> list[Cell]:
    d = field.dist(m.pos)
    v = FACING[facing]
    c = (end[0] - v[0], end[1] - v[1])
    back = [end]
    while c != m.pos:
        back.append(c)
        c = next(n for dx, dy in FACING.values()
                 if d.get(n := (c[0] + dx, c[1] + dy), 99) == d[c] - 1)
    return back[::-1]


def _futures(field: _Field, e: Mouse, ours: list[Mouse]) -> list[tuple[Cell, str, float]]:
    """Куда враг уйдёт к следующему ходу: 0,3 — полный ход, 0,25 — короткий. Вдвое чаще от нас."""
    states = _end_states(field, e, field.enemy_cells)
    if not states:
        return []
    d = field.dist(e.pos)
    near = min((m.pos for m in ours), key=lambda p: _man(p, e.pos))
    base = _man(near, e.pos)
    full, short = [], []
    for (c, f), steps in states.items():
        if steps != d[c]:
            continue  # петли почти не встречаются
        (full if steps == e.speed else short).append((c, f, 2.0 if _man(c, near) > base else 1.0))
    out = []
    for group, weight in ((full, 0.3), (short, 0.25)):
        total = sum(w for _, _, w in group)
        out += [(c, f, weight * w / total) for c, f, w in group]
    return out


class _Plan:
    """Оценка конечных состояний мышей на один ход."""

    def __init__(self, arena: Arena, world: World, field: _Field, ours: list[Mouse], limit: float,
                 trade: bool = False):
        self.field, self.ours, self.trade = field, ours, trade
        self.caution = TRADE_CAUTION if trade else 1.0
        self.enemies = [e for e in arena.enemies if any(_man(e.pos, m.pos) <= NEAR for m in ours)]
        self.futures: dict[str, list] = {}
        self.limit = limit
        # Распределение HP врага с учётом уже назначенных ударов.
        self.hp = {e.id: {e.hp: 1.0} for e in self.enemies}
        self.lines: list[tuple[set, float]] = []  # чужой обзор цели, который нельзя закрывать
        self._risk: dict[tuple, float] = {}
        self._hits: dict[tuple, list] = {}
        # Рывки врагов этого хода приходят в текущую клетку мыши.
        self.now: dict[str, list[tuple[Mouse, float]]] = {m.id: [] for m in ours}
        for e in self.enemies:
            if e.dash_cooldown:
                continue
            reach = REACH + 2 * e.equipment.get("boots", 0)
            occ = (field.enemy_cells | {m.pos for m in ours}) - {e.pos}
            seen = [m for m in ours if not m.immunity and _man(m.pos, e.pos) <= reach + 1
                    and field.strike(e.pos, e.facing, m.pos, reach, occ - {m.pos}, occ)]
            for m in seen:
                self.now[m.id].append((e, 0.7 if len(seen) > 1 else 1.0))

    def future(self, e: Mouse) -> list:
        if e.id not in self.futures:
            self.futures[e.id] = [] if not self.limit else _futures(self.field, e, self.ours)
        return self.futures[e.id]

    def foe(self, eid: str) -> float:
        return sum(p * _table(_FOE, hp) for hp, p in self.hp[eid].items())

    def gain(self, eid: str, dmg: int, q: float) -> float:
        return q * sum(p * (_table(_FOE, max(0, hp - dmg)) - _table(_FOE, hp))
                       for hp, p in self.hp[eid].items() if hp > 0)

    def hit(self, eid: str, dmg: int, q: float) -> None:
        new: dict[int, float] = {}
        for hp, p in self.hp[eid].items():
            left = max(0, hp - dmg)
            new[left] = new.get(left, 0.0) + p * q
            new[hp] = new.get(hp, 0.0) + p * (1 - q)
        self.hp[eid] = new

    def loss_now(self, m: Mouse, facing: str, hp: int | None = None) -> float:
        """Ожидаемая потеря от рывков врагов в этом ходу при таком направлении головы."""
        hp = hp or m.hp
        state = {hp: 1.0}
        for e, share in self.now[m.id]:
            dmg = _hit_damage(e.facing, facing)
            if m.dash_cooldown:
                q = 0.7 if dmg >= hp else {20: 0.25, 30: 0.36, 50: 0.41}[dmg]
            else:
                q = 0.3 if dmg >= hp else {20: 0.11, 30: 0.1, 50: 0.25}[dmg]
            q *= share
            new: dict[int, float] = {}
            for h, p in state.items():
                new[h] = new.get(h, 0.0) + p * (1 - q)
                left = max(0, h - dmg)
                new[left] = new.get(left, 0.0) + p * q
            state = new
        heal = _table(_OWN, hp) - _table(_OWN, m.hp)
        loss = _table(_OWN, hp) - sum(p * _table(_OWN, h) for h, p in state.items())
        return self.caution * loss - heal

    def loss_next(self, m: Mouse, p: Cell, facing: str, hp: int | None = None,
                  exposed: bool = False) -> float:
        """Ожидаемая потеря от рывков следующего хода в клетке p.
        exposed — мышь снимет иммунитет своей атакой."""
        if m.immunity > 1 and not exposed:
            return 0.0
        hp = hp or m.hp
        key = (m.id, p, facing, hp)
        if key in self._risk:
            return self._risk[key]
        loss = 0.0
        value = _table(_OWN, hp)
        for e in self.enemies:
            if e.dash_cooldown > 1 or _man(e.pos, p) > NEAR:
                continue
            alive = 1 - self.hp[e.id].get(0, 0.0)
            reach = REACH + 2 * e.equipment.get("boots", 0)
            others = self.field.enemy_cells - {e.pos}

            def harm(c, f, weight):
                if _man(c, p) > reach + 1 or not self.field.strike(c, f, p, reach, others, others):
                    return 0.0
                dmg = _hit_damage(f, facing)
                return weight * (2 if dmg >= hp else 1) * (value - _table(_OWN, max(0, hp - dmg)))

            loss += alive * harm(e.pos, e.facing, 0.15)
            for c, f, w in self.future(e):
                loss += alive * harm(c, f, 0.2 * w)
        loss *= self.caution
        self._risk[key] = loss
        return loss

    def hits(self, m: Mouse, p: Cell, facing: str, blockers: set) -> list[tuple[str, int, float]]:
        """Удары следующего хода из состояния (p, facing): (враг, урон, вероятность).
        Вероятность удара ≈ 0,2 · «достаём стоящую цель» + 0,5 · покрытие её будущих клеток
        (цель на перезарядке чуть предсказуемее)."""
        reach = REACH + 2 * m.equipment.get("boots", 0)
        key = (m.id, p, facing, frozenset(b for b in blockers if _man(b, p) <= reach))
        if key in self._hits:
            return self._hits[key]
        out = []
        for e in self.enemies:
            if e.immunity > 1 or e.equipment.get("armor", 0) or _man(e.pos, p) > NEAR:
                continue
            others = blockers - {e.pos, p}
            chance: dict[int, float] = {}
            static = 0.25 if e.dash_cooldown else 0.2
            if _man(e.pos, p) <= reach + 1 and self.field.strike(p, facing, e.pos, reach, others, others):
                chance[_hit_damage(facing, e.facing)] = static
            for c, f, w in self.future(e):
                if _man(c, p) <= reach + 1 and c != p and self.field.strike(p, facing, c, reach, set(), set()):
                    dmg = _hit_damage(facing, f)
                    chance[dmg] = chance.get(dmg, 0.0) + 0.5 * w
            out += [(e.id, dmg, q) for dmg, q in chance.items()]
        self._hits[key] = out
        return out

    def prepare(self, m: Mouse, p: Cell, facing: str, blockers: set) -> tuple[float, str | None]:
        """Польза лучшего удара следующим ходом и его цель."""
        total: dict[str, float] = {}
        for eid, dmg, q in self.hits(m, p, facing, blockers):
            total[eid] = total.get(eid, 0.0) + self.gain(eid, dmg, q)
        if not total:
            return 0.0, None
        eid = max(total, key=total.get)
        # Остальные цели — запас на случай, если лучшая уйдёт.
        return total[eid] + 0.5 * (sum(total.values()) - total[eid]), eid


def _group_damage(group, facing: str) -> int:
    """Все атакующие видят один и тот же поворот цели. Для брони берём худший случай — потерю сильнейшего удара."""
    hits = [_hit_damage(o["m"].facing, facing) for o in group]
    return sum(hits) - (max(hits) if group[0]["e"].equipment.get("armor") else 0)


def _attack_value(plan: _Plan, group, hp: int) -> tuple[float, bool, float]:
    """Польза, возможность добивания, вероятность полного урона или надёжного добивания."""
    e = group[0]["e"]
    damage = _group_damage(group, e.facing)
    lethal = hp > 0 and damage >= hp
    contact = 1.0 if e.dash_cooldown else 0.86
    if not damage:
        return 0.0, False, 0.0
    if lethal:
        # В test-46/47/50 поворот с выживанием на месте виден в 48/163 уязвимых
        # добиваний по цели на перезарядке и 20/180 по готовой цели.
        low = min(_group_damage(group, f) for f in FACING)
        risk = (0.29 if e.dash_cooldown else 0.11) if low < hp else 0.0
        full = contact - risk
        value = plan.gain(e.id, damage, full) + plan.gain(e.id, low, risk)
        return value + 0.2 * full, True, full
    # Для обычного размена сохраняем прежние веса.
    hits = sorted(o["dmg"] for o in group)
    if e.equipment.get("armor"):
        hits.pop()
    full = contact if hits[-1] == 20 else 0.8
    low = sum(hits[:-1]) + 20
    return plan.gain(e.id, damage, full) + plan.gain(e.id, low, contact - full), False, full


def _choose_attacks(plan: _Plan, options: list[dict], idle: dict[str, float], in_spawn: set) -> list[dict]:
    """Жадно берём набор ударов с наибольшей прибавкой к лучшей альтернативе его мышей."""
    by_enemy: dict[str, list[dict]] = {}
    for o in options:
        m, e = o["m"], o["e"]
        if e.id not in plan.hp:
            continue
        stay = 0.0 if o["steps"] else plan.loss_now(m, m.facing)  # рывок уводит из-под удара
        # Цель на перезарядке не уйдёт рывком и от следующих ударов: у сильных команд 61%
        # убийств по таким целям, у нас было 34%.
        o["cost"] = (DASH_COST + (0.05 if o["boost"] else 0) + stay + idle[m.id]
                     - (0.04 if e.dash_cooldown else 0)
                     + 0.7 * plan.loss_next(m, o["end"], m.facing))
        # Несмертельный удар под иммунитетом: мышь станет уязвимой раньше срока.
        o["early"] = (0.7 * plan.loss_next(m, o["end"], m.facing, exposed=True) + EARLY_COST * (m.immunity - 1)
                      if m.immunity > 2 else 0.0)
        o["lethal"] = False
        by_enemy.setdefault(e.id, []).append(o)
    chosen: list[dict] = []
    used: set = set()
    ends: set = set()
    while True:
        best = None
        for opts in by_enemy.values():
            opts = [o for o in opts if o["m"].id not in used and o["end"] not in ends]
            for k in range(1, min(4, len(opts)) + 1):
                for group in combinations(opts, k):
                    if len({o["end"] for o in group}) < k:
                        continue
                    e = group[0]["e"]
                    hp = min((h for h in plan.hp[e.id] if h > 0), default=0)
                    value, lethal, full = _attack_value(plan, group, hp)
                    if not lethal and any(o["m"].id in in_spawn or o["boost"] for o in group):
                        continue
                    score = value - sum(o["cost"] + (0 if lethal else o["early"]) for o in group)
                    if score > 0 and (best is None or score > best[0]):
                        best = (score, group, lethal, full)
        if best is None:
            return chosen
        _, group, lethal, full = best
        e = group[0]["e"]
        plan.hit(e.id, _group_damage(group, e.facing), full)
        for o in group:
            o["lethal"] = lethal
            chosen.append(o)
            used.add(o["m"].id)
            ends.add(o["end"])
        if lethal:
            del by_enemy[e.id]


def _reach_map(free: set, start: Cell, limit: int, avoid: set) -> dict[Cell, int]:
    d = {start: 0}
    q = [start]
    for p in q:
        k = d[p] + 1
        if k > limit:
            break
        x, y = p
        for n in ((x, y - 1), (x, y + 1), (x - 1, y), (x + 1, y)):
            if n not in d and n in free and n not in avoid:
                d[n] = k
                q.append(n)
    return d


class _Pull:
    """Притяжение к врагам: раненый зовёт с 45 шагов, здоровый с 30."""

    def __init__(self, arena: Arena, world: World, plan: _Plan, avoid: set):
        self.maps = []
        for e in arena.enemies:
            if e.equipment.get("armor", 0) or e.immunity > 4:
                continue
            hp = e.hp
            if e.id in plan.hp and plan.hp[e.id].get(0, 0.0) > 0.5:
                continue
            wounded = hp <= 50
            limit, weight = (45, 0.3) if wounded else (30, 0.12)
            self.maps.append((_reach_map(world.free, e.pos, limit, avoid - {e.pos}), limit, weight))

    def at(self, p: Cell) -> float:
        return max((weight * (1 - d[p] / limit) for d, limit, weight in self.maps if p in d), default=0.0)


def _balance(m: Mouse, arena: Arena) -> int:
    """Врагов минус своих (с самой мышью) в радиусе GROUP."""
    return (sum(_man(e.pos, m.pos) <= GROUP for e in arena.enemies)
            - sum(_man(o.pos, m.pos) <= GROUP for o in arena.mice))


def _rally(m: Mouse, mice: list[Mouse]) -> Cell | None:
    """Центральная мышь самой большой группы, если сама m не в ней."""
    if len(mice) < 2:
        return None

    def group(o):
        return [q for q in mice if _man(q.pos, o.pos) <= GROUP]

    best = max(mice, key=lambda o: (len(group(o)), -sum(_man(q.pos, o.pos) for q in group(o)), o.id))
    return None if best is m else best.pos


def _choose_move(plan: _Plan, pull: _Pull | None, m: Mouse, stop: set, blockers: set, lanes: set,
                 home: Cell | None = None, outnumbered: bool = False):
    """Лучшее конечное состояние: (польза, клетка, направление, действие, цель, подготовка)."""
    readiness = {0: 1.0, 1: 1.0, 2: 0.2, 3: 0.1}.get(m.dash_cooldown, 0.05)
    cooling = m.dash_cooldown > 1
    ready_enemies = [e for e in plan.enemies if not e.dash_cooldown]
    home_map = plan.field.walk(home) if home and pull else {}
    moving_now = plan.loss_now(m, m.facing)
    options = [(m.pos, f, "turn" if f != m.facing else "wait", m.hp, plan.loss_now(m, f)) for f in FACING]
    if m.hp <= 50 and m.cheese > 0:
        hp = min(100, m.hp + 50)
        options.append((m.pos, m.facing, "heal", hp, plan.loss_now(m, m.facing, hp)))
    options += [(c, f, "move", m.hp, moving_now) for c, f in _end_states(plan.field, m, stop)]
    best = None
    for i, (c, f, action, hp, loss) in enumerate(options):
        if i % 8 == 0 and plan.limit and time.monotonic() >= plan.limit:
            # Не сравниваем варианты одной мыши с прогнозом и без него.
            # Пересчитываем только её, сохраняя уже выбранные удары и линии обзора.
            plan.limit = 0.0
            plan.futures.clear()
            plan._risk.clear()
            plan._hits.clear()
            return _choose_move(plan, pull, m, stop, blockers, lanes, home, outnumbered)
        ready, target = plan.prepare(m, c, f, blockers) if m.immunity <= 8 else (0.0, None)
        value = ready * readiness - loss - plan.loss_next(m, c, f, hp)
        if pull and (plan.trade or not outnumbered and not cooling):
            value += pull.at(c)
        if c in home_map:
            value -= (0.012 if outnumbered else 0.004) * max(0, home_map[c] - 3)
        if cooling and pull and not plan.trade:
            gap = min((_man(e.pos, c) for e in plan.enemies), default=KEEP_AWAY)
            value -= 0.03 * max(0, KEEP_AWAY - gap)
            if ready_enemies:
                e = min(ready_enemies, key=lambda e: _man(e.pos, c))
                v = FACING[f]
                ahead = (e.pos[0] - c[0]) * v[0] + (e.pos[1] - c[1]) * v[1]
                value += 0.02 if ahead > 0 else -0.02 if ahead < 0 else 0.0
        if c in lanes:
            value -= 0.3
        if action == "wait":
            value += 0.001
        for cells, weight in plan.lines:
            if c in cells:
                value -= weight
        if best is None or value > best[0]:
            best = (value, c, f, action, target, ready * readiness)
    return best


def _squad_patrol(cmds: list, mice: list[Mouse], arena: Arena, world: World, fighters: list[Mouse],
                  avoid: set, stop: set, ends: set) -> None:
    """Мыши без врагов поблизости идут вместе: к бою своих, по следу врагов, иначе вдоль кольца."""
    if not mice:
        return
    leader = min(mice, key=lambda m: (sum(_man(m.pos, o.pos) for o in mice), m.id))
    center, radius, turn = world.center(), world.radius(), arena.turn
    parent, cost = world.dijkstra(leader.pos, avoid=avoid - {leader.pos}, new_cost=NEW_COST,
                                  max_cost=SEARCH_COST)
    goal = None
    trail = [(c, t) for c, t in world.enemy_trail.items()
             if turn - t <= TRAIL_TURNS and world.trail_checked.get(c, -1) < t + STALE_AFTER]
    if fighters:
        near = [m.pos for m in fighters if m.pos in cost]
        if near:
            goal = min(near, key=lambda c: cost[c])
    elif world.patrol:
        # Держим цель, пока не дошли и нет нового следа: в test-46 отряд по 27 ходов ходил
        # между двумя старыми следами.
        old, since, by_trail = world.patrol
        if (old in cost and _man(old, leader.pos) > 2 and turn - since <= PATROL_TURNS
                and all(t <= since for _, t in trail)
                and (not by_trail or any(c == old for c, _ in trail))):
            goal = old
    joined = goal is not None and bool(fighters)
    by_trail = world.patrol[2] if goal is not None and world.patrol else False
    if goal is None:
        near = [(c, t) for c, t in trail if cost.get(c, 0) > 3 and c not in stop]
        if near:
            goal = min(near, key=lambda ct: cost[ct[0]] + 3 * (turn - ct[1]))[0]
            by_trail = True
    if goal is None:
        ring = [c for c in world.frontier() if c in cost and c not in stop and c != leader.pos
                and (center is None or radius is None or
                     ((c[0] - center[0]) ** 2 + (c[1] - center[1]) ** 2) ** 0.5 >= radius - RING_BAND)]
        ring = [c for c in ring if cost[c] > 5] or ring  # соседние клетки отряд осмотрит по пути
        if ring:
            # Недавно осмотренные места дороже: иначе отряд ходит между двумя тупиками.
            past = [c for c, t in world.patrol_past if turn - t <= PATROL_MEMORY]
            goal = min(ring, key=lambda c: cost[c] + 2 * world.visits.get(c, 0)
                       + 25 * sum(_man(c, o) <= 8 for o in past))
    if goal is None:
        far = [c for c in cost if c not in stop and cost[c] >= 5]
        if far:
            goal = min(far, key=lambda c: world.visits.get(c, 0) * 5 + cost[c])
    if joined or goal is None:
        world.patrol = None
    elif world.patrol is None or world.patrol[0] != goal:
        world.patrol = (goal, turn, by_trail)
        world.patrol_past = world.patrol_past[-9:] + [(goal, turn)]
    late = any(COHESION < _man(m.pos, leader.pos) <= 40 for m in mice)
    for m in sorted(mice, key=lambda m: (m is not leader, _man(m.pos, leader.pos), m.id)):
        steps = m.speed
        if m is leader:
            path = path_to(parent, goal) if goal else []
            if late:
                steps = min(steps, 3)  # отставшие догоняют
        else:
            own, _ = world.dijkstra(m.pos, avoid=avoid - {m.pos}, new_cost=NEW_COST, max_cost=SEARCH_COST)
            apart = _man(m.pos, leader.pos) > COHESION and leader.pos in own
            path = path_to(own, leader.pos if apart or goal is None else goal)
        if not _walk(cmds, m, path[:steps], stop, ends):
            ends.add(m.pos)


def _unstick(cmds: list, arena: Arena, world: World, lanes: set, occupied: set, ends: set) -> None:
    """Мышь, которая без врагов рядом стоит несколько ходов, идёт через известные ловушки и
    неизвестные клетки. Пустой запрос run.py не отправляет, поэтому хотя бы одна команда есть всегда."""
    for m in arena.mice:
        pos, since = world.stand.get(m.id, (None, 0))
        if pos != m.pos or arena.turn < since:
            world.stand[m.id] = (m.pos, arena.turn)
            continue
        if (arena.turn - since < STUCK_TURNS
                or any(_man(e.pos, m.pos) <= NEAR for e in arena.enemies)):
            continue
        cells = [n for dx, dy in FACING.values() if (n := (m.pos[0] + dx, m.pos[1] + dy)) not in world.walls]
        cells.sort(key=lambda n: (n in lanes, world.visits.get(n, 0)))
        center = world.center()
        for path in ([_open_path(world, m.pos, center, lanes)] if center else []) + [[n] for n in cells]:
            own = [c for c in cmds if c["id"] != m.id]
            if _walk(own, m, path[:m.speed], occupied - {m.pos}, ends):
                cmds[:] = own
                break
    if not cmds and arena.mice:
        cmds.append(mouse_cmd(arena.mice[0].id, facing=arena.mice[0].facing))


def _walk(cmds: list, m: Mouse, path: list, stop: set, ends: set) -> bool:
    while path and (path[-1] in stop or path[-1] in ends):
        path = path[:-1]
    if not path:
        return False
    ends.add(path[-1])
    cmds.append(mouse_cmd(m.id, path=path))
    return True


def _act(arena: Arena, world: World, deadline: float, attack: bool = True,
         trade: bool = False) -> tuple[list[dict], float, list[dict]]:
    """Команды хода, польза лучшего добивания следующим ходом и назначенные рывки."""
    # Поздний снимок: сокращаем только прогноз, оставляем время на сам ход и отправку.
    budget = min(CALC_LIMIT, max(0.0, arena.next_turn_in - SEND_RESERVE))
    limit = min(deadline - 0.1, time.monotonic() + budget)
    lanes = _ball_lanes(arena, world)
    in_spawn = {m.id for m in arena.mice if world.in_spawn(m.id)}
    ours = [m for m in arena.mice if m.id not in in_spawn]
    field = _Field(world, arena, lanes)
    plan = _Plan(arena, world, field, arena.mice, limit, trade)
    avoid = world.hazards | world.spawn | world.own_spawn | lanes
    occupied = {e.pos for e in arena.enemies} | {m.pos for m in arena.mice}

    options = []
    if attack:
        for m in arena.mice:
            blocked = world.hazards | world.spawn
            if m.id not in in_spawn:
                blocked = blocked | world.own_spawn
            options += _dash_options(m, arena, world, occupied, lanes, blocked)
    striking = {o["m"].id for o in options}
    idle = {}
    for m in arena.mice:
        if m.id not in striking:
            continue
        if m.id in in_spawn:
            idle[m.id] = 0.0
            continue
        mates = field.enemy_cells
        wait = _choose_move(plan, None, m, occupied - {m.pos}, mates, lanes)
        idle[m.id] = wait[0] - (1 - IDLE_SHARE) * wait[5]
    attacks = _choose_attacks(plan, options, idle, in_spawn)
    cmds = [mouse_cmd(o["m"].id, path=o["path"], target=o["e"].id, boost=o["boost"]) for o in attacks]
    done = {o["m"].id for o in attacks}
    ends = {o["end"] for o in attacks}
    plan._risk.clear()

    for m in arena.mice:
        if m.id in done or m.id not in in_spawn:
            continue
        center = world.center()
        path = _open_path(world, m.pos, center, world.hazards | lanes | world.spawn) if center else []
        if not _walk(cmds, m, path[:m.speed], occupied - {m.pos}, ends):
            ends.add(m.pos)
        done.add(m.id)

    pull = _Pull(arena, world, plan, avoid)
    rest = [m for m in ours if m.id not in done]
    fighting, joining, homes = [], [], {}
    for m in rest:
        gap = min((_man(e.pos, m.pos) for e in arena.enemies), default=99)
        homes[m.id] = _rally(m, ours)
        together = sum(_man(o.pos, m.pos) <= GROUP for o in ours) == len(ours)
        if gap > CONTACT and not together and homes[m.id] and not (trade and pull.at(m.pos) > 0):
            joining.append(m)
        elif gap <= NEAR or pull.at(m.pos) > 0:
            fighting.append(m)
    kill_next = 0.0
    # Сначала готовые: мыши на перезарядке потом не встают на линию их обзора.
    for m in sorted(fighting, key=lambda m: (m.dash_cooldown > 1, m.dash_cooldown, m.hp, m.id)):
        stop = (occupied - {m.pos}) | ends
        value = _choose_move(plan, pull, m, stop, field.enemy_cells | ends, lanes, homes[m.id],
                             not trade and _balance(m, arena) >= 2)
        _, c, f, action, target, ready = value
        if action == "move":
            cmds.append(mouse_cmd(m.id, path=_path(field, m, c, f)))
        elif action == "turn":
            cmds.append(mouse_cmd(m.id, facing=f))
        elif action == "heal":
            cmds.append(mouse_cmd(m.id, heal=1))
        ends.add(c)
        if target and m.dash_cooldown <= 1:
            e = next(e for e in plan.enemies if e.id == target)
            plan.lines.append((_segment(c, e.pos), 0.5 * ready))
            for eid, dmg, q in plan.hits(m, c, f, field.enemy_cells | (ends - {c})):
                if eid == target:
                    if dmg >= e.hp:
                        kill_next += plan.gain(eid, dmg, q)
                    plan.hit(eid, dmg, q)
    for m in joining:
        parent, _ = world.dijkstra(m.pos, avoid=avoid - {m.pos}, new_cost=NEW_COST, max_cost=SEARCH_COST)
        if homes[m.id] in parent and _walk(cmds, m, path_to(parent, homes[m.id])[:m.speed],
                                           occupied - {m.pos}, ends):
            done.add(m.id)
    patrol = [m for m in rest if m not in fighting and m.id not in done]
    fighters = [m for m in fighting if any(_man(e.pos, m.pos) <= NEAR for e in plan.enemies)]
    _squad_patrol(cmds, patrol, arena, world, fighters, avoid, occupied, ends)
    _unstick(cmds, arena, world, lanes, occupied, ends)
    return cmds, kill_next, attacks


def _penalty(score: int, lost: int) -> int:
    return math.ceil(max(0, score) * 0.005 * lost)


def _track(arena: Arena, world: World) -> None:
    """Счёт сервер не присылает: считаем свои завершённые добивания минус штрафы за отряды.
    По test-46 так выходит 130 убийств против 129 в таблице."""
    turn, strikes = world.strikes
    if arena.turn == turn + 1:
        landed = {mv.get("mouseId") for mv in arena.moves if mv.get("completed")}
        visible = {e.id for e in arena.enemies}
        for eid, hp, armor, hits in strikes:
            damages = sorted(dmg for mid, dmg in hits if mid in landed)
            world.score += sum(damages[:-1] if armor else damages) >= hp and eid not in visible
    world.strikes = (-1, [])
    if len(arena.mice) > world.squad_now:
        if world.squad_size:
            world.score = max(0, world.score - _penalty(world.score, world.squad_size))
        world.squad_size = len(arena.mice)
    world.squad_now = len(arena.mice)
    enemies = {e.pos for e in arena.enemies}
    for c in world.enemy_trail.keys() & set(arena.cells):
        if c not in enemies:
            world.trail_checked[c] = arena.turn


def _restart_pays(world: World, turn: int, mice: int) -> bool:
    """Новый отряд за оставшиеся ходы против остатка. Если раунд кончится раньше, чем остаток
    погибнет, штраф берут только за уже погибших; отзыв оплачивает весь отряд сразу."""
    left = LAST_TURN - turn
    span = min(left, LIFE)
    size = max(world.squad_size, mice)
    active = max(0, span - RECALL_IDLE)
    fresh = (FRESH_RATE * active - _penalty(world.score, size)
             - _penalty(world.score, min(size, round(DEATH_RATE * active))))
    rest = REST_RATE.get(mice, FRESH_RATE) * span - _penalty(world.score, size if left > LIFE else size - mice)
    return fresh > rest


def _check_recall(arena: Arena, world: World) -> None:
    """Разбираем, чем кончился прошлый запрос отзыва, если мыши остались на карте."""
    if world.recall_asked is None or arena.turn <= world.recall_asked[0]:
        return
    turn, asked = world.recall_asked
    world.recall_asked = None
    # Новый отряд появляется не раньше чем через 5 ходов, значит, раньше это те же мыши.
    if not ({m.id for m in arena.mice} & asked and arena.turn - turn <= 5):
        world.recall_failures = 0
        return
    if world.recall_reply and world.recall_reply[0] == turn:
        _, status, errors = world.recall_reply
        if any("is for turn" in str(e) for e in errors or []) or (status != 200 and not errors):
            return  # опоздали или нет связи: это не запрет, просим снова
    if len(asked) > 2:
        world.recall_limit = 2  # тройку не отзывает, для 1–2 мышей ничего не меняем
    else:
        world.recall_until = arena.turn + RECALL_PAUSE * 2 ** min(world.recall_failures, 5)
        world.recall_failures += 1


def slayer(arena: Arena, world: World, deadline: float) -> tuple[list[dict], bool]:
    _track(arena, world)
    _check_recall(arena, world)
    n = len(arena.mice)
    recall = (0 < n <= world.recall_limit and arena.turn >= world.recall_until
              and all(m.immunity <= 1 and not world.in_spawn(m.id) for m in arena.mice)
              and _restart_pays(world, arena.turn, n))
    # Потеря одной мыши из тройки открывает отзыв, поэтому осторожность тут только мешает.
    trade = n == 3 and world.recall_limit < 3 and _restart_pays(world, arena.turn, 2)
    cmds, kill_next, attacks = _act(arena, world, deadline, trade=trade)
    if recall and not any(o["lethal"] for o in attacks):
        if kill_next < KILL_WAIT or world.recall_wait >= KILL_WAIT_TURNS:
            world.recall_wait = 0
            world.recall_asked = (arena.turn, frozenset(m.id for m in arena.mice))
            # Движения отправляем вместе с отзывом: по схеме API сервер их пропустит, а если отзыв
            # не действует, ход не пропадёт. Рывков тут нет: отказ с рывком выключил бы повороты
            # в run.py.
            if not attacks:
                return cmds, True
            return _act(arena, world, min(deadline, time.monotonic()), attack=False)[0], True
        world.recall_wait += 1
    else:
        world.recall_wait = 0
    strikes: dict[str, tuple] = {}
    for o in attacks:
        e = o["e"]
        strikes.setdefault(e.id, (e.id, e.hp, bool(e.equipment.get("armor", 0)), []))[3].append(
            (o["m"].id, o["dmg"]))
    world.strikes = (arena.turn, list(strikes.values()))
    return cmds, False
