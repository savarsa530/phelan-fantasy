"""
Describe a Showdown lineup in the terms the research uses, so winning lineups can be compared
game after game: captain position and team, team split, kicker/defense use, salary left, and
how many picks were "chalk" (obvious) vs contrarian.

Real ownership is not available for free, so chalk uses a stand-in: a player counts as chalk if
he is in the model's top 6 projected players for the game. If practice/<game>/ownership.csv
exists (player,own_pct from the DraftKings contest results page), real ownership is used instead:
chalk = 20%+ owned, contrarian = under 5%.
"""
import csv
from pathlib import Path

CAP = 50000

# Research priors (report: research/Fantasy edges beyond the stats.md, FTA study of 163 DK
# Showdown slates 2024-26, hindsight-best lineups). Small-sample hints only.
PRIORS = {
    "cpt_pos": {"WR": 33.1, "RB": 28.2, "QB": 20.9, "TE": 9.2, "DST": 5.5, "K": 3.1},
    "cpt_favorite": 64,
    "full_cap": 7.4,
    "median_left": 1400,
    "has_k": 41,
    "has_dst": 31,
}


def _rows(p):
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def load_game(gdir):
    rows = _rows(gdir / "projections_frozen.csv") or _rows(gdir / "projections_backtest.csv")
    by = {r["player"]: r for r in rows}
    spread = {}
    for r in rows:
        s = _num(r.get("spread"))
        if s is not None:
            spread[r["team"]] = s
    ranked = sorted(rows, key=lambda r: _num(r.get("proj_used")) or 0, reverse=True)
    top6 = {r["player"] for r in ranked[:6]}
    own = {r["player"]: _num(r.get("own_pct")) for r in _rows(gdir / "ownership.csv")}
    return dict(by=by, spread=spread, top6=top6, own=own)


def tag(cpt, flex, g):
    by, spread = g["by"], g["spread"]
    names = [cpt, *flex]
    info = [by.get(n, {}) for n in names]
    teams = [i.get("team", "?") for i in info]
    fav = min(spread, key=spread.get) if spread else None  # negative spread = favorite
    sal = [_num(i.get("dk_salary_flex")) for i in info]
    used = None if any(s is None for s in sal) else int(1.5 * sal[0] + sum(sal[1:]))
    pos = [i.get("pos", "?") for i in info]
    if g["own"]:
        own = [g["own"].get(n) for n in names]
        chalk = sum(1 for o in own if o is not None and o >= 20)
        contra = sum(1 for o in own if o is not None and o < 5)
        basis = "real ownership"
    else:
        chalk = sum(1 for n in names if n in g["top6"])
        contra = len(names) - chalk
        basis = "model top 6 (stand-in)"
    split = None
    if fav:
        nf = sum(1 for t in teams if t == fav)
        split = f"{nf}-{6 - nf}"
    return dict(
        cpt_pos=pos[0], cpt_team=teams[0], cpt_favorite=(teams[0] == fav) if fav else None,
        favorite=fav, split_fav_dog=split, has_k="K" in pos, has_dst="DST" in pos,
        k_dst=sum(p in ("K", "DST") for p in pos), salary_used=used,
        salary_left=None if used is None else CAP - used, chalk=chalk, contrarian=contra, chalk_basis=basis,
    )


def winners(gdir):
    """Lineups that won or led the real contest (label says winner/leader)."""
    out = []
    for r in _rows(gdir / "lineups.csv"):
        lab = r["label"].lower()
        if "winner" in lab or "leader" in lab:
            out.append(r)
    return out
