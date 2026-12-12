"""Сводка одного прогона DatsEscape по runs/<run>/ticks.jsonl(.gz).

    python -m bench.round_summary [runs/<run>] [--team "<имя команды>"]

Без аргумента берёт последний прогон datsescape. Счёта в API нет, поэтому официальные
цифры берём из bench.leaderboard (если передан --team), а здесь — то, что видно в логах.
"""
from __future__ import annotations

import argparse
import collections
import gzip
import json
from pathlib import Path


def load(run: Path) -> tuple[dict, list[dict]]:
    meta = json.loads((run / "meta.json").read_text())
    p = run / "ticks.jsonl"
    lines = p.read_text().splitlines() if p.exists() else gzip.open(run / "ticks.jsonl.gz", "rt").read().splitlines()
    return meta, [json.loads(l) for l in lines if l.strip()]


def summarize(run: Path) -> dict:
    meta, rows = load(run)
    ticks = [t for t in rows if t.get("kind") == "tick"]
    reasons, actions = collections.Counter(), collections.Counter()
    steps = dashes = deaths = evac = 0
    trap = collections.Counter()
    coins_seen, max_carried, prev_ids, prev_round = set(), 0, {}, None
    for t in ticks:
        a = t["arena"]
        for mv in a.get("moves") or []:
            reasons[mv.get("reason") or "ok"] += 1
            actions[mv.get("action")] += 1
            steps += int(mv.get("steps") or 0)
            if mv.get("alive") is False:
                deaths += 1
        for ev in a.get("trapEvents") or []:
            trap[ev.get("type")] += 1
        if t.get("round") != prev_round:
            prev_ids, prev_round = {}, t.get("round")
        ids = {m["id"]: m for m in a.get("mice") or []}
        moves = {mv.get("mouseId"): mv for mv in a.get("moves") or []}
        for mid in prev_ids:
            mv = moves.get(mid, {})
            if mid not in ids and mv.get("alive", True) and mv.get("reason") not in ("dead", "recalled"):
                evac += 1
        prev_ids = ids
        coins_seen |= {tuple(c[:2]) for c in a.get("coins") or []}
        max_carried = max(max_carried, sum((m.get("pocket") or {}).get("coins", 0) for m in ids.values()))
        dashes += sum(1 for c in t.get("commands") or [] if "target" in c)
    return {
        "run": run.name, "strategy": meta.get("strategy"), "sha": meta.get("git_sha"),
        "rounds": sorted({t.get("round") for t in ticks}), "turns": len(ticks),
        "first_turn": ticks[0]["turn"] if ticks else None, "last_turn": ticks[-1]["turn"] if ticks else None,
        "rejected_moves": sum(1 for t in ticks if t.get("error")),
        "steps": steps, "move_reasons": dict(reasons), "actions": dict(actions),
        "deaths": deaths, "trap_events": dict(trap), "evacuated_mice_guess": evac,
        "dash_commands": dashes, "coin_cells_seen": len(coins_seen), "max_coins_carried": max_carried,
        "calc_ms_max": max((t.get("calc_ms") or 0 for t in ticks), default=0),
        "calc_cpu_ms_max": max((t["calc_cpu_ms"] for t in ticks if "calc_cpu_ms" in t), default=None),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run", nargs="?")
    ap.add_argument("--team")
    args = ap.parse_args()
    run = Path(args.run) if args.run else sorted(Path("runs").glob("*datsescape*"))[-1]
    print(json.dumps(summarize(run), ensure_ascii=False, indent=1))
    if args.team:
        from bench.leaderboard import fetch
        for name, realm in fetch("test").items():
            for i, p in enumerate(sorted(realm["players"], key=lambda p: -p["counters"].get("points", 0)), 1):
                if p["player"] == args.team:
                    print(f"{name}: место {i}/{len(realm['players'])} {p['counters']}")


if __name__ == "__main__":
    main()
