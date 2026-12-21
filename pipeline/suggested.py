#!/usr/bin/env python3
"""
The game page's three suggested lineups ("Model pick 1, 2, 3 of 3"), rebuilt from locked projections so
they can be graded next to the top-projection lineup, the winners' pattern test and people's picks.

Same math as suggest() / optimize() / gpp() in web/template.html: a pool of the 24 highest-ceiling
healthy players, then the highest "tournament value" (Captain ceiling x 1.5 x the captain-rule weight,
plus the FLEX ceilings, +2 per QB-teammate pass catcher, -4 per DST facing a QB) under the $50k cap.
  1  Go for first place            best Captain from the favored team
  2  Same bet, different star      next best favored-team Captain
  3  Win if the underdog surprises underdog Captain (Ride the big favorite when the spread is over 7)
What the page can do and this can't: someone's own "Mark out" taps and typed-in prices.
Players the injury report or the ESPN check listed Out at lock are left out, as on the page.

  python suggested.py <game id>     # print the three lineups from practice/<game>/projections_frozen.csv
grade_game.py writes them into practice/<game>/lineups.csv (labels "Suggested lineup N ...") at lock,
and --backfill-suggested adds them to games that were locked before this existed.
"""
import json
import math
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
PRACTICE = HERE.parent / "practice"
CAP, MULT = 50000, 1.5
LABEL = "Suggested lineup"
TITLES = {1: "Go for first place", 2: "Same bet, different star", 3: "Win if the underdog surprises",
          "fav3": "Ride the big favorite"}


