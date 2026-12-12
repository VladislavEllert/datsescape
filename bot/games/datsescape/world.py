"""Память карты между ходами: сервер присылает только текущий обзор, карту копим сами.

Сбрасывается при смене roundId (новая карта).
"""
from __future__ import annotations

import heapq
from collections import deque

import numpy as np

from bot.games.datsescape.api import STEPS, Arena, Cell


MIN_MAP_SIZE = 880
BALL_MEMORY = 3


class World:
    def __init__(self) -> None:
        self.round_id: str | None = None
        self.reset()

    def reset(self) -> None:
        self.free: set[Cell] = set()
        self.walls: set[Cell] = set()
        self.coins: dict[Cell, int] = {}
        self.cheese: dict[Cell, int] = {}
        self.hidden_bags: dict[Cell, int] = {}
        self.bag_visitors: dict[Cell, set[str]] = {}
        self.hazards: set[Cell] = set()  # клетки сработавших люков/телепортов
        self.hazard_turn: dict[Cell, int] = {}  # ловушка -> ход арены, в котором узнали о срабатывании
        self.spawn: set[Cell] = set()    # где появлялся отряд: туда снаружи не войти
        self.visits: dict[Cell, int] = {}
        self.edge_pts: set[Cell] = set()  # точки у внешнего края: свежие спавны (наши и чужие)
        self.exit: Cell | None = None     # клетка, где наша мышь исчезла живой (эвакуация)
        self.blocked_goal: dict[Cell, int] = {}  # цель -> ход, до которого её не выбираем
        self.last_pos: dict[str, Cell] = {}
        self.turn = 0
        self.isolated_since: int | None = None
        self.isolated_ids: frozenset[str] = frozenset()
        self.isolated_turn = -1
        # slayer: последний запрос отзыва (ход, id мышей), отказы подряд и пауза после отказа
        self.recall_asked: tuple[int, frozenset[str]] | None = None
        self.recall_failures = 0
        self.recall_until = 0
        self.recall_wait = 0
        self.recall_limit = 3  # при скольких мышах просим отзыв; после отказа тройке — 2 до конца раунда
        # ответ сервера на запрос отзыва (ход, статус, ошибки), пишет run.py
        self.recall_reply: tuple[int, int, list | None] | None = None
        self.score = 0         # оценка своих очков: убийства минус штрафы
        self.strikes: tuple[int, list] = (-1, [])  # ход и (id цели, HP, броня, [(id мыши, урон)])
        self.squad_now = 0
        self.squad_size = 0
        self.trail_checked: dict[Cell, int] = {}  # след врага -> когда видели клетку пустой
        self.patrol: tuple[Cell, int, bool] | None = None  # цель патруля, с какого хода, по следу ли
        self.patrol_past: list[tuple[Cell, int]] = []
        self.stand: dict[str, tuple[Cell, int]] = {}  # id мыши -> (клетка, с какого хода стоит)
        self.spawn_immunity = 5  # старые записи до изменения баланса
        self._center: Cell | None = None
        self._radius: float | None = None
        # v4: клетки, по которым уже прошла мышь (наша или чужая) и не попала в люк.
        # Тест 11.12: на них люк 0,1–0,3% на шаг против 1,0–1,2% на новых клетках.
        self.safe: set[Cell] = set()
        self.first_seen: dict[str, tuple[int, Cell]] = {}  # id мыши -> (ход, клетка) появления
        self.mouse_seen: dict[str, tuple[int, Cell]] = {}  # id мыши -> (ход, клетка) последний раз
        self.left_spawn: set[str] = set()   # наши мыши, уже вышедшие из стартовой зоны
        self.own_spawn: set[Cell] = set()   # клетки нашей стартовой зоны (снаружи не войти)
        self.enemy_trail: dict[Cell, int] = {}  # где видели врагов -> последний ход
        self.no_bent_dash = False           # сервер отверг рывок с поворотом: только прямые
        self.balls_seen: list[tuple[int, Cell, str]] = []  # (ход, клетка, направление) шаров
        # v5: клетки выхода, где наши мыши исчезли живыми (зона 5×5, одна клетка её не задаёт)
        self.exit_cells: set[Cell] = set()
        self.roles: dict[tuple[str, int], str] = {}  # (id мыши, ход появления в походе) -> роль
        self.leader: str | None = None      # ведущий колонны ныряльщиков
        # v6: с test-7 сервер шлёт size [w, h]; карта зависит от числа команд (test-7: 823,
        # центр (411, 411), а оценка без size давала (440, 440) — колонна шла мимо выхода)
        self.size: tuple[int, int] | None = None

    def update(self, a: Arena) -> None:
        if a.round_id != self.round_id:
            self.round_id = a.round_id
            self.reset()
        size = a.raw.get("size")
        if isinstance(size, (list, tuple)) and len(size) >= 2 and int(size[0]) > 0 and int(size[1]) > 0:
            self.size = (int(size[0]), int(size[1]))
        visible = set(a.cells)
        self.free |= visible
        self.walls |= set(a.walls)
        self.free -= self.walls
        self.free -= self.spawn
        # Добыча: видимая клетка без монет значит, что монет там больше нет.
        for store, now in ((self.coins, a.coins), (self.cheese, a.cheese)):
            for c in visible:
                store.pop(c, None)
            store.update(now)
        for ev in a.trap_events:
            if ev.get("type") in ("hatch", "teleport") and ev.get("position"):
                p = ev["position"]
                self.hazards.add((int(p[0]), int(p[1])))
        # При телепортации до движения position уже указывает выход.
        # Вход известен только при наличии снимка непосредственно перед ходом.
        if a.turn == self.turn + 1:
            for move in a.moves:
                if move.get("reason") == "teleport" and move.get("steps") == 0:
                    entry = self.last_pos.get(move.get("mouseId"))
                    if entry is not None:
                        self.hazards.add(entry)
                        self.hazard_turn[entry] = a.turn
        self.turn = a.turn
        # шары, ушедшие из обзора, ещё катятся: помним 3 хода (test-2..4: 39 из 68 ударов
        # шаром пришли от шаров, которых в прошлом ходу не было видно)
        self.balls_seen = [b for b in self.balls_seen if a.turn - b[0] <= BALL_MEMORY]
        self.balls_seen += [(a.turn, b.pos, b.facing) for b in a.balls]
        alive_ids = {m.id for m in a.mice}
        moves = {mv.get("mouseId"): mv for mv in a.moves}
        for mid, pos in self.last_pos.items():
            mv = moves.get(mid, {})
            # мышь пропала, а сервер не сообщил о смерти или отзыве — значит, ушла в выход
            if mid not in alive_ids and mv.get("alive", True) and mv.get("reason") not in ("dead", "recalled"):
                p = mv.get("position") or pos
                p = (int(p[0]), int(p[1]))
                c = self.center()
                # смерть тоже может выглядеть как исчезновение: верим только у центра
                # (тесты 11.12: центр по спавнам точен до 1–2 клеток, выход — зона 5×5 в центре)
                if c is None or abs(p[0] - c[0]) + abs(p[1] - c[1]) <= 40:
                    self.exit = p
                    self.exit_cells.add(p)
                    self.free.add(p)
        prev_alive = set(self.last_pos)
        self.last_pos = {m.id: m.pos for m in a.mice}
        # живая мышь стоит на «выходе» в начале хода — значит, это не выход
        for m in a.mice:
            if m.pos in self.exit_cells:
                self.exit_cells.discard(m.pos)
                if self.exit == m.pos:
                    self.exit = next(iter(self.exit_cells), None)
        for m in a.mice:
            self.free.add(m.pos)
            self.visits[m.pos] = self.visits.get(m.pos, 0) + 1
            # id мышей переиспользуются в следующем походе. Новый поход: мыши не было в прошлом
            # обновлении, или (пропустили ходы) она дальше 15 клеток после паузы > 5 ходов —
            # новый отряд появляется не раньше чем через 5 ходов. v5: раньше был только порог
            # скачка: после эвакуации мышь отсутствует сотни ходов и проверка не срабатывала,
            # а телепорт после 4 шагов (до ~24 клеток) ложно считался новым походом
            seen = self.mouse_seen.get(m.id)
            if seen and (m.id not in prev_alive or a.turn - seen[0] > 5 and
                         abs(m.pos[0] - seen[1][0]) + abs(m.pos[1] - seen[1][1]) > 15):
                self.first_seen.pop(m.id, None)
                self.left_spawn.discard(m.id)
            self.mouse_seen[m.id] = (a.turn, m.pos)
            first = self.first_seen.setdefault(m.id, (a.turn, m.pos))
            if m.immunity > 0 or abs(m.pos[0] - first[1][0]) + abs(m.pos[1] - first[1][1]) > 10:
                self.left_spawn.add(m.id)
            if m.id not in self.left_spawn:
                self.own_spawn.add(m.pos)
            else:
                self.safe.add(m.pos)
        walked = {str(d.get("id")): d.get("walked") or [] for d in a.raw.get("enemy") or []}
        if len(a.mice) > 5 or any(m.immunity > 5 for m in a.mice + a.enemies):
            self.spawn_immunity = 8
        for e in a.enemies:
            if e.immunity >= self.spawn_immunity - 1:  # первые два хода у края карты
                self.edge_pts.add(e.pos)
            self.enemy_trail[e.pos] = a.turn
            for c in walked.get(e.id, [])[:-1]:  # последняя клетка может быть люком, на котором он встал
                self.safe.add((int(c[0]), int(c[1])))
        self.safe -= self.hazards
        if a.mice and not self.edge_pts:
            self.edge_pts.add(a.mice[0].pos)
        self._center = None

    def note_moves(self, moves: list[dict], last_cmds: list[dict]) -> None:
        """Путь обрезан о стену/спавн: клетка сразу после пройденных шагов непроходима.
        Спавн выглядит как обычная клетка в cells[], узнать его можно только так.

        Люк и телепорт сервер сообщает не в trapEvents (там только шары), а в moves[].reason:
        trap — мышь встала на люк (клетка = position), teleport — клетка входа = path[steps-1].
        Пройденные без происшествий клетки пути записываем в safe."""
        for c in last_cmds:
            if "target" in c and len(c.get("path") or []) > 1:
                p = c["path"]
                bent = len({p[i][0] - p[i - 1][0] for i in range(1, len(p))} |
                           {10 + p[i][1] - p[i - 1][1] for i in range(1, len(p))}) > 2
                mv = next((m for m in moves if m.get("mouseId") == c["id"]), None)
                if bent and mv and mv.get("reason") == "invalid":
                    self.no_bent_dash = True
        all_paths = {c["id"]: [(int(q[0]), int(q[1])) for q in (c.get("path") or [])]
                     for c in last_cmds}
        for mv in moves:
            path = all_paths.get(mv.get("mouseId")) or []
            k = int(mv.get("steps", 0) or 0)
            reason = mv.get("reason")
            hit = None
            if reason == "trap" and mv.get("position"):
                hit = (int(mv["position"][0]), int(mv["position"][1]))
            elif reason == "teleport" and 0 < k <= len(path):
                hit = path[k - 1]
            if hit:
                self.hazards.add(hit)
                self.hazard_turn[hit] = self.turn
                self.safe.discard(hit)
            if reason not in ("invalid", "dead"):
                for c in path[:k]:
                    if c != hit:
                        self.safe.add(c)
        # у рывка последняя клетка — цель, в неё мышь не входит
        paths = {c["id"]: (c.get("path") or [])[:-1] if "target" in c else c.get("path") or []
                 for c in last_cmds}
        for mv in moves:
            reason, path = mv.get("reason"), paths.get(mv.get("mouseId"))
            if reason == "collision" and path:
                # конечную клетку держит чужая мышь: не целимся туда несколько ходов
                self.blocked_goal[(int(path[-1][0]), int(path[-1][1]))] = self.turn + 6
            if reason not in ("wall", "spawn", "border") or not path:
                continue
            k = int(mv.get("steps", 0) or 0)
            if k < len(path):
                c = (int(path[k][0]), int(path[k][1]))
                (self.spawn if reason == "spawn" else self.walls).add(c)
                self.free.discard(c)

    def center(self) -> Cell | None:
        """Центр круглой карты. Если выход уже найден, это он. Иначе окружность по точкам
        у края (свежие спавны), если они разбросаны; иначе центр квадрата, вписанного в
        известные координаты (тест 11.12: карта ~0..1000, центр около (480, 500))."""
        if self.exit:
            return self.exit
        if self._center:
            return self._center
        if self.size:
            self._center = (self.size[0] // 2, self.size[1] // 2)
            self._radius = min(self.size) / 2 - 12  # спавны на r ≈ size/2 − 12 (test-4, test-7)
            return self._center
        pts = self.free | self.walls
        if not pts:
            return None
        c = None
        self._radius = None
        if len(self.edge_pts) >= 3:
            P = np.array(sorted(self.edge_pts), dtype=float)
            if np.ptp(P[:, 0]) + np.ptp(P[:, 1]) > 150:  # дуга достаточно длинная для оценки
                A = np.c_[2 * P, np.ones(len(P))]
                cx, cy, k = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)[0]
                r = float(np.sqrt(max(0.0, k + cx * cx + cy * cy)))
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                span = max(max(xs) - min(xs), max(ys) - min(ys))
                # короткая дуга даёт ложный малый круг (test-3: R=214 при карте R≈438):
                # круг должен вмещать уже известную часть карты
                if 150 < r < 2000 and 2 * r >= 0.8 * span:
                    c = (int(round(cx)), int(round(cy)))
                    self._radius = r
        if c is None:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            # тесты 11.12: карты ~900×900 (R ≈ 420–440), спавн у края; пока видно только
            # окрестность спавна, известные координаты занижают размер карты
            size = max(max(xs), max(ys), MIN_MAP_SIZE) + 1
            c = (size // 2, size // 2)
        self._center = c
        return c

    def radius(self) -> float | None:
        """Радиус карты по окружности спавнов (None, пока точек мало)."""
        self.center()
        return self._radius

    def in_spawn(self, mid: str) -> bool:
        return mid not in self.left_spawn

    def hazard_cost(self, recent: int = 3, cost: int = 40) -> dict[Cell, int]:
        """Цена шага на известную ловушку для dijkstra(penalty=...). После срабатывания ловушка
        выключена до конца хода и ещё 5 ходов: первые `recent` ходов арены проходим её как
        обычную клетку, потом — только если обхода нет (v5: люк в коридоре шириной 1 запирал
        колонну навсегда, когда ловушки просто исключались из графа)."""
        return {c: 1 if self.turn - self.hazard_turn.get(c, -99) <= recent else cost for c in self.hazards}

    def dijkstra(self, start: Cell, avoid: set[Cell] | None = None, new_cost: int = 3,
                 max_cost: int = 120, penalty: dict[Cell, int] | None = None
                 ) -> tuple[dict[Cell, Cell | None], dict[Cell, int]]:
        """Кратчайшие пути по известным клеткам: шаг на safe-клетку стоит 1, на непроверенную
        new_cost (там могут быть скрытые люки), на клетку из penalty — её цена.
        Поиск обрезан по max_cost."""
        avoid = avoid or set()
        penalty = penalty or {}
        parent: dict[Cell, Cell | None] = {start: None}
        cost = {start: 0}
        heap = [(0, start)]
        free, safe = self.free, self.safe
        while heap:
            d, p = heapq.heappop(heap)
            if d > cost[p]:
                continue
            for dx, dy in STEPS:
                n = (p[0] + dx, p[1] + dy)
                if n not in free or n in avoid:
                    continue
                nd = d + (penalty[n] if n in penalty else 1 if n in safe else new_cost)
                if nd > max_cost or nd >= cost.get(n, 1 << 30):
                    continue
                cost[n] = nd
                parent[n] = p
                heapq.heappush(heap, (nd, n))
        return parent, cost

    def frontier(self) -> set[Cell]:
        """Известные проходимые клетки, у которых есть неизвестный сосед."""
        known = self.free | self.walls
        return {c for c in self.free
                if any((c[0] + dx, c[1] + dy) not in known for dx, dy in STEPS)}

    def bfs(self, start: Cell, avoid: set[Cell] | None = None
            ) -> tuple[dict[Cell, Cell | None], dict[Cell, int]]:
        """BFS по известным проходимым клеткам. Возвращает (родители, расстояния)."""
        avoid = avoid or set()
        parent: dict[Cell, Cell | None] = {start: None}
        dist = {start: 0}
        q = deque([start])
        while q:
            p = q.popleft()
            for dx, dy in STEPS:
                n = (p[0] + dx, p[1] + dy)
                if n in parent or n not in self.free or n in avoid:
                    continue
                parent[n] = p
                dist[n] = dist[p] + 1
                q.append(n)
        return parent, dist


def path_to(parent: dict[Cell, Cell | None], goal: Cell) -> list[Cell]:
    """Путь без стартовой клетки, как ждёт POST /api/move."""
    out = []
    c: Cell | None = goal
    while c is not None and parent.get(c) is not None:
        out.append(c)
        c = parent[c]
    return out[::-1]
