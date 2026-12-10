"""Тренировочный бот Snake3D.

    python -m bot.games.snake3d.run --strategy greedy [--ticks 300] [--dry]

Каждый тик: ход -> ответ (состояние следующего тика) -> запись в runs/.
"""
from __future__ import annotations

import argparse
import time

from bot.core.client import GameClient
from bot.core.recorder import Recorder
from bot.games.snake3d.api import Snake3DApi
from bot.games.snake3d.strategies import STRATEGIES

TICK_BUDGET = 0.6  # доля оставшегося времени тика на расчёт


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="greedy", choices=sorted(STRATEGIES))
    ap.add_argument("--ticks", type=int, default=0, help="0 = бесконечно")
    ap.add_argument("--dry", action="store_true", help="только получить одно состояние и выйти")
    args = ap.parse_args()

    api = Snake3DApi(GameClient())
    strategy = STRATEGIES[args.strategy]
    rec = Recorder("snake3d", args.strategy)
    print(f"run: {rec.dir}")

    res, state = api.move({})
    rec.tick(kind="init", status=res.status, error=res.error, response=res.data)
    if state is None:
        print(f"нет состояния: {res.status} {res.error} {str(res.data)[:500]}")
        return
    if args.dry:
        print(f"ok: size={state.size} turn={state.turn} snakes={len(state.snakes)} "
              f"food={len(state.food)} points={state.points}")
        return

    n = 0
    while args.ticks == 0 or n < args.ticks:
        n += 1
        remain = (state.tick_remain_ms or 1000) / 1000
        t0 = time.monotonic()
        try:
            cmds = strategy(state, t0 + remain * TICK_BUDGET)
        except Exception as e:  # стратегия не должна ронять бота
            cmds, err = {}, repr(e)
        else:
            err = None
        calc_ms = (time.monotonic() - t0) * 1000
        # ждём почти конца тика, чтобы получить свежее состояние следующего
        time.sleep(max(0.0, remain - (time.monotonic() - t0) - 0.05))
        res, new_state = api.move(cmds)
        rec.tick(kind="tick", turn=state.turn, points=state.points, calc_ms=round(calc_ms, 1),
                 api_ms=round(res.elapsed_ms, 1), status=res.status, error=res.error or err,
                 commands={k: list(v) for k, v in cmds.items()},
                 alive=sum(s.alive for s in state.snakes),
                 server_errors=(res.data or {}).get("errors") if isinstance(res.data, dict) else None)
        if new_state is None:
            time.sleep(0.5)
            res, new_state = api.move({})
            if new_state is None:
                continue
        if new_state.turn != state.turn and n % 20 == 0:
            print(f"turn={new_state.turn} points={new_state.points} calc={calc_ms:.0f}ms")
        state = new_state
    rec.close()


if __name__ == "__main__":
    main()
