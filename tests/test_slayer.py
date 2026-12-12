from bot.games.datsescape.api import FACING, parse_arena
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.slayer import _restart_pays
from bot.games.datsescape.world import World


def test_joint_dash_covers_enemy_turn_in_test50():
    """На ходу 309 противник повернулся и пережил одиночный удар с 30 HP."""
    from pathlib import Path

    from bench.replay_check import replay_states
    from bench.round_summary import load
    from bench.slayer_finishes import finishes
    from bot.games.datsescape.strategies import _hit_damage

    run = Path(__file__).resolve().parents[1] / "runs/20261212-162400-datsescape-slayer"
    _, rows = load(run)
    sample = [t for t in rows if t.get("turn") in (309, 310)]
    assert finishes(sample)["cooling_turned"] == 1
    assert not finishes(sample[:1])
    a, w = next((a, w) for a, w in replay_states(rows) if a.turn == 309)
    target = next(e for e in a.enemies if e.id == "5b356dfbf2b387c320956270657c0444")
    assert target.hp == 50 and target.dash_cooldown == 1
    cmds, recall = STRATEGIES["slayer"](a, w, 0.0)
    attackers = {c["id"] for c in cmds if c.get("target") == target.id}
    assert not recall and len(attackers) == 2
    for facing in FACING:
        assert sum(_hit_damage(m.facing, facing) for m in a.mice if m.id in attackers) >= target.hp


def test_test48_recall_threshold_with_expired_forecast_budget():
    """Реальные снимки отказа тройке и принятого отзыва двойки."""
    from pathlib import Path

    from bench.replay_check import replay_states
    from bench.round_summary import load

    run = Path(__file__).resolve().parents[1] / "runs/20261212-153742-datsescape-slayer"
    _, rows = load(run)
    decisions = {}
    for a, w in replay_states(rows):
        if a.turn in (78, 94):
            cmds, recall = STRATEGIES["slayer"](a, w, 0.0)
            assert cmds
            decisions[a.turn] = (len(a.mice), recall)
        if a.turn >= 94:
            break
    assert decisions == {78: (3, False), 94: (2, True)}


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
    assert not play(World(), arena(100, far(4)))[1]
    assert not play(World(), arena(892, far(1)))[1]


def ask(w, turn, n, reply=(200, None)):
    """Ход с n мышами. reply — ответ сервера, если бот попросил отзыв."""
    cmds, recall = play(w, arena(turn, far(n)))
    assert cmds
    if recall:
        w.recall_reply = (turn, *reply)
    return recall


def test_refused_recall_of_three_does_not_block_recall_of_two():
    for reply in ((200, None), (400, ["recall is not allowed"])):
        w = World()
        w.update(arena(99, far(3)))
        w.recall_limit = 3  # старый порог, проверяем защиту при отказе
        assert ask(w, 100, 3, reply)
        assert not any(ask(w, turn, 3) for turn in range(101, 140))
        assert ask(w, 140, 2)
    # Отказ и гибель мыши в одном ходу: просим снова сразу.
    w = World()
    w.update(arena(99, far(3)))
    w.recall_limit = 3
    assert ask(w, 100, 3) and ask(w, 101, 2)
    # Новый раунд — новая проверка.
    a = arena(100, far(3))
    a.round_id = "next"
    assert not play(w, a)[1]
    assert w.recall_limit == 2


def test_late_or_lost_recall_is_repeated_at_once():
    late = (200, ["command is for turn 100, the current turn is 101"])
    for n in (1, 2):
        for reply in (late, (0, None)):
            w = World()
            assert ask(w, 100, n, reply)
            assert ask(w, 101, n)
            assert w.recall_failures == 0


def test_recall_stops_earlier_with_higher_score_and_more_mice():
    def last(score, n):
        w = World()
        w.score, w.squad_size = score, 7
        return max(t for t in range(899) if _restart_pays(w, t, n))

    assert last(0, 3) > last(100, 3) > last(200, 3) > 800
    assert last(100, 1) >= last(100, 2) > last(100, 3)


def test_trio_without_recall_goes_for_the_enemy():
    foes = [mouse(f"e{i}", (14, 8 + i), "left") for i in range(5)]
    mice = [mouse(i, (4, 9 + i), dashCooldown=3) for i in range(3)]

    def gap(limit):
        w = World()
        a = arena(100, mice, foes)
        w.update(a)
        w.recall_limit = limit
        w.recall_until = 101 if limit == 3 else 0
        cmds, recall = play(w, a)
        assert not recall
        return sum(14 - end(a, cmds, str(i))[0][0] for i in range(3))

    assert gap(2) < gap(3)


def test_own_score_counts_landed_kills_and_squad_penalty():
    w = World()
    foe = mouse("e", (6, 2), hp=30, seenBy=["0"])
    play(w, arena(100, far(7), [foe]))
    a = arena(101, far(7))
    a.moves = [{"mouseId": "0", "action": "dash", "completed": True, "alive": True}]
    play(w, a)
    assert w.score == 1
    play(w, arena(102, far(2)))
    play(w, arena(108, far(7)))
    assert w.score == 0


def test_patrol_drops_a_trail_already_seen_empty():
    w = World()
    foe = mouse("e", (10, 2))
    pos = {str(i): (2 + i, 2) for i in range(4)}
    play(w, arena(100, [mouse(i, p) for i, p in pos.items()], [foe], size=60))
    for turn in range(101, 112):
        a = arena(turn, [mouse(i, p) for i, p in pos.items()], size=60)
        cmds, _ = play(w, a)
        pos = {i: end(a, cmds, i)[0] for i in pos}
    assert w.patrol and not w.patrol[2]  # цель уже не по следу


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
        w.recall_until = 999
        w.hazards |= {(4, 5), (6, 5), (5, 4), (5, 6)}
        cmds, recall = STRATEGIES["slayer"](a, w, float("inf"))
        assert cmds and not recall
        moved = moved or any("path" in c for c in cmds)
    assert moved


def test_early_strike_gives_up_immunity_only_when_it_pays():
    """Под долгим иммунитетом бьём в спину, а слабый удар в лоб не тратит защиту."""
    def target(facing):
        foe = mouse("e", (12, 10), facing, immunityTurns=0, dashCooldown=3, seenBy=["1"])
        a = arena(20, [mouse(1, (8, 10), immunityTurns=5)], [foe])
        w = World()
        w.update(a)
        return [c for c in STRATEGIES["slayer"](a, w, float("inf"))[0] if "target" in c]

    assert target("right")
    assert not target("left")


def test_dash_reaches_eleven_cells_after_balance_change():
    """Враг в 12 клетках по прямой: 11 шагов рывка и удар. На 13 клетках уже не достаём."""
    from bot.games.datsescape.hunter import _dash_options

    def options(distance):
        foe = mouse("e", (3 + distance, 10), "right", seenBy=["1"])
        a = arena(20, [mouse(1, (3, 10), speed=8)], [foe])
        w = World()
        w.update(a)
        return _dash_options(a.mice[0], a, w, {(3, 10), foe_pos(foe)}, set(), set())

    def foe_pos(foe):
        return tuple(foe["position"])

    assert [(o["steps"], o["boost"]) for o in options(12)] == [(11, False)]
    assert not options(13)
