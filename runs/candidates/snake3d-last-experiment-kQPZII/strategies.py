"""Стратегии Snake3D. Каждая — функция (state, deadline) -> {snake_id: direction}.
Новые стратегии регистрируются в STRATEGIES, run.py выбирает по имени."""
from __future__ import annotations

import time
from heapq import heappop, heappush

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


def _distance(a: Point, b: Point) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])


def _food_path(
    blocked: np.ndarray, head: Point, moves: list[Point], goal: Point, deadline: float,
) -> list[Point]:
    """A* с лимитом раскрытий на цель и проверкой общего дедлайна."""
    frontier = []
    distances = {head: 0}
    parents = {}
    for step in moves:
        pos = _add(head, step)
        remaining = _distance(pos, goal)
        heappush(frontier, (1 + remaining, remaining, pos))
        distances[pos] = 1
        parents[pos] = head

    width, height, depth = blocked.shape
    for _ in range(512):
        if not frontier or time.monotonic() >= deadline:
            break
        estimate, remaining, pos = heappop(frontier)
        distance = estimate - remaining
        if distances[pos] != distance:
            continue
        if pos == goal:
            path = []
            while pos != head:
                path.append(pos)
                pos = parents[pos]
            return path[::-1]
        x, y, z = pos
        cost = distance + 1
        for dx, dy, dz in DIRS:
            nxt = nx, ny, nz = x + dx, y + dy, z + dz
            if (0 <= nx < width and 0 <= ny < height and 0 <= nz < depth
                    and not blocked[nxt] and cost < distances.get(nxt, cost + 1)):
                distances[nxt] = cost
                parents[nxt] = pos
                remaining = _distance(nxt, goal)
                heappush(frontier, (cost + remaining, remaining, nxt))
    return []


def candidate(state: State, deadline: float) -> dict[str, Point]:
    """A* с проверкой свободной области и резервированием клеток первого хода."""
    blocked = _blocked(state)
    enemy_heads = [body[0] for body in state.enemies if body]
    food = {
        pos: pts for pos, pts in state.food
        if pts > 0 and all(0 <= c < n for c, n in zip(pos, state.size)) and not blocked[pos]
    }
    out = {}
    next_heads: dict[str, Point] = {}
    for snake in state.snakes:
        if not snake.alive:
            continue
        head = snake.body[0]
        direction = snake.direction
        if len(snake.body) > 1:
            neck = snake.body[1]
            direction = (head[0] - neck[0], head[1] - neck[1], head[2] - neck[2])
        moves = [
            step for step in _safe_moves(head, direction, blocked)
            if _add(head, step) not in next_heads.values()
        ]
        if not moves:
            continue
        out[snake.id] = moves[0]
        next_heads[snake.id] = _add(head, moves[0])
        if time.monotonic() >= deadline:
            continue

        limit = min(60, len(snake.body) + 5)
        areas = {
            step: reachable_area(blocked, _add(head, step), limit)
            for step in moves
        }
        out[snake.id] = max(areas, key=areas.__getitem__)
        next_heads[snake.id] = _add(head, out[snake.id])
        safe_steps = [step for step in moves if areas[step] >= limit]
        if not safe_steps:
            continue

        distance_penalty = 1.5
        targets = sorted(
            ((pts / _distance(head, pos) ** distance_penalty, pos) for pos, pts in food.items()
             if pos != head),
            reverse=True,
        )
        best_food, best_score = None, 0.0
        max_chain_bonus = 0.25
        # Дополнительные цели полезны, когда ближайшие пути перекрыты или спорны.
        for upper_bound, goal in targets[:8]:
            if upper_bound * (1 + max_chain_bonus) <= best_score or time.monotonic() >= deadline:
                break
            path = _food_path(blocked, head, safe_steps, goal, deadline)
            if not path:
                continue
            distance = len(path)
            score = food[goal] / distance ** distance_penalty
            next_distance = min(
                (_distance(goal, pos) for pos in food if pos != goal),
                default=6,
            )
            # Бонус линейно затухает до нуля на расстоянии шести клеток.
            score *= 1 + max_chain_bonus * max(0, 6 - next_distance) / 5
            # Манхэттенское расстояние даёт нижнюю оценку времени соперника.
            nearest_enemy = min((_distance(enemy, goal) for enemy in enemy_heads),
                                default=distance + 1)
            if nearest_enemy <= distance:
                score *= 0.5 * nearest_enemy / distance
            if score > best_score:
                # После съедания цели за головой остаются последние клетки маршрута.
                # Текущее тело оставляем на карте как консервативную оценку.
                trail = path[max(0, distance - len(snake.body) - 1):-1]
                for pos in trail:
                    blocked[pos] = True
                enough_space = reachable_area(blocked, goal, limit) >= limit
                for pos in trail:
                    blocked[pos] = False
                if not enough_space:
                    continue
                best_food, best_score = goal, score
                out[snake.id] = tuple(a - b for a, b in zip(path[0], head))
        if best_food is not None:
            del food[best_food]
            next_heads[snake.id] = _add(head, out[snake.id])
    return out


STRATEGIES = {"survive": survive, "greedy": greedy, "candidate": candidate}
