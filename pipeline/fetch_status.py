"""Auto-scratch: pull each team's latest player statuses from ESPN so players who are out drop
off the page without anyone tapping "Mark out".

ESPN's free league injury list (one request covers all 32 teams) holds each team's 25 newest
status changes, time-stamped, and on game day it posts the inactive list within minutes of the
teams (SF @ LAC, 12/17: all 12 inactives, healthy scratches like Brandin Cooks included, 85
minutes before kickoff):
  https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries
The NFL's free nflverse injury file (what build_slate.py already reads) stops at the final
Friday/Saturday report, so it misses game-day downgrades and the 90-minute inactive list.

Stale entries are dropped: an "inactive" counts only if posted within 4 hours of this kickoff
(last week's healthy scratch may play this week), any other status only if posted within the
last 8 days. Anyone whose status is older falls back to the NFL report and DraftKings.

Output: output/<game>_status.json, read by build_slate.py (Out zeroes the projection and gives
the backup his bump) and by the page (the Late news and Inactives steps show what was found).

Never fails the build: on any problem it prints why, keeps the last good file, and exits 0.

  python fetch_status.py --game 2026_16_NE_KC          # fetch now
  python fetch_status.py --due games.txt                # print games inside the pregame window
  python fetch_status.py --game X --json saved.json     # offline test with a saved ESPN list
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
OUT = HERE / "output"
API = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
UA = "phelan-fantasy-showdown-helper/1.0 (personal, a few times an hour on game day)"
ET = ZoneInfo("America/New_York")

# The pregame window: from the "late news" check (3 hours out, with a little slack for GitHub's
# late starts) until kickoff. Inside it the workflow runs every 15 minutes instead of hourly.
WINDOW = timedelta(hours=3, minutes=30)

# ESPN team codes -> nflverse
TEAM_FIX = {"WSH": "WAS", "LAR": "LA", "JAC": "JAX"}
POS_FIX = {"PK": "K"}
# ESPN status -> ours. Out covers game-day inactives, IR, suspension and PUP: none of them play.
OUT_TYPES = {"O", "OUT", "IR", "SUSP", "SSPD", "PUP", "PUP-R", "PUP-P", "NFI", "NFI-R", "INA", "INACTIVE"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def kickoff(game):
    """Kickoff from the last build (output/<game>_players.csv), as an aware datetime, or None."""
    p = OUT / f"{game}_players.csv"
    if not p.exists():
        return None
    import csv
    with open(p, newline="") as fh:
        row = next(csv.DictReader(fh), None)
    if not row or not row.get("kickoff_et"):
        return None
    return datetime.fromisoformat(row["kickoff_et"]).replace(tzinfo=ET)


def in_window(game, now=None):
    k = kickoff(game)
    now = now or datetime.now(timezone.utc)
    return bool(k) and k - WINDOW <= now < k


def status_of(i):
    t = (i.get("type") or {}).get("abbreviation", "").upper()
    f = ((i.get("details") or {}).get("fantasyStatus") or {}).get("abbreviation", "").upper()
    s = str(i.get("status", "")).lower()
    if t in OUT_TYPES or f in OUT_TYPES or s in ("out", "injured reserve", "suspension", "inactive"):
        return "Out"
    if t == "D" or f == "DOUBTFUL" or s == "doubtful":
        return "Doubtful"
    if t == "Q" or f == "QUESTIONABLE" or s == "questionable":
        return "Questionable"
    return None


def parse(data, teams, kick):
    """This game's players from ESPN's league list, minus stale entries (see the top note)."""
    rows = []
    for team in data.get("injuries", []):
        for i in team.get("injuries", []):
            a = i.get("athlete") or {}
            code = (a.get("team") or {}).get("abbreviation", "")
            code = TEAM_FIX.get(code, code)
            st = status_of(i)
            if code not in teams or not st or not a.get("displayName"):
                continue
            d = i.get("details") or {}
            fant = (d.get("fantasyStatus") or {}).get("abbreviation", "").upper()
            when = i.get("date", "")
            try:
                t = datetime.fromisoformat(when.replace("Z", "+00:00"))
            except ValueError:
                t = None
            if kick and t:
                if fant == "INACTIVE" and t < kick - timedelta(hours=4):
                    continue   # an earlier game's inactive list
                if t < kick - timedelta(days=8) or t >= kick:
                    continue   # too old, or posted after kickoff (only in offline replays)
            why = d.get("type") or d.get("detail") or ""
            rows.append(dict(name=a["displayName"], team=code,
                             pos=(lambda x: POS_FIX.get(x, x))((a.get("position") or {}).get("abbreviation", "")),
                             status=st, espn="Inactive" if fant == "INACTIVE" else
                             (d.get("fantasyStatus") or {}).get("displayDescription", "") or i.get("status", ""),
                             detail=why if why and why != "Not Specified" else "",
                             updated=when))
    rows.sort(key=lambda r: (r["team"], r["name"]))
    return rows


def fetch(game, saved=None, cache={}):
    path = OUT / f"{game}_status.json"
    _, _, away, home = game.split("_")
    kick = kickoff(game)
    now = datetime.now(timezone.utc)
    if not saved and kick and now >= kick:
        print(f"{game}: kicked off; keeping the last status check")
        return 0
    try:
        if saved:
            data = json.loads(Path(saved).read_text())
        else:
            data = cache.get("espn") or get(f"{API}/injuries")
            cache["espn"] = data
    except Exception as e:  # network, JSON, layout change: keep the last good file
        print(f"{game}: ESPN status check failed ({e}); keeping the last one")
        return 0
    if not data.get("injuries"):
        print(f"{game}: ESPN's list came back empty; keeping the last one")
        return 0
    rows = parse(data, {away, home}, kick)
    rec = dict(source="ESPN", checked=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
               in_window=bool(kick and kick - WINDOW <= now < kick), players=rows)
    prev = json.loads(path.read_text()) if path.exists() else {}
    # Outside the pregame window, keep the old check time when nothing changed, so hourly runs
    # don't republish the page just to say "checked again".
    if not rec["in_window"] and prev.get("players") == rows and prev.get("checked"):
        rec["checked"] = prev["checked"]
    OUT.mkdir(exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    outs = [r["name"] for r in rows if r["status"] == "Out" and r["pos"] in ("QB", "RB", "WR", "TE", "K")]
    print(f"{game}: ESPN statuses saved ({len(rows)} listed; out: {', '.join(outs) or 'none'})")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game")
    ap.add_argument("--json", help="offline test: a saved ESPN summary")
    ap.add_argument("--due", metavar="GAMES_TXT", help="print the games inside the pregame window")
    a = ap.parse_args()
    if a.due:
        for line in Path(a.due).read_text().splitlines():
            g = line.split("#")[0].strip()
            if g and in_window(g):
                print(g)
        return 0
    if not a.game:
        ap.error("--game or --due")
    return fetch(a.game, a.json)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # never fail the build
        print(f"fetch_status: {e}")
        sys.exit(0)
