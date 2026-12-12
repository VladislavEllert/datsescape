"""Бот DatsEscape.

    python -m bot.games.datsescape.run --strategy explore [--turns 0] [--dry]

Каждый ход: GET /api/arena -> стратегия -> POST /api/move -> запись в runs/.
Лимит API 3 запроса в секунду на токен держит GameClient (rate_limit=3). На ход
уходит два запроса, третий — /api/logs, только если сервер отклонил команды.
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path
from urllib.parse import urlsplit

from bot.core.client import GameClient
from bot.core.recorder import Recorder
from bot.games.datsescape.api import DatsEscapeApi
from bot.games.datsescape.strategies import STRATEGIES
from bot.games.datsescape.world import World

TURN_BUDGET = 0.6       # доля времени до следующего хода на расчёт
NO_GAME_SLEEP = 3.0     # errCode 23: нет активного раунда, ждём (10 с стоили бы до 6 ходов на старте)
NET_FAIL_SLEEP = 0.05   # сервер не ответил: ход уже потерян, паузу держат таймаут и лимит запросов
NO_GAME = 23
CHAMPION_FILE = Path(__file__).with_name("CHAMPION")  # имя стратегии по умолчанию


def default_strategy(base_url: str) -> str:
    trial = CHAMPION_FILE.with_name("TEST_STRATEGY")
    if urlsplit(base_url).hostname == "games-test.datsteam.dev" and trial.exists():
        return trial.read_text().strip()
    return CHAMPION_FILE.read_text().strip() if CHAMPION_FILE.exists() else "explore"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", choices=sorted(STRATEGIES))
    ap.add_argument("--exit-on-round-end", action="store_true",
                    help="выйти, когда сыгранный раунд закончился (для scripts/bot_supervisor.sh)")
    ap.add_argument("--turns", type=int, default=0, help="0 = бесконечно")
    ap.add_argument("--dry", action="store_true", help="получить арену и расписание и выйти")
    args = ap.parse_args()

    client = GameClient(retries=1, timeout=1.5, rate_limit=3)
    api = DatsEscapeApi(client)
    if args.dry:
        return dry(api)
    args.strategy = args.strategy or default_strategy(client.base_url)
    if args.strategy not in STRATEGIES:
        ap.error(f"Unknown strategy: {args.strategy}")
    rec = Recorder("datsescape", args.strategy)
    print(f"run: {rec.dir}")
    try:
        return play(api, STRATEGIES[args.strategy], rec, args.turns, args.exit_on_round_end)
    finally:
        rec.close()


def dry(api: DatsEscapeApi) -> int:
    r = api.rounds()
    print(f"rounds: {r.status} {str(r.data)[:600]}")
    res, a = api.arena()
    if a is None:
        print(f"arena: {res.status} {res.data}")
        return 1
    print(f"arena: round={a.round_id} turn={a.turn} next={a.next_turn_in}s mice={len(a.mice)} "
          f"enemy={len(a.enemies)} cells={len(a.cells)} walls={len(a.walls)} "
          f"coins={len(a.coins)} balls={len(a.balls)} api={res.elapsed_ms:.0f}ms")
    return 0


def play(api: DatsEscapeApi, strategy, rec: Recorder, turns: int, exit_on_round_end: bool = False) -> int:
    world = World()
    played = 0
    last_sent: tuple[str, int] | None = None
    last_cmds: list[dict] = []
    while turns == 0 or played < turns:
        res, a = api.arena()
        if a is None and res.status == 200:
            print(f"арена не разобрана: {str(res.data)[:300]}")
        got_at = time.monotonic()
        got_cpu = time.process_time()
        if a is None:
            code = res.data.get("errCode") if isinstance(res.data, dict) else None
            rec.tick(kind="error", status=res.status, error=res.error, response=res.data)
            print(f"нет арены: {res.status} {str(res.data)[:300]}")
            if exit_on_round_end and played and code == NO_GAME:
                print("раунд закончился")
                return 0
            time.sleep(NO_GAME_SLEEP if code == NO_GAME else NET_FAIL_SLEEP if res.status == 0 else 1.0)
            continue
        if exit_on_round_end and played and world.round_id and a.round_id != world.round_id:
            print("начался новый раунд")
            return 0
        try:
            world.update(a)
            world.note_moves(a.moves, last_cmds)
        except Exception as e:  # кривое поле не должно ронять бота посреди раунда
            print(f"world.update упал: {e!r}")
        if (a.round_id, a.turn) == last_sent:
            # ход ещё не сменился: ждём его начала с небольшим запасом
            time.sleep(max(0.05, a.next_turn_in + 0.05))
            continue

        invalid = [m for m in a.moves if m.get("reason") == "invalid"]
        logs = api.logs().data if invalid else None

        deadline = got_at + max(0.1, a.next_turn_in * TURN_BUDGET)
        try:
            cmds, recall = strategy(a, world, deadline)
        except Exception as e:
            print(f"стратегия упала на ходу {a.turn}: {e!r}")
            cmds, recall = [], False
        calc_ms = (time.monotonic() - got_at) * 1000
        calc_cpu_ms = (time.process_time() - got_cpu) * 1000
        if not cmds and not recall:
            # пустой ход сервер отклоняет («empty command»): не тратим запрос
            last_sent = (a.round_id, a.turn)
            last_cmds = []
            time.sleep(max(0.0, a.next_turn_in - (time.monotonic() - got_at) + 0.05))
            continue
        mres = api.move(a.round_id, a.turn, cmds, recall=recall)
        errors = mres.data.get("errors") if isinstance(mres.data, dict) else None
        if recall:
            world.recall_reply = (a.turn, mres.status, errors)
        rec.tick(kind="tick", round=a.round_id, turn=a.turn, calc_ms=round(calc_ms, 1),
                 calc_cpu_ms=round(calc_cpu_ms, 1),
                 api_ms=round(res.elapsed_ms + mres.elapsed_ms, 1), status=mres.status,
                 error=mres.error or (str(errors) if errors else None),
                 mice=len(a.mice), coins_carried=sum(m.coins for m in a.mice),
                 known=len(world.free), commands=cmds, recall=recall,
                 logs=logs, arena=a.raw, response=mres.data)
        last_sent = (a.round_id, a.turn)
        last_cmds = cmds
        played += 1
        if mres.error or errors:
            print(f"turn {a.turn}: ход отклонён {mres.status} {errors}")
            # отказ всего запроса не из-за опоздания: если в нём были рывки, дальше только
            # прямые (рывок с поворотом — наше толкование правил, v4)
            if errors and any("target" in c for c in cmds) and not any(
                    "turn" in str(e) or "empty" in str(e) for e in errors):
                world.no_bent_dash = True
                print("рывки с поворотом отключены до конца раунда")
        if played % 20 == 0:
            print(f"turn={a.turn} mice={len(a.mice)} carried={sum(m.coins for m in a.mice)} "
                  f"known={len(world.free)} calc={calc_ms:.0f}ms")
        time.sleep(max(0.0, a.next_turn_in - (time.monotonic() - got_at) + 0.05))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
