from bot.games.datsescape.api import parse_arena
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.hunter import _carriers
from bot.games.datsescape.world import World


def squad():
    return parse_arena({
        "roundId": "seven", "turnNo": 1, "size": [100, 100],
        "cells": [[x, y] for x in range(1, 16) for y in range(1, 16)],
        "mice": [dict(id=str(i), position=[2, i+2], facing="right", speed=5,
                      hp=100, immunityTurns=8) for i in range(7)],
        "enemy": [dict(id="e", position=[4, 2], facing="right", hp=30,
                       seenBy=["0"], immunityTurns=4)],
    })


def test_roles_persist_and_empty_survivor_returns_to_hunt():
    a, w = squad(), World()
    w.update(a)
    assert _carriers(a, w) == {"0", "1"}
    a.mice.reverse()
    a.mice.pop()
    assert _carriers(a, w) == {"1"}
    a.mice = a.mice[-1:]
    assert not _carriers(a, w)
    a.mice[0].coins = 2
    assert _carriers(a, w) == {"1"}


def test_seven_actions_and_immunity():
    a, w = squad(), World()
    w.update(a)
    assert a.enemies[0].pos not in w.edge_pts
    def play():
        cmds, recall = STRATEGIES["hybrid"](a, w, float("inf"))
        assert not recall
        assert len(cmds) == len({c["id"] for c in cmds}) == 7
        ends = [tuple(c["path"][-1]) for c in cmds if c.get("path") and "target" not in c]
        assert len(set(ends)) == len(ends)
        return [c["id"] for c in cmds if "target" in c]
    assert play() == []
    a.enemies[0].immunity = 0
    assert play() == ["0"]
    a.mice[0].coins = 1
    assert play() == []



def test_trial_only_on_test_host(tmp_path, monkeypatch):
    from bot.games.datsescape import run

    champion = tmp_path / "CHAMPION"
    monkeypatch.setattr(run, "CHAMPION_FILE", champion)
    champion.write_text("hunter")
    assert run.default_strategy("http://games-test.datsteam.dev") == "hunter"
    (tmp_path / "TEST_STRATEGY").write_text("hybrid")
    assert run.default_strategy("https://games-test.datsteam.dev/") == "hybrid"
    assert run.default_strategy("http://games.datsteam.dev") == "hunter"
    assert run.default_strategy("http://localhost") == "hunter"
