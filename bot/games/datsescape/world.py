"""Память карты между ходами: сервер присылает только текущий обзор, карту копим сами.

Сбрасывается при смене roundId (новая карта).
"""
from __future__ import annotations

from collections import deque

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
        for m in a.mice:
            self.free.add(m.pos)
            self.visits[m.pos] = self.visits.get(m.pos, 0) + 1

    def note_moves(self, moves: list[dict], last_cmds: list[dict]) -> None:
        """Путь обрезан о стену/спавн: клетка сразу после пройденных шагов непроходима.
        Спавн выглядит как обычная клетка в cells[], узнать его можно только так."""
        paths = {c["id"]: c.get("path") or [] for c in last_cmds if "target" not in c}
        for mv in moves:
            reason, path = mv.get("reason"), paths.get(mv.get("mouseId"))
            if reason not in ("wall", "spawn", "border") or not path:
                continue
            k = int(mv.get("steps", 0) or 0)
            if k < len(path):
                c = (int(path[k][0]), int(path[k][1]))
                (self.spawn if reason == "spawn" else self.walls).add(c)
                self.free.discard(c)

    def center(self) -> Cell | None:
        """Оценка центра круглой карты по крайним известным клеткам. Пока видна
        только часть карты, оценка смещена к нашему краю."""
        pts = self.free | self.walls
        if not pts:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2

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
