import time

from bot.core.client import RateLimiter
from bot.games.datsescape.api import mouse_cmd, parse_arena
from bot.games.datsescape.strategies import explore
from bot.games.datsescape.world import World

RAW = {
    "roundId": "7-3f9a1c", "turnNo": 125, "nextTurnIn": 0.6,
    "mice": [{"id": "m1", "position": [1, 1], "facing": "right", "speed": 5, "hp": 100,
              "pocket": {"coins": 0, "cheese": 0}, "equipment": {}}],
    "cells": [[x, 1] for x in range(1, 8)] + [[1, 2]],
    "walls": [[0, 1], [8, 1]],
    "coins": [[4, 1, 2]],
    "traps": [{"type": "ball", "position": [5, 5], "facing": "left", "active": True}],
}


def test_parse_arena_defaults_and_fields():
    a = parse_arena(RAW)
    assert a.turn == 125 and a.round_id == "7-3f9a1c"
    assert a.mice[0].pos == (1, 1) and a.mice[0].speed == 5
    assert a.coins == {(4, 1): 2} and a.enemies == [] and a.moves == []
    assert a.balls[0].facing == "left"


def test_explore_goes_for_coin_with_legal_path():
    a = parse_arena(RAW)
    w = World()
    w.update(a)
    cmds, recall = explore(a, w, time.monotonic() + 0.5)
    assert not recall
    assert cmds == [mouse_cmd("m1", path=[(2, 1), (3, 1), (4, 1)])]
    # каждый шаг — соседняя по стороне клетка
    prev = (1, 1)
    for x, y in cmds[0]["path"]:
        assert abs(x - prev[0]) + abs(y - prev[1]) == 1
        prev = (x, y)


def test_world_forgets_picked_coin_and_resets_on_new_round():
    w = World()
    w.update(parse_arena(RAW))
    w.update(parse_arena({**RAW, "turnNo": 126, "coins": []}))
    assert (4, 1) not in w.coins
    w.update(parse_arena({**RAW, "roundId": "new"}))
    assert w.round_id == "new" and (8, 1) in w.walls and len(w.free) == 8


def test_rate_limiter_keeps_three_per_second():
    lim = RateLimiter(3, per=0.3)
    t0 = time.monotonic()
    for _ in range(4):
        lim.wait()
    assert time.monotonic() - t0 >= 0.29


def test_truncated_move_marks_spawn_cell_blocked():
    w = World()
    w.update(parse_arena(RAW))
    cmds = [mouse_cmd("m1", path=[(2, 1), (3, 1), (4, 1)])]
    w.note_moves([{"mouseId": "m1", "reason": "spawn", "steps": 1}], cmds)
    assert (3, 1) in w.spawn and (3, 1) not in w.free
