#!/usr/bin/env python3
"""
The "Winners' pattern" lineup: rules learned only from the real winning lineups logged in
practice/<game>/lineups.csv (labels containing "winner" or "leader"), then one lineup per game
built to follow them.

A rule switches on when at least RULE_SHARE of the logged winners share it, and only once there
are MIN_WINNERS of them. Every rebuild re-derives the rules, so new winners change them with no
code change. Inside the rules, the lineup takes the highest total projection under the $50k cap.

  python winners_pattern.py                      # print the current rules
  python winners_pattern.py --lineup <game id>   # print this game's pattern lineup

grade_game.py --freeze writes this lineup into practice/<game>/lineups.csv as its own entry,
so it gets graded next to the model's picks. build_page.py puts the rules on each game page,
where the page builds the same lineup (respecting "Mark out" and typed-in prices).
"""
import itertools
import sys
from collections import Counter
from pathlib import Path

import lineup_tags as lt

HERE = Path(__file__).resolve().parent
PRACTICE = HERE.parent / "practice"
CAP, MULT = 50000, 1.5
RULE_SHARE = 0.6
MIN_WINNERS = 3
LABEL = "Winners' pattern"
POS_NAME = {"QB": "quarterback", "RB": "running back", "WR": "wide receiver", "TE": "tight end",
            "K": "kicker", "DST": "defense"}


def derive(exclude_game=None):
    """Tally the logged winners. exclude_game leaves one game out (so it can't grade itself)."""
    tags, games = [], set()
    for gdir in sorted(PRACTICE.glob("*/")):
        if gdir.name == exclude_game:
            continue
        ws = lt.winners(gdir)
        if not ws:
            continue
        g = lt.load_game(gdir)
        for r in ws:
            tags.append(lt.tag(r["cpt"], [r[f"flex{i}"] for i in range(1, 6)], g))
            games.add(gdir.name)
    n = len(tags)
    out = dict(n=n, games=len(games), share=RULE_SHARE, rules=[])
    if n < MIN_WINNERS:
        return out
    pos, k = Counter(t["cpt_pos"] for t in tags).most_common(1)[0]
    fav = [t["cpt_favorite"] for t in tags if t["cpt_favorite"] is not None]
    checks = [
        ("cpt_pos", pos, k, n, f"{POS_NAME.get(pos, pos).capitalize()} as Captain"),
        ("cpt_fav", True, sum(fav), len(fav), "Captain from the favored team"),
        ("has_k", True, sum(t["has_k"] for t in tags), n, "Includes a kicker"),
        ("has_dst", True, sum(t["has_dst"] for t in tags), n, "Includes a defense"),
    ]
    for key, val, hit, of, text in checks:
        if of and hit / of >= RULE_SHARE:
            out["rules"].append(dict(key=key, value=val, hit=hit, of=of, text=text))
    return out


def build_lineup(players, pattern, fav):
    """players: dicts with n, t, pos, proj, sal (flex salary). Returns (cpt, [flex]) or None."""
    rules = {r["key"]: r["value"] for r in pattern.get("rules", [])}
    pool = sorted([p for p in players if p["proj"] >= 1 and p["sal"]], key=lambda p: -p["proj"])[:22]
    caps = [p for p in pool if p["pos"] not in ("K", "DST")
            and ("cpt_pos" not in rules or p["pos"] == rules["cpt_pos"])
            and ("cpt_fav" not in rules or p["t"] == fav)]
    need = [x for x, key in (("K", "has_k"), ("DST", "has_dst")) if key in rules]
    best, best_v = None, -1
    for c in caps:
        rest = [p for p in pool if p is not c]
        for fl in itertools.combinations(rest, 5):
            sal = c["sal"] * MULT + sum(p["sal"] for p in fl)
            if sal > CAP:
                continue
            pos = {p["pos"] for p in fl}
            if any(x not in pos for x in need) or len({c["t"], *(p["t"] for p in fl)}) < 2:
                continue
            v = c["proj"] * MULT + sum(p["proj"] for p in fl)
            if v > best_v:
                best, best_v = (c, list(fl)), v
    return best


def players_from_csv(df):
    """Pipeline players CSV -> optimizer input; real DK prices only, Out players dropped."""
    out = []
    for r in df.itertuples():
        if str(r.inj_status).lower() == "out" or r.dk_salary_flex != r.dk_salary_flex:
            continue
        out.append(dict(n=r.player, t=r.team, pos=r.pos, proj=float(r.proj_used or 0), sal=float(r.dk_salary_flex)))
    return out


def favorite(df):
    h = df[df.is_home == 1].iloc[0]
    return h.team if h.team_implied_total >= h.opp_implied_total else h.opp


def main():
    pat = derive()
    print(f"{pat['n']} winning lineups from {pat['games']} games")
    for r in pat["rules"]:
        print(f"  rule: {r['text']} ({r['hit']} of {r['of']})")
    if len(sys.argv) == 3 and sys.argv[1] == "--lineup":
        import pandas as pd
        df = pd.read_csv(HERE / "output" / f"{sys.argv[2]}_players.csv")
        L = build_lineup(players_from_csv(df), pat, favorite(df))
        print("no lineup fits" if not L else f"CPT {L[0]['n']} + " + ", ".join(p["n"] for p in L[1]))


if __name__ == "__main__":
    main()
