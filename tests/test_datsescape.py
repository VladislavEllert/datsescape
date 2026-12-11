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


def _grid_arena(mice, enemies, w=12, h=6, **kw):
    cells = [[x, y] for x in range(w) for y in range(h)]
    return parse_arena({"roundId": "r", "turnNo": 50, "nextTurnIn": 1.0, "mice": mice,
                        "enemy": enemies, "cells": cells, "walls": [], **kw})


def _mouse(mid, pos, facing, **kw):
    d = {"id": mid, "position": list(pos), "facing": facing, "speed": 5, "hp": 100,
         "pocket": {"coins": 0, "cheese": 0}, "equipment": {}, "dashCooldown": 0,
         "immunityTurns": 0}
    d.update(kw)
    return d


def _left_spawn(w, a):
    w.update(a)
    w.left_spawn |= {m.id for m in a.mice}


def test_hunter_bent_dash_last_step_matches_facing():
    from bot.games.datsescape.hunter import hunter
    a = _grid_arena([_mouse("m1", (1, 1), "right")],
                    [_mouse("e1", (4, 3), "right", hp=50, teamId="t", seenBy=["m1"])])
    w = World()
    _left_spawn(w, a)
    cmds, _ = hunter(a, w, time.monotonic() + 0.5)
    dash = [c for c in cmds if c.get("target") == "e1"]
    assert dash, cmds
    p = [(1, 1)] + [tuple(q) for q in dash[0]["path"]]
    assert p[-1] == (4, 3) and p[-2] == (3, 3)          # удар из клетки слева от цели
    assert all(abs(p[i][0] - p[i + 1][0]) + abs(p[i][1] - p[i + 1][1]) == 1 for i in range(len(p) - 1))


def test_hunter_combines_hits_to_kill_full_hp_target():
    from bot.games.datsescape.hunter import hunter
    a = _grid_arena([_mouse("m1", (1, 2), "right"), _mouse("m2", (6, 0), "down")],
                    [_mouse("e1", (6, 3), "down", teamId="t", seenBy=["m1", "m2"])])
    w = World()
    _left_spawn(w, a)
    cmds, _ = hunter(a, w, time.monotonic() + 0.5)
    # m1 бьёт сбоку (30), m2 сзади (50): 80 < 100, убийства нет — но m2 сзади всё равно бьёт
    assert any(c.get("target") == "e1" and c["id"] == "m2" for c in cmds)
    # спина занята одной клеткой подхода, поэтому 100 HP за ход — это 50 + 30 + 30 тремя мышами
    a2 = _grid_arena([_mouse("m1", (1, 3), "right"), _mouse("m2", (6, 0), "down"),
                      _mouse("m3", (10, 3), "left")],
                     [_mouse("e1", (6, 3), "down", teamId="t", seenBy=["m1", "m2", "m3"])])
    w2 = World()
    _left_spawn(w2, a2)
    cmds2, _ = hunter(a2, w2, time.monotonic() + 0.5)
    assert {c["id"] for c in cmds2 if c.get("target") == "e1"} == {"m1", "m2", "m3"}


def test_traps_from_moves_become_hazards_and_walked_cells_safe():
    w = World()
    a = _grid_arena([_mouse("m1", (1, 1), "right")], [])
    w.update(a)
    cmds = [mouse_cmd("m1", path=[(2, 1), (3, 1), (4, 1)]),
            mouse_cmd("m2", path=[(1, 2), (1, 3)])]
    w.note_moves([{"mouseId": "m1", "reason": "trap", "steps": 2, "position": [3, 1]},
                  {"mouseId": "m2", "reason": "teleport", "steps": 1, "position": [9, 9]}], cmds)
    assert (3, 1) in w.hazards and (1, 2) in w.hazards
    assert (2, 1) in w.safe and (3, 1) not in w.safe


def test_ball_lane_covers_six_cells():
    from bot.games.datsescape.strategies import _ball_lanes
    a = _grid_arena([], [], w=20, h=3, traps=[{"type": "ball", "position": [2, 1], "facing": "right",
                                              "active": True}])
    w = World()
    w.update(a)
    lanes = _ball_lanes(a, w)
    assert all((x, 1) in lanes for x in range(2, 9))


def test_mouse_in_spawn_leaves_instead_of_turning():
    from bot.games.datsescape.hunter import hunter
    a = _grid_arena([_mouse("m1", (1, 1), "up")],
                    [_mouse("e1", (5, 1), "left", teamId="t", seenBy=[])])
    w = World()
    w.update(a)
    cmds, _ = hunter(a, w, time.monotonic() + 0.5)
    assert cmds and "path" in cmds[0] and "target" not in cmds[0]


def test_respawned_mouse_is_back_in_spawn():
    w = World()
    w.update(_grid_arena([_mouse("m1", (1, 1), "up", immunityTurns=4)], []))
    assert not w.in_spawn("m1")
    a = _grid_arena([_mouse("m1", (1, 1), "up")], [])
    a.turn = 60
    a.mice[0].pos = (300, 300)
    w.update(a)
    assert w.in_spawn("m1")
