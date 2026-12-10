"""Сводка по запускам в runs/: стратегия, прирост очков за тик, ошибки, время расчёта.

    python -m bench.report [--game snake3d]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np


def summarize(run_dir: Path) -> dict | None:
    meta_p, ticks_p = run_dir / "meta.json", run_dir / "ticks.jsonl"
    if not meta_p.exists() or not ticks_p.exists():
        return None
    meta = json.loads(meta_p.read_text())
    ticks = [json.loads(l) for l in ticks_p.read_text().splitlines() if l.strip()]
    ticks = [t for t in ticks if t.get("kind") == "tick"]
    if len(ticks) < 2:
        return None
    pts = [t.get("points") or 0 for t in ticks]
    calc = np.array([t.get("calc_ms", 0) for t in ticks])
    return {
        "run": run_dir.name, "game": meta["game"], "strategy": meta["strategy"],
        "sha": meta["git_sha"], "ticks": len(ticks),
        "points_per_tick": round((pts[-1] - pts[0]) / max(1, len(ticks) - 1), 3),
        "errors": sum(1 for t in ticks if t.get("error")),
        "calc_p95_ms": round(float(np.percentile(calc, 95)), 1),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game")
    ap.add_argument("--root", default="runs")
    args = ap.parse_args()
    rows = [r for d in sorted(Path(args.root).glob("*")) if (r := summarize(d))]
    if args.game:
        rows = [r for r in rows if r["game"] == args.game]
    if not rows:
        print("нет запусков")
        return
    cols = list(rows[0])
    print("| " + " | ".join(cols) + " |")
    print("|" + "---|" * len(cols))
    for r in rows:
        print("| " + " | ".join(str(r[c]) for c in cols) + " |")
    by = {}
    for r in rows:
        by.setdefault(r["strategy"], []).append(r["points_per_tick"])
    print("\nСредние очки за тик по стратегиям:")
    for s, v in sorted(by.items(), key=lambda x: -np.mean(x[1])):
        print(f"  {s}: {np.mean(v):.3f} (запусков: {len(v)})")


if __name__ == "__main__":
    main()
