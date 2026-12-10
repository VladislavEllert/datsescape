"""Поиск на сетке произвольной размерности (2D/3D). Базовые кирпичи для большинства игр DatsTeam."""
from __future__ import annotations

from collections import deque
from typing import Iterable, Sequence

import numpy as np

Point = tuple[int, ...]


def unit_dirs(ndim: int) -> list[Point]:
    """Шаги на ±1 по каждой оси (4 соседа в 2D, 6 в 3D)."""
    dirs = []
    for axis in range(ndim):
        for s in (1, -1):
            d = [0] * ndim
            d[axis] = s
            dirs.append(tuple(d))
    return dirs


def bfs(blocked: np.ndarray, starts: Iterable[Point], max_dist: int | None = None):
    """Multi-source BFS. Возвращает (dist, first_step): расстояние до каждой клетки
    и индекс старта, из которого она достигнута. Непройденные клетки: dist = -1."""
    shape = blocked.shape
    dist = np.full(shape, -1, dtype=np.int32)
    origin = np.full(shape, -1, dtype=np.int32)
    dirs = unit_dirs(len(shape))
    q: deque[Point] = deque()
    for i, s in enumerate(starts):
        if all(0 <= c < n for c, n in zip(s, shape)) and dist[s] == -1:
            dist[s] = 0
            origin[s] = i
            q.append(s)
    while q:
        p = q.popleft()
        d = dist[p]
        if max_dist is not None and d >= max_dist:
            continue
        for dv in dirs:
            n = tuple(a + b for a, b in zip(p, dv))
            if all(0 <= c < m for c, m in zip(n, shape)) and dist[n] == -1 and not blocked[n]:
                dist[n] = d + 1
                origin[n] = origin[p]
                q.append(n)
    return dist, origin


def path_first_step(blocked: np.ndarray, start: Point, goals: Sequence[Point],
                    max_dist: int | None = None) -> tuple[Point | None, Point | None, int]:
    """BFS от старта до ближайшей цели. Возвращает (направление первого шага, цель, длина)."""
    shape = blocked.shape
    goal_set = {tuple(g) for g in goals}
    dirs = unit_dirs(len(shape))
    parent: dict[Point, Point | None] = {start: None}
    q: deque[tuple[Point, int]] = deque([(start, 0)])
    while q:
        p, d = q.popleft()
        if p in goal_set and p != start:
            node = p
            while parent[node] != start:
                node = parent[node]  # type: ignore[assignment]
            step = tuple(a - b for a, b in zip(node, start))
            return step, p, d
        if max_dist is not None and d >= max_dist:
            continue
        for dv in dirs:
            n = tuple(a + b for a, b in zip(p, dv))
            if n not in parent and all(0 <= c < m for c, m in zip(n, shape)) and not blocked[n]:
                parent[n] = p
                q.append((n, d + 1))
    return None, None, -1


def reachable_area(blocked: np.ndarray, start: Point, limit: int = 500) -> int:
    """Сколько клеток достижимо из start (до limit) — эвристика «не заехать в тупик»."""
    shape = blocked.shape
    dirs = unit_dirs(len(shape))
    seen = {start}
    q = deque([start])
    while q and len(seen) < limit:
        p = q.popleft()
        for dv in dirs:
            n = tuple(a + b for a, b in zip(p, dv))
            if n not in seen and all(0 <= c < m for c, m in zip(n, shape)) and not blocked[n]:
                seen.add(n)
                q.append(n)
    return len(seen)
