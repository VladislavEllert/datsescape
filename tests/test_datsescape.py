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


def _at(turn, mice, **kw):
    a = _grid_arena(mice, [], w=12, h=6, **kw)
    a.turn = turn
    return a


def test_mouse_back_after_long_absence_is_new_trip_but_teleport_is_not():
    w = World()
    w.update(_at(50, [_mouse("m1", (1, 1), "up", immunityTurns=4), _mouse("m2", (2, 1), "up")]))
    assert not w.in_spawn("m1")
    # m1 эвакуировалась: 200 ходов её нет, потом появилась в 20 клетках — новый поход
    w.update(_at(51, [_mouse("m2", (2, 1), "up")]))
    w.update(_at(251, [_mouse("m1", (1, 5), "up"), _mouse("m2", (2, 1), "up")]))
    assert w.in_spawn("m1")
    # телепорт после 4 шагов: скачок > 15 клеток за ход, но мышь была в прошлом ходу
    w.left_spawn.add("m2")
    a = _at(252, [_mouse("m1", (1, 5), "up"), _mouse("m2", (2, 1), "up")])
    a.mice[1].pos = (14, 9)
    w.update(a)
    assert not w.in_spawn("m2")


def test_exit_found_by_vanished_mouse_and_dropped_if_mouse_stands_there():
    w = World()
    w.edge_pts |= {(5, 5)}
    w.update(_at(100, [_mouse("m1", (3, 3), "up"), _mouse("m2", (1, 1), "up")]))
    w._center = None
    c = w.center()
    # m1 закончила ход у центра и исчезла живой
    w.update(_at(101, [_mouse("m2", (1, 1), "up")],
                 moves=[{"mouseId": "m1", "action": "move", "position": [c[0], c[1]], "alive": True}]))
    assert w.exit == c and c in w.exit_cells
    a = _at(102, [_mouse("m2", (1, 1), "up")])
    a.mice[0].pos = c
    w.update(a)
    assert w.exit is None and not w.exit_cells


def test_diver_follower_keeps_to_walked_cells_and_leader_explores():
    from bot.games.datsescape.strategies import STRATEGIES
    # две полосы к цели справа: верхняя y=1 пройдена (safe), нижняя y=3 новая
    a = _at(100, [_mouse("m1", (6, 1), "right", immunityTurns=1), _mouse("m2", (1, 2), "right", immunityTurns=1)])
    w = World()
    w.update(a)
    w.safe |= {(x, 1) for x in range(0, 7)} | {(1, 2)}
    w.edge_pts |= {(11, 0), (11, 5), (10, 3)}
    w.leader = "m1"
    cmds, _ = STRATEGIES["diver"](a, w, time.monotonic() + 0.5)
    by = {c["id"]: c for c in cmds}
    assert "path" in by["m1"]
    follow = [tuple(p) for p in by["m2"]["path"]]
    assert all(p in w.safe for p in follow), follow


def test_known_trap_in_corridor_does_not_lock_the_path():
    w = World()
    cells = [[x, 0] for x in range(10)]
    a = parse_arena({"roundId": "r", "turnNo": 100, "nextTurnIn": 1.0,
                     "mice": [_mouse("m1", (0, 0), "right", immunityTurns=1)],
                     "cells": cells, "walls": [[x, 1] for x in range(10)]})
    w.update(a)
    w.hazards.add((3, 0))
    w.hazard_turn[(3, 0)] = 10  # сработала давно: снова активна, но обхода нет
    parent, cost = w.dijkstra((0, 0), penalty=w.hazard_cost(), max_cost=200)
    assert (9, 0) in cost and cost[(9, 0)] > 40
    w.hazard_turn[(3, 0)] = 99  # только что сработала: выключена, идём как по обычной клетке
    parent, cost = w.dijkstra((0, 0), penalty=w.hazard_cost(), new_cost=1)
    assert cost[(9, 0)] == 9


def test_diver_walks_to_known_exit():
    from bot.games.datsescape.strategies import STRATEGIES
    a = _at(100, [_mouse("m1", (1, 1), "right", immunityTurns=1)])
    w = World()
    w.update(a)
    w.exit = (5, 1)
    w.exit_cells = {(5, 1)}
    cmds, _ = STRATEGIES["diver"](a, w, time.monotonic() + 0.5)
    assert cmds[0]["path"][-1] == [5, 1]


def test_diver_heals_coin_carrier_before_it_can_die_to_a_ball():
    from bot.games.datsescape.strategies import STRATEGIES

    a = _at(100, [
        _mouse("carrier", (1, 1), "right", immunityTurns=1, hp=75, pocket={"coins": 4, "cheese": 1}),
        _mouse("scout", (2, 1), "right", immunityTurns=1, hp=75, pocket={"coins": 0, "cheese": 1}),
    ])
    w = World()
    w.update(a)
    cmds, _ = STRATEGIES["diver"](a, w, time.monotonic() + 0.5)
    assert [cmd for cmd in cmds if cmd.get("heal")] == [{"id": "carrier", "heal": 1}]


