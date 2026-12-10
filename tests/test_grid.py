import time

import numpy as np

from bot.games.snake3d.api import parse_state
from bot.games.snake3d.strategies import STRATEGIES
from bot.strategies.grid import bfs, path_first_step, reachable_area


def test_bfs_3d_distance_and_walls():
    blocked = np.zeros((5, 5, 3), dtype=bool)
    blocked[2, :, :] = True
    blocked[2, 4, 2] = False  # единственный проход
    dist, _ = bfs(blocked, [(0, 0, 0)])
    assert dist[0, 0, 0] == 0
    assert dist[4, 0, 0] == 4 + 4 + 2 + 4 + 2  # обход через проход (2,4,2)
    step, goal, d = path_first_step(blocked, (0, 0, 0), [(4, 0, 0)])
    assert goal == (4, 0, 0) and d == dist[4, 0, 0] and step in {(1, 0, 0), (0, 1, 0), (0, 0, 1)}


def test_reachable_area_detects_dead_end():
    blocked = np.ones((4, 4), dtype=bool)
    blocked[0, 0] = blocked[0, 1] = False
    assert reachable_area(blocked, (0, 0)) == 2


def test_greedy_moves_toward_food_and_fits_budget():
    raw = {
        "mapSize": [30, 30, 10], "turn": 1, "points": 0, "tickRemainMs": 900,
        "snakes": [{"id": "a", "geometry": [[5, 5, 5], [4, 5, 5]], "direction": [1, 0, 0], "status": "alive"}],
        "enemies": [], "fences": [[7, 5, 5]],
        "food": [{"c": [5, 9, 5], "points": 3}],
    }
    st = parse_state(raw)
    t0 = time.monotonic()
    cmds = STRATEGIES["greedy"](st, t0 + 0.5)
    assert cmds["a"] == (0, 1, 0)
    assert time.monotonic() - t0 < 0.5
