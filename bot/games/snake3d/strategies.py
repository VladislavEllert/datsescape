"""Стратегии Snake3D. Каждая — функция (state, deadline) -> {snake_id: direction}.
Новые стратегии регистрируются в STRATEGIES, run.py выбирает по имени."""
from __future__ import annotations

import time

import numpy as np

from bot.games.snake3d.api import Point, State
from bot.strategies.grid import bfs, path_first_step, reachable_area, unit_dirs

DIRS: list[Point] = unit_dirs(3)  # type: ignore[assignment]


def _blocked(state: State) -> np.ndarray:
    grid = np.zeros(state.size, dtype=bool)
    def mark(p):
        if all(0 <= c < n for c, n in zip(p, state.size)):
            grid[p] = True
    for p in state.fences:
        mark(p)
    for s in state.snakes:
        for p in s.body[:-1]:  # хвост на следующем тике уйдёт
            mark(p)
    for body in state.enemies:
        for p in body:
            mark(p)
        if body:  # клетки рядом с головой врага — риск лобового столкновения
            for d in DIRS:
                mark(tuple(a + b for a, b in zip(body[0], d)))
    return grid


def _add(p: Point, d: Point) -> Point:
    return tuple(a + b for a, b in zip(p, d))  # type: ignore[return-value]


def _safe_moves(head: Point, direction: Point | None, blocked: np.ndarray) -> list[Point]:
    res = []
    for d in DIRS:
        if direction and tuple(-x for x in direction) == d:
            continue  # разворот в себя
        n = _add(head, d)
        if all(0 <= c < m for c, m in zip(n, blocked.shape)) and not blocked[n]:
            res.append(d)
    return res


def survive(state: State, deadline: float) -> dict[str, Point]:
    """Только выживание: ход в сторону с наибольшей достижимой областью."""
    blocked = _blocked(state)
    out = {}
    for s in state.snakes:
        if not s.alive:
            continue
        moves = _safe_moves(s.body[0], s.direction, blocked)
        if moves:
            out[s.id] = max(moves, key=lambda d: reachable_area(blocked, _add(s.body[0], d), 300))
    return out


def greedy(state: State, deadline: float, radius: int = 40) -> dict[str, Point]:
    """Каждая змея идёт к еде с лучшим отношением очки/расстояние; цели не дублируются.
    Если ход ведёт в тупик (мала достижимая область) — берём ход выживания."""
    blocked = _blocked(state)
    out = survive(state, deadline)  # fallback готов до тяжёлых расчётов
    taken: set[Point] = set()
    for s in state.snakes:
        if not s.alive or time.monotonic() > deadline:
            continue
        head = s.body[0]
        dist, _ = bfs(blocked, [head], max_dist=radius)
        best, best_score = None, 0.0
        for pos, pts in state.food:
            if pos in taken or not all(0 <= c < n for c, n in zip(pos, state.size)):
                continue
            d = dist[pos]
            if d > 0 and pts / (d + 1) > best_score:
                best, best_score = pos, pts / (d + 1)
        if best is None:
            continue
        step, goal, _ = path_first_step(blocked, head, [best], max_dist=radius)
        if step is None or (s.direction and tuple(-x for x in s.direction) == step):
            continue
        if reachable_area(blocked, _add(head, step), 60) >= min(60, len(s.body) + 5):
            out[s.id] = step
            taken.add(best)
    return out


STRATEGIES = {"survive": survive, "greedy": greedy}
