"""Адаптер Snake3D по официальному doc.pdf DatsTeam."""
from __future__ import annotations

from dataclasses import dataclass, field

from bot.core.client import ApiResult, GameClient

MOVE_PATH = "/api/move"

Point = tuple[int, int, int]


@dataclass
class Snake:
    id: str
    body: list[Point]  # body[0] — голова
    direction: Point | None
    alive: bool


@dataclass
class State:
    size: Point
    turn: int
    points: float
    tick_remain_ms: int | None
    snakes: list[Snake]
    enemies: list[list[Point]]
    fences: list[Point]
    food: list[tuple[Point, float]]
    raw: dict = field(repr=False, default_factory=dict)


def _pt(v) -> Point:
    return tuple(int(x) for x in v)  # type: ignore[return-value]


def parse_state(d: dict) -> State:
    snakes = []
    for s in d.get("snakes", []) or []:
        body = [_pt(c) for c in s.get("geometry", []) or []]
        snakes.append(Snake(
            id=str(s.get("id")),
            body=body,
            direction=_pt(direct) if (direct := s.get("oldDirection") or s.get("direction")) else None,
            alive=s.get("status", "alive") == "alive" and bool(body),
        ))
    enemies = [[_pt(c) for c in e.get("geometry", []) or []]
               for e in d.get("enemies", []) or [] if e.get("status", "alive") == "alive"]
    food = [(_pt(f["c"]), float(f.get("points", 1))) for f in d.get("food", []) or [] if "c" in f]
    return State(
        size=_pt(d.get("mapSize", [0, 0, 0])),
        turn=int(d.get("turn", 0) or 0),
        points=float(d.get("points", 0) or 0),
        tick_remain_ms=d.get("tickRemainMs"),
        snakes=snakes,
        enemies=enemies,
        fences=[_pt(c) for c in d.get("fences", []) or []],
        food=food,
        raw=d,
    )


class Snake3DApi:
    def __init__(self, client: GameClient):
        self.client = client

    def move(self, commands: dict[str, Point]) -> tuple[ApiResult, State | None]:
        """Отправляет команды и получает снимок текущего тика.
        Пустой список змей = просто получить состояние."""
        body = {"snakes": [{"id": sid, "direction": list(d)} for sid, d in commands.items()]}
        res = self.client.post(MOVE_PATH, json=body)
        state = parse_state(res.data) if isinstance(res.data, dict) and res.status == 200 else None
        return res, state