def _num(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def settings():
    p = HERE / "settings.json"
    return json.loads(p.read_text()) if p.exists() else {}


def ceil_of(proj, best, pos, S):
    c = S.get("ceiling", {})
    k = (c.get("scale", {}).get(pos, 1)) if c.get("on") else 1
    best = proj if best is None else best
    # JS Math.round rounds .5 up; keep the same tie-break
    return math.floor(max(proj * 1.5, (proj + best) / 2) * k * 10 + 0.5) / 10


def placeholder(season, pos):
    if pos in ("K", "DST"):
        return 4000
    v = 1500 + 480 * (season or 0)
    return min(11800, max(200, math.floor(v / 200 + 0.5) * 200))


def players(df, S):
    """Projections CSV -> the page's player list (same filters as build_page.py and setup())."""
    keep = df[(df.proj_used >= 0.5) | (df.inj_status == "Out")]
    out = []
    for r in keep.itertuples():
        proj = _num(r.proj_used) or 0
        dk = _num(r.dk_salary_flex)
        est = not (dk and dk > 0)
        sal = placeholder(_num(r.dk_pts_season_avg), r.pos) if est else dk
        out.append(dict(n=r.player, t=r.team, pos=r.pos, proj=proj, sal=sal, est=est,
                        ceil=ceil_of(proj, _num(r.dk_pts_lN_max), r.pos, S),
                        out=str(r.inj_status).lower().startswith("out")))
    return out


def game_info(df):
    h = df[df.is_home == 1].iloc[0]
    return dict(home=h.team, away=h.opp, homeImp=_num(h.team_implied_total), awayImp=_num(h.opp_implied_total),
                spread=_num(h.spread), total=_num(h.total))


def _cap_weight(p, G, S):
    c = S.get("captain_rules", {})
    t = G["total"]
    band = "mid" if not c.get("on") or t is None else "low" if t <= c["low_total"] else "high" if t >= c["high_total"] else "mid"
    return c.get("weights", {}).get(band, {}).get(p["pos"], 1)


def _gpp(c, fl, G, S):
    allp = [c, *fl]
    v = c["ceil"] * MULT * _cap_weight(c, G, S) + sum(p["ceil"] for p in fl)
    for q in allp:
        if q["pos"] == "QB":
            v += 2 * sum(1 for r in allp if r is not q and r["t"] == q["t"] and r["pos"] in ("WR", "TE"))
    for d in allp:
        if d["pos"] == "DST":
            v -= 4 * sum(1 for o in allp if o["t"] != d["t"] and o["pos"] == "QB")
    return v


def optimize(pool, caps, G, S):
    """Same loop order and strict '>' as the page, so ties break the same way."""
    best = None
    for c in caps:
        r = [p for p in pool if p is not c]
        m, base = len(r), c["sal"] * MULT
        for a in range(m):
            for b in range(a + 1, m):
                for d in range(b + 1, m):
                    s3 = base + r[a]["sal"] + r[b]["sal"] + r[d]["sal"]
                    if s3 > CAP:
                        continue
                    for e in range(d + 1, m):
                        s4 = s3 + r[e]["sal"]
                        if s4 > CAP:
                            continue
                        for g in range(e + 1, m):
                            sal = s4 + r[g]["sal"]
                            if sal > CAP:
                                continue
                            fl = [r[a], r[b], r[d], r[e], r[g]]
                            if len({c["t"], *(p["t"] for p in fl)}) < 2:
                                continue
                            v = _gpp(c, fl, G, S)
                            if best is None or v > best["v"]:
                                best = dict(c=c, fl=fl, v=v, sal=sal)
    return best


def suggest(df, S=None):
    """[(number, title, lineup)] exactly as the game page would show them at lock."""
    S = settings() if S is None else S
    P, G = players(df, S), game_info(df)
    posted = any(not p["est"] for p in P)
    pool = sorted([p for p in P if not p["out"] and p["proj"] >= 1 and not (posted and p["est"])],
                  key=lambda p: -p["ceil"])[:24]
    even = G["homeImp"] == G["awayImp"]
    fav = G["home"] if (G["homeImp"] or 0) > (G["awayImp"] or 0) else G["away"]
    dog = G["away"] if fav == G["home"] else G["home"]
    cap_ok = lambda p: p["pos"] not in ("K", "DST")
    used = set()
    fav_caps = lambda: [p for p in pool if (even or p["t"] == fav) and cap_ok(p) and p["n"] not in used]
    out = []
    best = optimize(pool, fav_caps(), G, S) or optimize(pool, pool, G, S)
    if best:
        out.append((1, TITLES[1], best)); used.add(best["c"]["n"])
    alt = optimize(pool, fav_caps(), G, S)
    if alt:
        out.append((2, TITLES[2], alt)); used.add(alt["c"]["n"])
    cr = S.get("captain_rules", {})
    if cr.get("on") and G["spread"] is not None and abs(G["spread"]) > cr.get("big_spread", 99) and not even:
        third = optimize(pool, fav_caps(), G, S)
        if third:
            out.append((3, TITLES["fav3"], third))
    else:
        third = optimize(pool, [p for p in pool if p["t"] == dog and p["n"] not in used and cap_ok(p)], G, S)
        if third:
            out.append((3, TITLES[3], third))
    return out


def rows(df, S=None):
    """lineups.csv rows. The label never says 'winner' or 'leader' (those are read as contest winners)."""
    return [{"label": f"{LABEL} {n} ({title}; model pick {n} of 3)", "cpt": L["c"]["n"],
             **{f"flex{i + 1}": p["n"] for i, p in enumerate(L["fl"])}} for n, title, L in suggest(df, S)]


def lock(game_id, df):
    """Write (or refresh) the three suggested lineups in practice/<game>/lineups.csv."""
    lf = PRACTICE / game_id / "lineups.csv"
    cols = ["label", "cpt"] + [f"flex{i}" for i in range(1, 6)]
    old = pd.read_csv(lf) if lf.exists() else pd.DataFrame(columns=cols)
    old = old[~old.label.astype(str).str.startswith(LABEL)]
    new = rows(df)
    if not new:
        print(f"{game_id}: no suggested lineup fits under the cap")
        return
    pd.concat([old, pd.DataFrame(new)], ignore_index=True).to_csv(lf, index=False)
    for r in new:
        print(f"{game_id}: locked {r['label']}: CPT {r['cpt']}")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    df = pd.read_csv(PRACTICE / sys.argv[1] / "projections_frozen.csv")
    for n, title, L in suggest(df):
        print(f"{n}. {title}: CPT {L['c']['n']} + " + ", ".join(p["n"] for p in L["fl"]) + f"  (${L['sal']:,.0f})")


if __name__ == "__main__":
    main()