def test_diver_leaves_the_ball_lane_before_healing():
    from bot.games.datsescape.strategies import STRATEGIES

    a = _at(100, [
        _mouse("carrier", (3, 2), "right", hp=75, pocket={"coins": 7, "cheese": 1},
               equipment={"belt": 1}),
    ], traps=[{"type": "ball", "position": [1, 2], "facing": "right", "active": True}])
    w = World()
    _left_spawn(w, a)
    w.safe.add((3, 3))
    cmds, _ = STRATEGIES["diver"](a, w, time.monotonic() + 0.5)
    assert cmds == [{"id": "carrier", "path": [[3, 3]]}]


def test_center_from_map_size():
    # test-7: size 823 -> центр (411, 411); без size оценка уходила в (440, 440)
    w = World()
    w.update(parse_arena(RAW))
    assert w.center() == (440, 440)
    w.update(parse_arena({**RAW, "turnNo": 126, "size": [823, 823]}))
    assert w.center() == (411, 411)


def test_teleport_under_mouse_uses_previous_tick_only():
    for gap in (1, 2):
        world = World()
        world.update(parse_arena(RAW))
        move = {"mouseId": "m1", "reason": "teleport", "steps": 0, "position": [7, 1]}
        mouse = dict(RAW["mice"][0], position=[7, 1])
        arena = parse_arena(dict(RAW, turnNo=125 + gap, mice=[mouse], moves=[move]))
        world.update(arena)
        world.note_moves(arena.moves, [])
        assert world.hazards == ({(1, 1)} if gap == 1 else set())


def test_scavenger_targets_hidden_bag_and_forgets_empty_cell():
    from bot.games.datsescape.strategies import STRATEGIES

    world = World()
    arena = parse_arena(dict(RAW, size=[823, 823], coins=[], bags=[{"position": [3, 1]}]))
    world.update(arena)
    world.left_spawn.add("m1")
    strategy = STRATEGIES["scavenger"]
    cmds, _ = strategy(arena, world, time.monotonic() + 0.5)
    assert cmds[0]["path"][-1] == [3, 1]
    arena.bags.clear()
    arena.turn += 1
    world.update(arena)
    strategy(arena, world, time.monotonic() + 0.5)
    assert not world.hidden_bags


def test_delivery_heals_in_one_turn_with_available_cheese():
    from bot.games.datsescape.strategies import STRATEGIES

    for name in ("courier", "scavenger"):
        for hp, cheese, expected in ((25, 2, 2), (25, 1, 1), (50, 2, 1), (75, 2, 1)):
            mouse = dict(RAW["mice"][0], hp=hp, pocket={"coins": 5, "cheese": cheese})
            arena = parse_arena(dict(RAW, size=[823, 823], mice=[mouse]))
            world = World()
            world.update(arena)
            world.left_spawn.add("m1")
            cmds, _ = STRATEGIES[name](arena, world, time.monotonic() + 0.5)
            assert cmds == [{"id": "m1", "heal": expected}]


def test_scavenger_tracks_pickups_per_mouse_and_bag():
    from bot.games.datsescape.courier import scavenger

    world = World()
    cell = (3, 1)

    def step(turn, mid, x, bag=True):
        mouse = dict(RAW["mice"][0], id=mid, position=[x, 1], immunityTurns=1)
        arena = parse_arena(dict(RAW, turnNo=turn, size=[823, 823], mice=[mouse],
                                 cells=[[x, 1] for x in range(1, 4)], coins=[], traps=[],
                                 walls=[[0, 1], [4, 1]] + [[x, y] for x in range(1, 4) for y in (0, 2)],
                                 bags=[{"position": cell}] if bag else []))
        world.update(arena)
        return scavenger(arena, world, time.monotonic() + 0.5)[0]

    step(1, "a", 3, bag=False)
    assert step(2, "a", 1)[0]["path"][-1] == list(cell)
    step(3, "a", 3)
    assert step(4, "a", 1) == []
    assert step(5, "b", 1)[0]["path"][-1] == list(cell)
    step(6, "a", 1, bag=False)
    assert step(7, "a", 1)[0]["path"][-1] == list(cell)
    step(8, "a", 3)
    assert step(21, "a", 1)[0]["path"][-1] == list(cell)


