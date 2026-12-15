#!/usr/bin/env python3
"""
Build the home page (../index.html): the list of games, each linking to its pick page.

Usage:  python build_hub.py
        python build_hub.py --started <game>   exit 0 if that game has kicked off (used by the
                                               hourly rebuild to leave finished games alone)
Reads   games.txt (one game id per line) and ../games/<game>.json (from build_page.py).
A game listed in games.txt without a built page yet is skipped with a note.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def game_ids():
    ids = []
    for line in (HERE / "games.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line and line not in ids:
            ids.append(line)
    return ids


def summary(gid):
    path = ROOT / "games" / f"{gid}.json"
    if not path.exists():
        print(f"  {gid}: no games/{gid}.json yet; left off the list")
        return None
    d = json.loads(path.read_text())
    g, ps = d["game"], d.get("players", [])
    return dict(id=gid, week=int(gid.split("_")[1]), away=g["away"], home=g["home"],
                awayName=g["awayName"], homeName=g["homeName"], when=g["when"], kickoff=g.get("kickoff"),
                spread=g.get("spread"), total=g.get("total"),
                priced=sum(1 for p in ps if p.get("dk")) >= 10,
                out=sum(1 for p in ps if str(p.get("inj", "")).lower().startswith("out")),
                outNames=[f'{p["n"]} ({p["t"]} {p["pos"]})' for p in ps if str(p.get("inj", "")).lower().startswith("out")],
                built=d.get("built"))


def started(gid):
    path = ROOT / "games" / f"{gid}.json"
    if not path.exists():
        return False
    k = json.loads(path.read_text())["game"].get("kickoff")
    return bool(k) and datetime.fromisoformat(k) <= datetime.now(timezone.utc)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--started":
        sys.exit(0 if started(sys.argv[2]) else 1)
    games = [s for s in map(summary, game_ids()) if s]
    hub = dict(games=games)
    # Only bump the time when something changed, so hourly reruns don't make empty commits.
    out = ROOT / "index.html"
    prev = None
    if out.exists():
        txt = out.read_text()
        start = txt.find("const HUB = ")
        if start >= 0:
            try:
                prev = json.loads(txt[start + 12: txt.index(";\n", start)])
            except Exception:
                prev = None
    hub["built"] = prev["built"] if prev and prev.get("games") == games and prev.get("built") \
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    js = json.dumps(hub, ensure_ascii=False).replace("</", "<\\/")
    html = (HERE / "web" / "hub.html").read_text().replace("/*HUB*/null", js)
    out.write_text(html)
    print(f"Wrote index.html with {len(games)} games")


if __name__ == "__main__":
    main()
