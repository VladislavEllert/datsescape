"""Лидерборд раундов DatsEscape из JSON, которым питается gamethon.datsteam.dev/datsescape/stats.

    python -m bench.leaderboard [--final] [--round dats-escape-test-1] [--top 15] [--team <имя>]

Токен не нужен. В counters: points (очки раунда), coinsEvacuated, miceEvacuated, kills,
deaths, ballDeaths, trapHits, distanceTraveled, bestRingLaps.
"""
from __future__ import annotations

import argparse
import json

import requests

GAME_ID = "73f9990d-51b7-0293-c3e0-6878350166bf"
HOSTS = {"test": "https://games-test.datsteam.dev", "final": "https://games.datsteam.dev"}


def fetch(mode: str = "test") -> dict:
    r = requests.get(f"{HOSTS[mode]}/stats/{GAME_ID}", headers={"Accept": "application/json"}, timeout=10)
    r.raise_for_status()
    return r.json().get("realms", {})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--round", help="имя раунда; по умолчанию последний")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--team", help="подсветить свою команду")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    realms = fetch("final" if args.final else "test")
    if not realms:
        print("раундов нет")
        return
    name = args.round or max(realms, key=lambda k: realms[k].get("startedAt") or "")
    players = realms[name]["players"]
    players.sort(key=lambda p: (-p["counters"].get("points", 0), -p["counters"].get("kills", 0),
                                p["counters"].get("deaths", 0)))
    if args.json:
        print(json.dumps({"round": name, "players": players}, ensure_ascii=False))
        return
    print(f"{name}: команд {len(players)}, раунды: {', '.join(sorted(realms))}")
    keys = ["points", "coinsEvacuated", "miceEvacuated", "kills", "deaths", "ballDeaths", "trapHits",
            "distanceTraveled"]
    print("| # | команда | " + " | ".join(keys) + " |")
    print("|" + "---|" * (len(keys) + 2))
    for i, p in enumerate(players, 1):
        if i <= args.top or (args.team and p["player"] == args.team):
            c = p["counters"]
            print(f"| {i} | {p['player']} | " + " | ".join(str(c.get(k, 0)) for k in keys) + " |")


if __name__ == "__main__":
    main()
