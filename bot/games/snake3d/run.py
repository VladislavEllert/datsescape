"""Тренировочный бот Snake3D.

    python -m bot.games.snake3d.run --strategy greedy [--ticks 300] [--dry]

Каждый тик: снимок -> ход -> запись ответов в runs/.
"""
from __future__ import annotations

import argparse
import time

from bot.core.client import GameClient
from bot.core.recorder import Recorder
from bot.games.snake3d.api import Snake3DApi
from bot.games.snake3d.strategies import STRATEGIES

TICK_BUDGET = 0.6  # доля оставшегося времени тика на расчёт
TEMPORARY_FAILURE = 75
RECOVERY_DELAYS = (5, 15, 30)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="greedy", choices=sorted(STRATEGIES))
    ap.add_argument("--ticks", type=int, default=0, help="0 = бесконечно")
    ap.add_argument("--dry", action="store_true", help="только получить одно состояние и выйти")
    args = ap.parse_args()

    api = Snake3DApi(GameClient(retries=0))
    strategy = STRATEGIES[args.strategy]
    rec = Recorder("snake3d", args.strategy)
    print(f"run: {rec.dir}")

    try:
        return play(api, strategy, rec, args.ticks, args.dry)
    finally:
        rec.close()


def play(api, strategy, rec, ticks: int, dry: bool) -> int:
    played = 0
    last_turn = None
    state_failures = 0
    uncertain_moves = 0
    while ticks == 0 or played < ticks:
        res, state = api.move({})
        snapshot_at = time.monotonic()
        rec.tick(kind="state", status=res.status, error=res.error,
                 api_ms=round(res.elapsed_ms, 1), response=res.data)
        if state is None:
            print(f"нет состояния: {res.status} {res.error} {str(res.data)[:500]}")
            if res.status == 400 and isinstance(res.data, dict) and res.data.get("errCode") == 23:
                return TEMPORARY_FAILURE
            if res.status != 0:
                return 1
            if state_failures == len(RECOVERY_DELAYS):
                return TEMPORARY_FAILURE
            time.sleep(RECOVERY_DELAYS[state_failures])
            state_failures += 1
            continue
        state_failures = 0
        if dry:
            print(f"ok: size={state.size} turn={state.turn} snakes={len(state.snakes)} "
                  f"food={len(state.food)} points={state.points}")
            return 0

        remain = (1000 if state.tick_remain_ms is None else state.tick_remain_ms) / 1000
        if state.turn == last_turn:
            time.sleep(max(0.05, remain))
            continue
        cmds = strategy(state, snapshot_at + remain * TICK_BUDGET)
        calc_ms = (time.monotonic() - snapshot_at) * 1000
        res, move_state = api.move(cmds)
        server_errors = res.data.get("errors") if isinstance(res.data, dict) else None
        error = res.error
        if move_state is None or server_errors:
            error = error or "сервер не подтвердил ход"
        rec.tick(kind="tick", turn=state.turn, points=state.points, calc_ms=round(calc_ms, 1),
                 api_ms=round(res.elapsed_ms, 1), status=res.status, error=error,
                 commands={k: list(v) for k, v in cmds.items()},
                 alive=sum(s.alive for s in state.snakes), server_errors=server_errors,
                 move_turn=move_state.turn if move_state else None,
                 response=res.data)
        if move_state is None:
            print(f"ошибка хода: {error} {server_errors or ''}")
            if res.status != 0:
                return 1
            if ticks or uncertain_moves == len(RECOVERY_DELAYS):
                return TEMPORARY_FAILURE
            last_turn = state.turn
            time.sleep(RECOVERY_DELAYS[uncertain_moves])
            uncertain_moves += 1
            continue
        uncertain_moves = 0
        if server_errors:
            print(f"ошибка команды на тике {move_state.turn}: {server_errors}")

        last_turn = move_state.turn
        played += 1
        if played % 20 == 0:
            print(f"turn={state.turn} points={state.points} calc={calc_ms:.0f}ms")
        if ticks == 0 or played < ticks:
            if move_state.tick_remain_ms is not None:
                time.sleep(max(0.0, (move_state.tick_remain_ms - res.elapsed_ms / 2) / 1000))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
