"""Fetch DraftKings Showdown salaries for one game from FullTime Fantasy's free page.

FullTime Fantasy republishes DK salaries (with DK player IDs) on a free page:
  https://fftoolbox.fulltimefantasy.com/football/draftkings-fulltimefantasy-scores.php
The page embeds the slate's player list as JSON, so this reads that one page
once per run (two small requests: list the slates, then open the Showdown one).
Their robots.txt allows it; they publish no terms of use that we could find.

Output: data/auto/<game>.csv in DraftKings' own export layout (FLEX rows plus
CPT rows at 1.5x), which build_slate.py reads when no manual DKSalaries*.csv in data/
exists. A manual export always wins, because it is DK's full player pool; this
source lists only the ~20 fantasy-relevant players for each game.

Never fails the build: on any problem it prints why and exits 0 without writing.

  python fetch_salaries.py --game 2026_14_PIT_JAX
  python fetch_salaries.py --game 2026_14_PIT_JAX --html saved_page.html   # offline test
"""
from __future__ import annotations

import argparse
import csv
import html as htmllib
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
URL = "https://fftoolbox.fulltimefantasy.com/football/draftkings-fulltimefantasy-scores.php"
UA = "phelan-fantasy-showdown-helper/1.0 (personal, hourly at most)"

# nflverse team codes -> the codes FullTime / DraftKings use
TEAM_FIX = {"JAC": "JAX", "LA": "LAR", "WSH": "WAS", "LV": "LV"}


def dk_team(t: str) -> str:
    t = t.upper()
    return TEAM_FIX.get(t, t)


def game_teams(game_id: str) -> tuple[str, str]:
    # nflverse ids look like 2026_14_PIT_JAX (away_home)
    parts = game_id.split("_")
    if len(parts) < 4:
        raise ValueError(f"not an nflverse game id: {game_id}")
    return dk_team(parts[2]), dk_team(parts[3])


def fetch(data: dict | None = None) -> str:
    body = urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(URL, data=body, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def slates(page: str) -> list[tuple[str, str, bool]]:
    """(value, label, selected) for each option of the DraftKings slate picker."""
    m = re.search(r"<select[^>]*id=['\"]dk-slate['\"][^>]*>(.*?)</select>", page, re.S | re.I)
    if not m:
        return []
    out = []
    for om in re.finditer(r"<option([^>]*)>(.*?)</option>", m.group(1), re.S | re.I):
        attrs, label = om.group(1), htmllib.unescape(re.sub(r"<[^>]+>", "", om.group(2))).strip()
        v = re.search(r"value=['\"]([^'\"]*)['\"]", attrs)
        if v and v.group(1):
            out.append((v.group(1), label, bool(re.search(r"\bselected\b", attrs, re.I))))
    return out


def find_showdown(options, away: str, home: str):
    want = f"{away} @ {home}"
    for value, label, selected in options:
        if label.lower().startswith("showdown") and want in label.upper():
            return value, label, selected
    return None


def players(page: str) -> dict | None:
    m = re.search(r"<script[^>]*class=['\"]ask-max-data['\"][^>]*>(.*?)</script>", page, re.S | re.I)
    if not m:
        return None
    return json.loads(m.group(1))


def to_dk_rows(data: dict, away: str, home: str) -> list[dict]:
    rows = []
    for p in data.get("players", []):
        team = dk_team(p["team"])
        pos = "DST" if p["pos"].upper() in ("DEF", "DST") else p["pos"].upper()
        name = p["name"].strip()
        pid = str(p.get("dkId") or p.get("id"))
        sal = int(p["salary"])
        info = f"{away}@{home}"
        for rp, s in (("CPT", int(round(sal * 1.5))), ("FLEX", sal)):
            rows.append({
                "Position": pos, "Name + ID": f"{name} ({pid})", "Name": name, "ID": pid,
                "Roster Position": rp, "Salary": s, "Game Info": info, "TeamAbbrev": team,
                "AvgPointsPerGame": "",
            })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", required=True, help="nflverse game id, e.g. 2026_14_PIT_JAX")
    ap.add_argument("--out", help="default data/auto/<game>.csv")
    ap.add_argument("--html", help="read a saved page instead of fetching (for tests)")
    args = ap.parse_args()

    try:
        away, home = game_teams(args.game)
        if args.html:
            page = Path(args.html).read_text(encoding="utf-8")
        else:
            page = fetch({"platform": "dk", "view": "players"})
        hit = find_showdown(slates(page), away, home)
        if not hit:
            print(f"fetch_salaries: no DraftKings Showdown slate for {away} @ {home} posted yet; skipping.")
            return 0
        value, label, selected = hit
        if not selected and not args.html:
            page = fetch({"platform": "dk", "view": "players", "dgi": value})
        data = players(page)
        if not data or not data.get("single") or not data.get("players"):
            print(f"fetch_salaries: found '{label}' but no Showdown player list on the page; skipping.")
            return 0
        teams = {dk_team(p["team"]) for p in data["players"]}
        if teams != {away, home}:
            print(f"fetch_salaries: player list is for {sorted(teams)}, not {away} @ {home}; skipping.")
            return 0
        rows = to_dk_rows(data, away, home)
    except Exception as e:  # never break the hourly build over this
        print(f"fetch_salaries: could not read FullTime Fantasy ({type(e).__name__}: {e}); skipping.")
        return 0

    out = Path(args.out or HERE / "data" / "auto" / f"{args.game}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"fetch_salaries: wrote {len(rows) // 2} players ({label}) to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