def test_replay_maps_wall_to_recorded_path_only_on_adjacent_turns():
    from bench.replay_check import replay_states

    move = {"mouseId": "m1", "reason": "wall", "steps": 0}
    rows = [{"kind": "tick", "arena": dict(RAW, turnNo=turn, moves=[move]),
             "commands": [mouse_cmd("m1", path=[cell])]}
            for turn, cell in [(1, (2, 1)), (2, (1, 2)), (4, (1, 2))]]
    states = replay_states(rows)
    assert (2, 1) not in next(states)[1].walls
    assert (2, 1) in next(states)[1].walls
    assert (1, 2) not in next(states)[1].walls


def test_summary_distinguishes_exit_death_and_missing_ticks(tmp_path):
    import json
    from bench.round_summary import summarize

    (tmp_path / "meta.json").write_text("{}")
    rows = []
    for turn, pos, move in [(1, [1, 1], None), (2, None, None),
                            (3, [8, 8], None), (4, None, {"alive": False}),
                            (5, [9, 9], None), (7, None, {"alive": False}),
                            (8, [7, 10], None), (9, None, {"position": [8, 10]})]:
        mouse = dict(RAW["mice"][0], position=pos, hp=50, pocket={"coins": 4})
        arena = dict(RAW, size=[21, 21], turnNo=turn, mice=[mouse] if pos else [],
                     moves=[dict(move, mouseId="m1")] if move else [])
        rows.append(json.dumps(dict(kind="tick", turn=turn, arena=arena, round="r")))
    (tmp_path / "ticks.jsonl").write_text("\n".join(rows))
    result = summarize(tmp_path)
    assert result["evacuated_mice_guess"] == 1
    assert result["min_loaded_radius"] == 1.4
    assert result["carrier_deaths"] == 1
    assert result["coins_at_death"] == 4
    assert result["wounded_without_cheese_ticks"] == 4


def test_scavenger_assigns_cheese_before_bags_and_leaves_only_option_for_carrier():
    from bot.games.datsescape.courier import scavenger

    def plan(hazard=False, near_exit=False):
        scout = dict(RAW["mice"][0], id="a", position=[5, 1], immunityTurns=1)
        carrier = dict(scout, id="b", position=[1, 1], pocket={"coins": 5, "cheese": 1})
        arena = parse_arena(dict(RAW, size=[23, 3] if near_exit else [823, 823],
                                 mice=[scout, carrier], traps=[], walls=[], coins=[],
                                 cells=[[x, 1] for x in range(1, 12)],
                                 cheese=[[4, 1], [10, 1]], bags=[{"position": [6, 1]}]))
        world = World()
        world.update(arena)
        if hazard:
            world.hazards.add((8, 1))
        cmds, _ = scavenger(arena, world, time.monotonic() + 0.5)
        return {cmd["id"]: cmd["path"][-1] for cmd in cmds}

    assert plan() == {"a": [10, 1], "b": [4, 1]}
    assert plan(hazard=True)["a"] == [4, 1]
    assert plan(near_exit=True)["a"] == [9, 1]


def test_scavenger_distant_ball_does_not_reverse_route_and_near_ball_allows_wait():
    from bot.games.datsescape.courier import scavenger

    world = World()
    # Коридор с двумя выходами в туман. Шар пересекает его при x=16.
    cells = [[x, 30] for x in range(1, 25)]
    walls = [[x, y] for x in range(1, 25) for y in (29, 31) if x != 16]
    cells.extend([[16, 29], [16, 31]])
    walls.extend([[16, 28], [16, 32]])
    for turn, x, expected in [(1, 8, 13), (2, 13, 15), (3, 15, None), (7, 15, 20)]:
        mouse = dict(RAW["mice"][0], position=[x, 30], immunityTurns=1)
        traps = [{"type": "ball", "position": [16, 29], "facing": "down", "active": True}]
        arena = parse_arena(dict(RAW, turnNo=turn, size=[61, 61], cells=cells, walls=walls,
                                 mice=[mouse], traps=traps if turn < 7 else [], coins=[]))
        world.update(arena)
        cmds, _ = scavenger(arena, world, time.monotonic() + 0.5)
        if expected is None:
            assert not cmds
        else:
            assert cmds[0]["path"] == [[i, 30] for i in range(x + 1, expected + 1)]


def test_scavenger_rejoins_route_around_ball_without_using_hatch():
    from bot.games.datsescape.courier import _safe_leg

    world = World()
    world.free = {(x, y) for x in range(1, 5) for y in range(3)}
    world.hazards.add((2, 0))
    mouse = parse_arena(RAW).mice[0]
    leg = _safe_leg(world, mouse, [(2, 1), (3, 1), (4, 1)], {(2, 1)}, set())
    assert len(leg) == 5 and leg[-1] == (4, 1)
    assert (2, 2) in leg and not set(leg) & {(2, 1), (2, 0)}
