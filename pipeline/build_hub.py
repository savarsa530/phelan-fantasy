#!/usr/bin/env python3
"""
Build the home page (../index.html): the list of games, each linking to its pick page.

Usage:  python build_hub.py
        python build_hub.py --started <game>   exit 0 if that game has kicked off (used by the
                                               hourly rebuild to leave finished games alone)
Reads   games.txt (one game id per line) and ../games/<game>.json (from build_page.py).
        Also builds the scoreboard at the top of the page from every graded contest:
        ../practice/<game>/field.json (written by contest_standings.py from DK's final standings)
        and ../practice/money.csv (entry fees and winnings, typed in by hand).
A game listed in games.txt without a built page yet is skipped with a note.
"""
import csv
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


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def series_of(lu):
    """Which line on the chart a graded lineup belongs to, or None to leave it off.
    The model (top projection and the page's three suggested lineups) and the winners' pattern test are machine picks; people are listed by first name,
    and only the lineup they actually entered (DK found it in the standings) counts."""
    g, label = lu.get("group", ""), lu.get("label", "")
    if g == "Model":
        return "Model"
    if g.startswith("Winners"):
        return "Winners' pattern"
    if g == "Model suggestion":   # "Suggested lineup N (...)": the game page's model pick N of 3
        n = label.split()[2] if len(label.split()) > 2 else ""
        return f"Pick {n}" if n in ("1", "2", "3") else None
    if g == "Human pick" and lu.get("entered_rank") is not None:
        return label.split()[0].split("(")[0].strip() or None
    return None


def record():
    """Everything the scoreboard needs, oldest contest first."""
    root = ROOT / "practice"
    money = {}
    mp = root / "money.csv"
    if mp.exists():
        with mp.open(newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("game_id") and r.get("player"):
                    money.setdefault(r["game_id"], []).append(dict(
                        player=r["player"].strip(), fee=_f(r.get("entry_fee")), won=_f(r.get("won")),
                        contest=(r.get("contest_id") or "").strip()))
    contests = []
    for fj in sorted(root.glob("*/field.json")):
        gid = fj.parent.name
        d = json.loads(fj.read_text())
        win = _f(d.get("winning_score"))
        if not win:
            continue
        parts = gid.split("_")
        lines = {}
        for lu in d.get("lineups", []):
            s = series_of(lu)
            if not s or s in lines or _f(lu.get("points")) is None:
                continue
            pts = _f(lu["points"])
            lines[s] = dict(pts=pts, behind=round(win - pts, 2), place=lu.get("place"), top=lu.get("top_pct"))
        kick = None
        gj = ROOT / "games" / f"{gid}.json"
        if gj.exists():
            kick = json.loads(gj.read_text())["game"].get("kickoff")
        final = ""
        sc = root / "scorecard.csv"
        if sc.exists():
            with sc.open(newline="") as fh:
                for r in csv.DictReader(fh):
                    if r.get("game_id") == gid:
                        final = r.get("final", "")
        contests.append(dict(id=gid, week=int(parts[1]), label=f"{parts[2]} @ {parts[3]}", final=final,
                             kickoff=kick, entries=d.get("entries"), win=win, cuts=d.get("score_cuts", {}),
                             winner=d.get("winner", ""), lines=lines, money=money.get(gid, [])))
    contests.sort(key=lambda c: (c["week"], c["kickoff"] or "", c["id"]))
    return contests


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
    hub = dict(games=games, record=record())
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
    hub["built"] = prev["built"] if prev and prev.get("games") == games and prev.get("record") == hub["record"] and prev.get("built") \
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    js = json.dumps(hub, ensure_ascii=False).replace("</", "<\\/")
    html = (HERE / "web" / "hub.html").read_text().replace("/*HUB*/null", js)
    out.write_text(html)
    print(f"Wrote index.html with {len(games)} games")


if __name__ == "__main__":
    main()
