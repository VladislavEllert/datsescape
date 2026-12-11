"""Адаптер DatsEscape: разбор GET /api/arena и запросы по docs/datsescape-rules.md.

Пустые списки сервер может не присылать, поэтому каждое поле читается с дефолтом.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bot.core.client import ApiResult, GameClient

Cell = tuple[int, int]

# Направление головы -> шаг по сетке. Ось y: "up" уменьшает y (проверить на сервере,
# см. открытые вопросы в docs/datsescape-rules.md).
FACING: dict[str, Cell] = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
STEPS: list[Cell] = list(FACING.values())


def _cell(v: Any) -> Cell:
    return int(v[0]), int(v[1])


@dataclass
class Mouse:
    id: str
    pos: Cell
    facing: str
    speed: int
    hp: int
    coins: int
    cheese: int
    equipment: dict[str, int]
    dash_cooldown: int
    immunity: int
    team: str | None = None
    seen_by: list[str] = field(default_factory=list)


@dataclass
class Bag:
    pos: Cell
    coins: int
    cheese: int
    items: dict[str, int]


@dataclass
class Ball:
    pos: Cell
    facing: str
    active: bool


@dataclass
class Arena:
    round_id: str
    turn: int
    next_turn_in: float
    mice: list[Mouse]
    enemies: list[Mouse]
    cells: list[Cell]
    walls: list[Cell]
    coins: dict[Cell, int]
    cheese: dict[Cell, int]
    items: dict[str, list[Cell]]  # boots/belts/armors/caps
    bags: list[Bag]
    balls: list[Ball]
    trap_events: list[dict]
    moves: list[dict]
    raw: dict = field(repr=False, default_factory=dict)


def _mouse(d: dict) -> Mouse:
    pocket = d.get("pocket") or {}
    return Mouse(
        id=str(d.get("id")),
        pos=_cell(d.get("position", [0, 0])),
        facing=d.get("facing") or "up",
        speed=int(d.get("speed", 5) or 5),
        hp=int(d.get("hp", 0) or 0),
        coins=int(pocket.get("coins", 0) or 0),
        cheese=int(pocket.get("cheese", 0) or 0),
        equipment={k: int(v or 0) for k, v in (d.get("equipment") or {}).items()},
        dash_cooldown=int(d.get("dashCooldown", 0) or 0),
        immunity=int(d.get("immunityTurns", 0) or 0),
        team=d.get("teamId"),
        seen_by=list(d.get("seenBy") or []),
    )


def parse_arena(d: dict) -> Arena:
    def amounts(key: str) -> dict[Cell, int]:
        # Документация обещает [x, y, amount], живой сервер 11.12 шлёт [x, y]: тогда amount = 1.
        return {(int(v[0]), int(v[1])): int(v[2]) if len(v) > 2 else 1 for v in (d.get(key) or [])}

    bags = []
    for b in d.get("bags") or []:
        bags.append(Bag(pos=_cell(b.get("position", [0, 0])),
                        coins=int(b.get("coins", 0) or 0), cheese=int(b.get("cheese", 0) or 0),
                        items={k: int(b.get(k, 0) or 0) for k in ("boots", "belt", "armor", "cap")}))
    return Arena(
        round_id=str(d.get("roundId", "")),
        turn=int(d.get("turnNo", 0) or 0),
        next_turn_in=float(d.get("nextTurnIn", 0) or 0),
        mice=[_mouse(m) for m in d.get("mice") or []],
        enemies=[_mouse(m) for m in d.get("enemy") or []],
        cells=[_cell(c) for c in d.get("cells") or []],
        walls=[_cell(c) for c in d.get("walls") or []],
        coins=amounts("coins"),
        cheese=amounts("cheese"),
        items={k: [_cell(c) for c in d.get(k) or []] for k in ("boots", "belts", "armors", "caps")},
        bags=bags,
        balls=[Ball(_cell(t.get("position", [0, 0])), t.get("facing") or "up", bool(t.get("active", True)))
               for t in d.get("traps") or []],
        trap_events=list(d.get("trapEvents") or []),
        moves=list(d.get("moves") or []),
        raw=d,
    )


def mouse_cmd(mid: str, *, path: list[Cell] | None = None, facing: str | None = None,
              heal: int | None = None, target: str | None = None, boost: bool = False,
              equip: list[str] | None = None) -> dict:
    """Одна команда мыши в формате command.Mouse."""
    c: dict[str, Any] = {"id": mid}
    if path:
        c["path"] = [list(p) for p in path]
    if facing:
        c["facing"] = facing
    if heal:
        c["heal"] = heal
    if target:
        c["target"] = target
        if boost:
            c["boost"] = True
    if equip:
        c["equip"] = equip
    return c


class DatsEscapeApi:
    """Тонкая обёртка над эндпоинтами. Лимит 3 rps держит GameClient."""

    def __init__(self, client: GameClient):
        self.client = client

    def arena(self) -> tuple[ApiResult, Arena | None]:
        res = self.client.get("/api/arena")
        if res.status != 200 or not isinstance(res.data, dict):
            return res, None
        try:
            return res, parse_arena(res.data)
        except (TypeError, ValueError, KeyError, IndexError) as e:
            res.error = f"parse_arena: {e!r}"
            return res, None

    def move(self, round_id: str, turn: int, mice: list[dict], recall: bool = False) -> ApiResult:
        body: dict[str, Any] = {"roundId": round_id, "turnNo": turn, "mice": mice}
        if recall:
            body["recall"] = True
        return self.client.post("/api/move", json=body)

    def logs(self) -> ApiResult:
        return self.client.get("/api/logs")

    def rounds(self) -> ApiResult:
        return self.client.get("/api/rounds")
