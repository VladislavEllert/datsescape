from bot.games.datsescape.api import parse_arena
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.world import World


def arena(turn, count=1, enemy=None):
    return parse_arena({
        "roundId": "test", "turnNo": turn, "size": [100, 100],
        "cells": [[x, y] for x in range(1, 15) for y in range(1, 15)],
        "mice": [dict(id=str(i), position=[2, i+2], facing="right", speed=5,
                      hp=100) for i in range(count)],
        "enemy": [enemy] if enemy else [],
    })


def play(w, a):
    w.update(a)
    w.left_spawn.update(m.id for m in a.mice)
    return STRATEGIES["predator"](a, w, float("inf"))


def test_recall_requires_uninterrupted_isolation():
    w = World()
    for turn in (1, 2, 3, 4, 5, 7, 8, 9, 10, 11):
        assert not play(w, arena(turn))[1]
    assert play(w, arena(12)) == ([], True)
    for turn in range(13, 22):
        assert not play(w, arena(turn, 2))[1]
    assert play(w, arena(22, 2)) == ([], True)
    for turn in range(880, 899):
        assert not play(w, arena(turn))[1]


def test_predator_does_not_spend_two_dashes_on_one_easy_kill():
    a = arena(1, 7, dict(id="e", position=[5, 2], facing="right", hp=30,
                         seenBy=["0", "1"]))
    a.mice[1].facing = "up"
    cmds, recall = play(World(), a)
    assert not recall
    assert [c["target"] for c in cmds if "target" in c] == ["e"]
    assert len({c["id"] for c in cmds}) == len(cmds)


def test_predator_turns_corner_before_immunity_expires():
    a = arena(1, enemy=dict(id="e", position=[3, 4], facing="down", hp=30,
                            seenBy=["0"], immunityTurns=1))
    a.cells = [(2, 2), (3, 2), (3, 3), (3, 4)]
    cmds, recall = play(World(), a)
    assert not recall
    assert cmds == [{"id": "0", "path": [[3, 2], [3, 3]]}]


def test_predator_never_recalls_in_contact_or_with_full_squad():
    w = World()
    for turn in range(1, 13):
        assert not play(w, arena(turn, 7))[1]
    for turn in range(13, 26):
        a = arena(turn, enemy=dict(id="e", position=[4, 2], facing="right",
                                   hp=100, seenBy=["0"], immunityTurns=8))
        cmds, recall = play(w, a)
        assert not recall and not any("target" in c for c in cmds)
