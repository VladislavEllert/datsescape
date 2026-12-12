from bot.games.datsescape.api import FACING, parse_arena
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.world import World


def mouse(i, pos, facing="right", **extra):
    return {"id": str(i), "position": list(pos), "facing": facing, "speed": 5, "hp": 100, **extra}


def arena(turn, mice, enemies=(), size=20):
    return parse_arena({
        "roundId": "test", "turnNo": turn, "size": [100, 100],
        "cells": [[x, y] for x in range(1, size) for y in range(1, size)],
        "mice": list(mice), "enemy": list(enemies),
    })


def play(w, a):
    w.update(a)
    w.left_spawn.update(m.id for m in a.mice)
    w.own_spawn.clear()
    return STRATEGIES["slayer"](a, w, float("inf"))


def end(a, cmds, mid):
    """Клетка и направление мыши после её команды."""
    m = next(m for m in a.mice if m.id == mid)
    c = next((c for c in cmds if c["id"] == mid), {})
    path = [m.pos] + [tuple(p) for p in c.get("path", [])]
    if len(path) < 2:
        return m.pos, c.get("facing", m.facing)
    step = (path[-1][0] - path[-2][0], path[-1][1] - path[-2][1])
    return path[-1], next(f for f, v in FACING.items() if v == step)


def far(n):
    return [mouse(i, (2, i + 2)) for i in range(n)]


def test_small_squad_recalls_at_once_and_full_squad_never():
    assert play(World(), arena(100, far(2)))[1]
    assert play(World(), arena(100, far(1)))[1]
    assert not play(World(), arena(100, far(3)))[1]
    assert not play(World(), arena(875, far(1)))[1]


def test_lethal_dash_goes_before_recall():
    foe = mouse("e", (6, 2), hp=30, seenBy=["0"])
    cmds, recall = play(World(), arena(100, far(1), [foe]))
    assert not recall
    assert [c["target"] for c in cmds if "target" in c] == ["e"]


def test_rejected_recall_does_not_stop_the_hunt():
    w = World()
    recalls, moved = [], 0
    pos = (2, 2)
    for turn in range(100, 200):
        a = arena(turn, [mouse(0, pos)])
        cmds, recall = play(w, a)
        assert cmds and not any("target" in c for c in cmds)  # команды есть и вместе с отзывом
        recalls += [turn] if recall else []
        new = end(a, cmds, "0")[0]
        moved += new != pos
        pos = new
    assert 2 <= len(recalls) <= 6
    assert all(b - a > 5 for a, b in zip(recalls, recalls[1:]))
    assert moved > 80


def test_accepted_recall_resets_the_pause():
    w = World()
    assert play(w, arena(100, far(2)))[1]
    assert not play(w, arena(101, far(2)))[1]      # отказ: мыши на месте
    assert play(w, arena(107, far(2)))[1]          # пауза кончилась
    play(w, arena(108, []))                        # отзыв принят
    assert not play(w, arena(114, far(7)))[1]
    assert play(w, arena(200, far(2)))[1]


def test_ready_mouse_takes_a_cell_to_finish_wounded_enemy():
    # Мышь видит цель, но голова не туда: бить можно только следующим ходом.
    foe = mouse("e", (9, 6), "right", dashCooldown=3, hp=50)
    a = arena(100, [mouse(0, (4, 6), "up"), mouse(1, (3, 8), "up", dashCooldown=2),
                    mouse(2, (3, 4), "up", dashCooldown=2)], [foe])
    cmds, recall = play(World(), a)
    assert not recall
    cell, facing = end(a, cmds, "0")
    assert facing == "right" and cell[0] < 9  # удар в спину, 50 урона
    # Свои не закрывают обзор на цель.
    if cell[1] == 6:
        for mid in "12":
            c = end(a, cmds, mid)[0]
            assert not (c[1] == 6 and cell[0] < c[0] < 9)


def test_cooling_mouse_does_not_keep_its_back_to_a_ready_enemy():
    foe = mouse("e", (9, 6), "left")
    a = arena(100, [mouse(0, (5, 6), "left", dashCooldown=3), mouse(1, (4, 9), "right", dashCooldown=3),
                    mouse(2, (4, 3), "right", dashCooldown=3)], [foe])
    a.mice[0].hp = 50
    cmds, _ = play(World(), a)
    cell, facing = end(a, cmds, "0")
    if cell == (5, 6):
        assert facing == "right"
    else:
        assert abs(cell[0] - 9) + abs(cell[1] - 6) > 4


def test_equal_damage_prefers_enemy_on_cooldown():
    foes = [mouse("ready", (6, 4), "up", seenBy=["0"], hp=30),
            mouse("cooling", (6, 8), "up", seenBy=["0"], dashCooldown=2, hp=30)]
    a = arena(100, [mouse(0, (2, 6)), mouse(1, (2, 5), dashCooldown=3), mouse(2, (2, 7), dashCooldown=3)], foes)
    cmds, _ = play(World(), a)
    assert [c["target"] for c in cmds if "target" in c] == ["cooling"]


def test_patrol_keeps_the_squad_together_and_moving():
    w = World()
    cells = {str(i): (2 + i, 2) for i in range(7)}
    cells["6"] = (18, 18)
    facing = {i: "right" for i in cells}
    walked = 0
    for turn in range(100, 112):
        a = arena(turn, [mouse(i, p, facing[i]) for i, p in cells.items()], size=40)
        cmds, recall = play(w, a)
        assert not recall
        for i in cells:
            new, facing[i] = end(a, cmds, i)
            walked += abs(new[0] - cells[i][0]) + abs(new[1] - cells[i][1])
            cells[i] = new
        assert len(set(cells.values())) == 7
    assert walked > 12 * 7
    assert max(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in cells.values() for b in cells.values()) <= 14


def test_enclosed_mouse_still_sends_commands_and_leaves():
    w = World()
    pos = (5, 5)
    moved = False
    for turn in range(880, 892):
        a = arena(turn, [mouse(0, pos)])
        a.cells = [(5, 5)]
        w.update(a)
        w.left_spawn.add("0")
        w.hazards |= {(4, 5), (6, 5), (5, 4), (5, 6)}
        cmds, recall = STRATEGIES["slayer"](a, w, float("inf"))
        assert cmds and not recall
        moved = moved or any("path" in c for c in cmds)
    assert moved
