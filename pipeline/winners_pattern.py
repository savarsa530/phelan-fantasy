#!/usr/bin/env python3
"""
The "Winners' pattern" lineup: rules from what top lineups had in common, starting from a study of
163 DraftKings Showdown games and updated with the real winning lineups we log in
practice/<game>/lineups.csv (labels containing "winner" or "leader"; a DK contest-standings export
adds them automatically). Then one lineup per game built to follow them.

Each of our games counts once; the study counts like STUDY_WEIGHT of our games, so our own logs take
over as they grow. A rule switches on when the blended share reaches RULE_SHARE. Every rebuild
re-derives the rules. Inside the rules, the lineup takes the highest total projection under the cap.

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
STUDY_GAMES = 163   # FTA study of DK Showdown slates (lineup_tags.PRIORS)
STUDY_WEIGHT = 10   # the study counts like this many of our own logged games
LABEL = "Winners' pattern"
POS_NAME = {"QB": "quarterback", "RB": "running back", "WR": "wide receiver", "TE": "tight end",
            "K": "kicker", "DST": "defense"}


def derive(exclude_game=None):
    """Blend the 163-slate study with our own logged winners. exclude_game leaves one game out (so it
    can't grade itself).

    Each of our games counts once (its logged winners are averaged into one vote, since a contest's
    top 5 lineups are near copies of each other). The study counts like STUDY_WEIGHT of our games, so
    it sets the rules at first and our own games take over as they pile up. A rule switches on when
    the blended share reaches RULE_SHARE."""
    per_game, n = [], 0
    for gdir in sorted(PRACTICE.glob("*/")):
        if gdir.name == exclude_game:
            continue
        ws = lt.winners(gdir)
        if not ws:
            continue
        g = lt.load_game(gdir)
        tags = [lt.tag(r["cpt"], [r[f"flex{i}"] for i in range(1, 6)], g) for r in ws]
        n += len(tags)
        fav = [t["cpt_favorite"] for t in tags if t["cpt_favorite"] is not None]
        per_game.append(dict(
            pos=Counter(t["cpt_pos"] for t in tags), k=len(tags),
            cpt_fav=(sum(fav) / len(fav)) if fav else None,
            has_k=sum(t["has_k"] for t in tags) / len(tags),
            has_dst=sum(t["has_dst"] for t in tags) / len(tags)))
    G, W, P = len(per_game), STUDY_WEIGHT, lt.PRIORS

    def blend(prior_pct, shares):
        shares = [x for x in shares if x is not None]
        return (W * prior_pct / 100 + sum(shares)) / (W + len(shares)), sum(x >= 0.5 for x in shares), len(shares)

    out = dict(n=n, games=G, study_games=STUDY_GAMES, study_weight=W, share=RULE_SHARE, rules=[], checked=[])
    pos_share = {pos: blend(pct, [gm["pos"].get(pos, 0) / gm["k"] for gm in per_game])
                 for pos, pct in P["cpt_pos"].items()}
    pos = max(pos_share, key=lambda x: pos_share[x][0])
    checks = [
        ("cpt_pos", pos, pos_share[pos], P["cpt_pos"][pos], f"{POS_NAME.get(pos, pos).capitalize()} as Captain"),
        ("cpt_fav", True, blend(P["cpt_favorite"], [gm["cpt_fav"] for gm in per_game]), P["cpt_favorite"],
         "Captain from the favored team"),
        ("has_k", True, blend(P["has_k"], [gm["has_k"] for gm in per_game]), P["has_k"], "Includes a kicker"),
        ("has_dst", True, blend(P["has_dst"], [gm["has_dst"] for gm in per_game]), P["has_dst"], "Includes a defense"),
    ]
    for key, val, (share, hit, of), study, text in checks:
        r = dict(key=key, value=val, share=round(share, 3), study=round(study), hit=hit, of=of, text=text)
        out["checked"].append(r)
        if share >= RULE_SHARE:
            out["rules"].append(r)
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
    print(f"Study of {pat['study_games']} games (weighted like {pat['study_weight']} of ours) + "
          f"{pat['n']} winning lineups from {pat['games']} of our games")
    for r in pat["checked"]:
        print(f"  {'RULE' if r in pat['rules'] else 'not yet'}: {r['text']}: {r['share']:.0%} blended "
              f"(study {r['study']}%, ours {r['hit']} of {r['of']} games)")
    if len(sys.argv) == 3 and sys.argv[1] == "--lineup":
        import pandas as pd
        df = pd.read_csv(HERE / "output" / f"{sys.argv[2]}_players.csv")
        L = build_lineup(players_from_csv(df), pat, favorite(df))
        print("no lineup fits" if not L else f"CPT {L[0]['n']} + " + ", ".join(p["n"] for p in L[1]))


if __name__ == "__main__":
    main()
