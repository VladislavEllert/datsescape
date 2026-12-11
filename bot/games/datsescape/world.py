"""Память карты между ходами: сервер присылает только текущий обзор, карту копим сами.

Сбрасывается при смене roundId (новая карта).
"""
from __future__ import annotations

from collections import deque

import numpy as np

from bot.games.datsescape.api import STEPS, Arena, Cell


class World:
    def __init__(self) -> None:
        self.round_id: str | None = None
        self.reset()

    def reset(self) -> None:
        self.free: set[Cell] = set()
        self.walls: set[Cell] = set()
        self.coins: dict[Cell, int] = {}
        self.cheese: dict[Cell, int] = {}
        self.hazards: set[Cell] = set()  # клетки сработавших люков/телепортов
        self.spawn: set[Cell] = set()    # где появлялся отряд: туда снаружи не войти
        self.visits: dict[Cell, int] = {}
        self.edge_pts: set[Cell] = set()  # точки у внешнего края: свежие спавны (наши и чужие)
        self.exit: Cell | None = None     # клетка, где наша мышь исчезла живой (эвакуация)
        self.blocked_goal: dict[Cell, int] = {}  # цель -> ход, до которого её не выбираем
        self.last_pos: dict[str, Cell] = {}
        self.turn = 0
        self._center: Cell | None = None

    def update(self, a: Arena) -> None:
        if a.round_id != self.round_id:
            self.round_id = a.round_id
            self.reset()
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
        self.turn = a.turn
        alive_ids = {m.id for m in a.mice}
        moves = {mv.get("mouseId"): mv for mv in a.moves}
        for mid, pos in self.last_pos.items():
            mv = moves.get(mid, {})
            # мышь пропала, а сервер не сообщил о смерти или отзыве — значит, ушла в выход
            if mid not in alive_ids and mv.get("alive", True) and mv.get("reason") not in ("dead", "recalled"):
                p = mv.get("position") or pos
                p = (int(p[0]), int(p[1]))
                c = self.center()
                # смерть от шара тоже может выглядеть как исчезновение: верим только у центра
                if c is None or abs(p[0] - c[0]) + abs(p[1] - c[1]) < 120:
                    self.exit = p
        self.last_pos = {m.id: m.pos for m in a.mice}
        for m in a.mice:
            self.free.add(m.pos)
            self.visits[m.pos] = self.visits.get(m.pos, 0) + 1
        for e in a.enemies:
            if e.immunity >= 4:  # только что вышел из спавна: точка у края карты
                self.edge_pts.add(e.pos)
        if a.mice and not self.edge_pts:
            self.edge_pts.add(a.mice[0].pos)
        self._center = None

    def note_moves(self, moves: list[dict], last_cmds: list[dict]) -> None:
        """Путь обрезан о стену/спавн: клетка сразу после пройденных шагов непроходима.
        Спавн выглядит как обычная клетка в cells[], узнать его можно только так."""
        paths = {c["id"]: c.get("path") or [] for c in last_cmds if "target" not in c}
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
        pts = self.free | self.walls
        if not pts:
            return None
        c = None
        if len(self.edge_pts) >= 3:
            P = np.array(sorted(self.edge_pts), dtype=float)
            if np.ptp(P[:, 0]) + np.ptp(P[:, 1]) > 150:  # дуга достаточно длинная для оценки
                A = np.c_[2 * P, np.ones(len(P))]
                cx, cy, k = np.linalg.lstsq(A, (P ** 2).sum(1), rcond=None)[0]
                r = float(np.sqrt(max(0.0, k + cx * cx + cy * cy)))
                if 100 < r < 2000:
                    c = (int(round(cx)), int(round(cy)))
        if c is None:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            size = max(max(xs), max(ys)) + 1
            c = (size // 2, size // 2)
        self._center = c
        return c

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
