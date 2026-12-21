#!/usr/bin/env python3
"""
Grade one finished Showdown game: how good were our projections and our lineup?

Practice loop (see practice/README.md):
  1. Before kickoff:  python build_slate.py --game <id>
                      python grade_game.py --freeze <id>      # saves the projections we'd have used
     Optionally write practice/<id>/lineups.csv (label,cpt,flex1..flex5, player names as on the page)
     and practice/<id>/contest.csv (contest,entries,winning_score,cash_line,nicole_score,nicole_place).
  2. After the game (nflverse stats post the next morning):
                      python grade_game.py --grade <id>
     Prints the report, writes practice/<id>/grade.md, and adds a row to practice/scorecard.csv.

Backtest a finished game without a freeze (rebuilds as if before kickoff; uses today's depth chart
and injury table, so it is slightly optimistic):
                      python grade_game.py --backtest <id>
"""
import argparse
import json
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import build_slate as bs
import contest_standings as cs
import suggested as sg
import winners_pattern as wp

HERE = Path(__file__).resolve().parent
PRACTICE = HERE.parent / "practice"
CAP = 50000


def actual_points(game_id, max_age):
    season, week = int(game_id.split("_")[0]), int(game_id.split("_")[1])
    games = bs.load("games", season, max_age)
    g = games[games.game_id == game_id].iloc[0]
    if pd.isna(g.home_score):
        sys.exit(f"{game_id} has no final score in nflverse yet. Try again tomorrow morning.")
    stats = bs.load("stats", season, max_age)
    s = stats[(stats.week == week) & (stats.season_type == "REG") & stats.team.isin([g.home_team, g.away_team])].copy()
    if s.empty:
        sys.exit(f"No player stats for week {week} yet. Try again later (max-age 0 forces a fresh download).")
    s["actual"] = bs.dk_points(s)
    rows = s[["player_id", "player_display_name", "team", "actual"]].rename(
        columns={"player_id": "gsis_id", "player_display_name": "player"})
    score = {g.home_team: g.home_score, g.away_team: g.away_score}
    opp = {g.home_team: g.away_team, g.away_team: g.home_team}
    dw = bs.dst_weeks(s).set_index("team")
    dst = []
    for team in (g.home_team, g.away_team):
        o = opp[team]
        # special-teams TDs are in the returner's player row too; DK credits both him and the DST
        non_pa = float(dw.non_pa.get(team, 0))
        # DK points allowed leave out the opponent's defensive TDs and safeties
        pa = score[o] - float(dw.not_pa.get(o, 0))
        dst.append(dict(gsis_id=f"DST_{team}", player=f"{team} DST", team=team,
                        actual=round(non_pa + bs.pa_points(pa), 2)))
    rows = pd.concat([rows, pd.DataFrame(dst)], ignore_index=True)
    final = f"{g.away_team} {int(g.away_score)} @ {g.home_team} {int(g.home_score)}"
    line = f"spread {g.spread_line:+} (home), total {g.total_line}" if pd.notna(g.total_line) else "no line"
    return rows, final, line, int(g.away_score + g.home_score), g.total_line


def best_lineup(df, pts_col, use_salary):
    """Best CPT + 5 FLEX by pts_col; under the $50k cap if salaries exist. Small brute force."""
    pool = df[df[pts_col].notna()].copy()
    if use_salary:
        pool = pool[pool.dk_salary_flex.notna()]
    pool = pool.sort_values(pts_col, ascending=False).head(18).reset_index(drop=True)
    pts = pool[pts_col].to_numpy()
    sal = pool.dk_salary_flex.fillna(0).to_numpy()
    teams = pool.team.to_numpy()
    best, best_v = None, -1e9
    idx = range(len(pool))
    for c in idx:
        rest = [i for i in idx if i != c]
        for fl in itertools.combinations(rest, 5):
            v = 1.5 * pts[c] + pts[list(fl)].sum()
            if v <= best_v:
                continue
            if use_salary and 1.5 * sal[c] + sal[list(fl)].sum() > CAP:
                continue
            if len(set(teams[[c, *fl]])) < 2:
                continue
            best, best_v = (c, fl), v
    if best is None:
        return None
    c, fl = best
    return dict(cpt=pool.player[c], flex=list(pool.player[list(fl)]), points=round(best_v, 2),
                salary=int(1.5 * sal[c] + sal[list(fl)].sum()) if use_salary else None)


def ceiling_hits(df):
    """How often did players beat their frozen ceiling? A 'big night' ceiling should be beaten about
    15% of the time (settings.json "ceiling"). Frozen files from before the ceil column existed get it
    recomputed with the same formula. Returns (overall rate, {pos: (rate, n)}, players graded)."""
    g = df[(df.proj_used > 0)].copy()
    if not len(g):
        return np.nan, {}, 0
    ceil = g["ceil"] if "ceil" in g and g["ceil"].notna().any() else bs.ceiling(g.proj_used, g.dk_pts_lN_max, g.pos)
    g["hit"] = g.actual > ceil.fillna(g.proj_used * 1.5)
    by = {pos: (round(float(x.hit.mean()), 3), int(len(x))) for pos, x in g.groupby("pos")}
    return round(float(g.hit.mean()), 3), by, int(len(g))


def captain_rules_check(df, hind_best, settings=None):
    """Did the hindsight-best captain fit the research captain rules (settings.json "captain_rules")?
    Returns total_band, the best captain's position and team, and whether each rule matched."""
    cfg = (settings if settings is not None else bs.SETTINGS).get("captain_rules", {})
    lines_ = df.dropna(subset=["total"]) if "total" in df else df.iloc[0:0]
    if not len(lines_) or not hind_best:
        return {}
    total = float(lines_.total.iloc[0])
    band = ("low" if total <= cfg.get("low_total", 42) else "high" if total >= cfg.get("high_total", 49) else "mid")
    imp = lines_.groupby("team").team_implied_total.first()
    fav = imp.idxmax() if imp.nunique() > 1 else None
    spread = abs(float(lines_.spread.iloc[0])) if pd.notna(lines_.spread.iloc[0]) else 0.0
    row = df[df.player == hind_best["cpt"]].iloc[0]
    want = cfg.get("favored_pos", {}).get(band)
    big = spread > cfg.get("big_spread", 7) and fav is not None
    return dict(total_band=band, best_cpt=hind_best["cpt"], best_cpt_pos=row.pos, best_cpt_team=row.team,
                cpt_rule_match=("" if not want else "yes" if row.pos == want else "no"),
                spread_rule_match=("" if not big else "yes" if row.team == fav else "no"),
                favored_pos=want or "", favorite=fav or "", big_spread=bool(big))


def grade(game_id, proj, max_age, note=""):
    act, final, line, total_pts, total_line = actual_points(game_id, max_age)
    df = proj.merge(act[["gsis_id", "actual"]], on="gsis_id", how="left")
    # players added from the DK export have no gsis id: fall back to name + team
    by_name = dict(zip(act.player.map(bs.norm_name) + "|" + act.team, act.actual))
    miss = df.actual.isna()
    df.loc[miss, "actual"] = (df.player[miss].map(bs.norm_name) + "|" + df.team[miss]).map(by_name)
    # players who did not record a stat line scored 0 (inactive or no touches)
    df["actual"] = df.actual.fillna(0)
    graded = df[(df.proj_used > 0) | (df.actual > 0)].copy()
    err = graded.actual - graded.proj_used
    mae = err.abs().mean()
    bias = err.mean()
    rho = graded.proj_used.rank().corr(graded.actual.rank())
    # benchmark: the laziest possible projection (season DK average) - we should beat it
    naive = graded.dk_pts_season_avg.fillna(0)
    naive_mae = (graded.actual - naive).abs().mean()
    naive_rho = naive.rank().corr(graded.actual.rank())
    top_proj = list(graded.sort_values("proj_used", ascending=False).player.head(6))
    top_act = list(graded.sort_values("actual", ascending=False).player.head(6))
    overlap = len(set(top_proj) & set(top_act))
    cpt_pick = top_proj[0]
    cpt_rank = int(graded.actual.rank(ascending=False, method="min")[graded.player == cpt_pick].iloc[0])
    has_sal = df.dk_salary_flex.notna().sum() >= 6
    proj_best = best_lineup(df, "proj_used", has_sal)
    hind_best = best_lineup(df, "actual", has_sal)
    pts_of = dict(zip(df.player, df.actual))

    def lineup_actual(cpt, flex):
        return round(1.5 * pts_of.get(cpt, 0) + sum(pts_of.get(p, 0) for p in flex), 2)

    lines = [f"# Grade: {game_id}", "", f"Final: **{final}** ({total_pts} pts; {line})", ""]
    if note:
        lines += [f"_{note}_", ""]
    lines += [
        "## Projections",
        f"- Players graded: {len(graded)}",
        f"- Average miss (MAE): **{mae:.1f} DK pts** per player; bias {bias:+.1f} "
        f"({'we projected too low' if bias > 0 else 'we projected too high'} on average)",
        f"- Rank agreement (Spearman): **{rho:.2f}** (1.0 = perfect order, 0 = coin flip)",
        f"- Benchmark (plain season average): MAE {naive_mae:.1f}, rank agreement {naive_rho:.2f} "
        f"-> ours is {'better' if mae < naive_mae else 'worse'} on misses, "
        f"{'better' if rho > naive_rho else 'worse'} on order",
        f"- Top-6 overlap: **{overlap} of 6** of our top projected players finished top 6",
        f"- Our top projected player ({cpt_pick}) finished **#{cpt_rank}**",
        "",
        "Biggest misses:",
    ]
    if "proj_events" in graded and graded.proj_events.notna().any():
        # scoring-event model (event_model.py), graded beside the pick model; not used for picks unless
        # settings.json event_model.use_for_picks is on
        ev = graded.proj_events.fillna(0)
        lines.insert(lines.index("Biggest misses:") - 1,
                     f"- Scoring-event model: MAE {(graded.actual - ev).abs().mean():.1f}, rank agreement "
                     f"{ev.rank().corr(graded.actual.rank()):.2f} (compare with the line above)")
    graded["err"] = graded.actual - graded.proj_used
    for _, r in graded.reindex(graded.err.abs().sort_values(ascending=False).index).head(5).iterrows():
        lines.append(f"- {r.player} ({r.team} {r.pos}): projected {r.proj_used:.1f}, scored {r.actual:.1f}")
    # backup bump (settings.json "backup_bump"): how did the fill-ins do against their raised projection?
    fills = graded[graded.fill_for.fillna("").astype(str).ne("")] if "fill_for" in graded else graded.iloc[0:0]
    if len(fills):
        lines += ["", "Fill-ins (projection raised because the starter was ruled out):"]
        for _, r in fills.iterrows():
            lines.append(f"- {r.player} ({r.team} {r.pos}) for {r.fill_for}: projected {r.proj_used:.1f} "
                         f"(+{r.bump_pts:.1f} from the bump), scored {r.actual:.1f}")
    cr = captain_rules_check(df, hind_best)
    if cr:
        lines += ["", "## Captain rules (research, 163 slates)", "",
                  f"- Total band: **{cr['total_band']}**; hindsight-best captain: {cr['best_cpt']} "
                  f"({cr['best_cpt_team']} {cr['best_cpt_pos']})"]
        if cr["cpt_rule_match"]:
            lines.append(f"- Position rule ({cr['favored_pos']} captain in a {cr['total_band']}-total game): "
                         f"**{'matched' if cr['cpt_rule_match'] == 'yes' else 'missed'}**")
        if cr["spread_rule_match"]:
            lines.append(f"- Big-spread rule (captain from {cr['favorite']}): "
                         f"**{'matched' if cr['spread_rule_match'] == 'yes' else 'missed'}**")
    c_rate, c_by, c_n = ceiling_hits(df)
    target = bs.SETTINGS.get("ceiling", {}).get("target_hit_rate", 0.15)
    if c_n:
        lines += ["", "## Ceiling check", "",
                  f"- {c_n} players with a projection beat their ceiling **{c_rate:.0%}** of the time "
                  f"(a 'big night' ceiling should be beaten about {target:.0%})",
                  "- By position: " + ", ".join(f"{pos} {r:.0%} of {n}" for pos, (r, n) in sorted(c_by.items()))]
    lines += ["", "## Lineups", ""]
    lines.append("Salaries: " + ("DK salaries used, $50k cap applied" if has_sal
                                 else "**no DK salaries saved, so cap is ignored** (points-only comparison)"))
    lines.append("")
    rows = []
    if hind_best:
        rows.append(("Hindsight best", hind_best["cpt"], hind_best["flex"], hind_best["points"]))
    if proj_best:
        rows.append(("Top-projection lineup", proj_best["cpt"], proj_best["flex"],
                     lineup_actual(proj_best["cpt"], proj_best["flex"])))
    lf = PRACTICE / game_id / "lineups.csv"
    if lf.exists():
        for _, r in pd.read_csv(lf).iterrows():
            flex = [r[f"flex{i}"] for i in range(1, 6)]
            rows.append((r.label, r.cpt, flex, lineup_actual(r.cpt, flex)))
    best_pts = hind_best["points"] if hind_best else np.nan
    lines.append("| Lineup | Captain | FLEX | Actual pts | % of best |")
    lines.append("|---|---|---|---|---|")
    for label, cpt, flex, p in rows:
        lines.append(f"| {label} | {cpt} | {', '.join(flex)} | {p} | {p / best_pts:.0%} |")
    cf = PRACTICE / game_id / "contest.csv"
    contest = pd.read_csv(cf).iloc[0].to_dict() if cf.exists() else {}
    if contest:
        lines += ["", "## Contest", ""] + [f"- {k}: {v}" for k, v in contest.items()]
    report = "\n".join(lines)

    out = PRACTICE / game_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "grade.md").write_text(report + "\n")
    proj_of = dict(zip(df.player, df.proj_used))
    misses = graded.reindex(graded.err.abs().sort_values(ascending=False).index).head(5)
    (out / "grade.json").write_text(json.dumps(dict(
        game_id=game_id, final=final, line=line, total_pts=total_pts, note=note, salaries=bool(has_sal),
        mae=round(mae, 2), bias=round(bias, 2), spearman=round(rho, 3),
        naive_mae=round(naive_mae, 2), naive_spearman=round(naive_rho, 3),
        top6_overlap=overlap, top_proj=cpt_pick, top_proj_finish=cpt_rank,
        lineups=[dict(label=l, cpt=c, flex=f, points=p, pct=round(p / best_pts, 3) if best_pts else None,
                      players=[dict(name=n, cpt=(i == 0), proj=round(float(proj_of.get(n, 0) or 0), 2),
                                    actual=round(float(pts_of.get(n, 0) or 0), 2))
                               for i, n in enumerate([c, *f])])
                 for l, c, f, p in rows],
        misses=[dict(player=r.player, team=r.team, pos=r.pos, proj=round(r.proj_used, 2), actual=round(r.actual, 2))
                for _, r in misses.iterrows()],
        contest={k: (None if pd.isna(v) else v) for k, v in contest.items()},
        captain_rules=cr,
        ceiling=dict(hit_rate=c_rate if c_n else None, players=c_n, target=target,
                     by_pos={k: dict(hit_rate=r, players=n) for k, (r, n) in c_by.items()}),
        fill_ins=[dict(player=r.player, team=r.team, pos=r.pos, fill_for=r.fill_for, bump=round(r.bump_pts, 2),
                       proj=round(r.proj_used, 2), actual=round(r.actual, 2)) for _, r in fills.iterrows()],
    ), indent=1, default=str) + "\n")
    sc = PRACTICE / "scorecard.csv"
    rec = dict(game_id=game_id, mode="backtest" if note else "live", final=final, total_pts=total_pts,
               total_line=total_line, players=len(graded), mae=round(mae, 2), bias=round(bias, 2),
               spearman=round(rho, 3), naive_mae=round(naive_mae, 2), naive_spearman=round(naive_rho, 3), top6_overlap=overlap, top_proj_finish=cpt_rank,
               top_proj_lineup_pct=round(rows[1][3] / best_pts, 3) if len(rows) > 1 and best_pts else np.nan,
               salaries=has_sal, winning_score=contest.get("winning_score", ""),
               nicole_score=contest.get("nicole_score", ""),
               total_band=cr.get("total_band", ""), best_cpt_pos=cr.get("best_cpt_pos", ""),
               cpt_rule_match=cr.get("cpt_rule_match", ""), spread_rule_match=cr.get("spread_rule_match", ""),
               ceiling_hit_rate=c_rate if c_n else np.nan)
    old = pd.read_csv(sc) if sc.exists() else pd.DataFrame()
    if len(old):
        old = old[~((old.game_id == game_id) & (old["mode"] == rec["mode"]))]
    pd.concat([old, pd.DataFrame([rec])], ignore_index=True).to_csv(sc, index=False)
    # a DK standings export imported earlier (contest_standings.py) adds "Against the real field"
    cs.apply_field(out)
    print(report)


def lock_pattern_lineup(game_id, df):
    """Write the Winners' pattern lineup into lineups.csv at freeze time, as its own graded entry."""
    pat = wp.derive(exclude_game=game_id)
    if not pat["rules"]:
        print("No winners' pattern rule reaches the threshold; nothing to lock.")
        return
    L = wp.build_lineup(wp.players_from_csv(df), pat, wp.favorite(df))
    if not L:
        print("Winners' pattern: no lineup fits the rules under the cap (needs DK salaries).")
        return
    lf = PRACTICE / game_id / "lineups.csv"
    old = pd.read_csv(lf) if lf.exists() else pd.DataFrame(columns=["label", "cpt"] + [f"flex{i}" for i in range(1, 6)])
    old = old[~old.label.astype(str).str.startswith(wp.LABEL)]
    row = {"label": f"{wp.LABEL} (rules from the {pat['study_games']}-game study + {pat['games']} of our games: "
                    + "; ".join(r["text"] for r in pat["rules"]) + ")",
           "cpt": L[0]["n"], **{f"flex{i + 1}": p["n"] for i, p in enumerate(L[1])}}
    pd.concat([old, pd.DataFrame([row])], ignore_index=True).to_csv(lf, index=False)
    print(f"Locked {row['label']}: CPT {row['cpt']}")


def backfill_suggested():
    """Suggested lineups 1-3 for games locked before they were graded (from the same locked projections)."""
    for f in sorted(PRACTICE.glob("*/projections_frozen.csv")):
        gid, lf = f.parent.name, f.parent / "lineups.csv"
        if lf.exists() and pd.read_csv(lf).label.astype(str).str.startswith(sg.LABEL).any():
            continue
        sg.lock(gid, pd.read_csv(f))
        st = sorted(f.parent.glob("contest-standings*"))
        if st and (f.parent / "field.json").exists():
            cs.import_standings(st[-1], gid)


def auto(game_id, max_age):
    """Lock picks shortly before kickoff and grade the next day, so every game is tracked."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    src = bs.OUT / f"{game_id}_players.csv"
    if not src.exists():
        return
    df = pd.read_csv(src)
    kick = datetime.fromisoformat(str(df.kickoff_et.iloc[0])).replace(tzinfo=ZoneInfo("America/New_York"))
    now = datetime.now(ZoneInfo("America/New_York"))
    gdir = PRACTICE / game_id
    frozen = (gdir / "projections_frozen.csv").exists()
    # GitHub sometimes skips an hourly run, so the 90-minute window can be missed (SF @ LAC, 12/17).
    # Pages stop rebuilding at kickoff, so a run up to 10 hours after kickoff still finds the last
    # pre-kickoff projections in output/ and can freeze those.
    # Inside the last 90 minutes the lock is refreshed on every run (every 15 minutes then) until
    # kickoff, so the graded picks include the inactives, which come out right at 90 minutes.
    before = now < kick
    if kick - now <= timedelta(minutes=90) and (before or (not frozen and now - kick < timedelta(hours=10))):
        gdir.mkdir(parents=True, exist_ok=True)
        dst = gdir / "projections_frozen.csv"
        if frozen and dst.read_bytes() == src.read_bytes():
            print(f"auto: {game_id} lock unchanged")
            return
        dst.write_bytes(src.read_bytes())
        mins = int((kick - now).total_seconds() // 60)
        print(f"auto: {'re-' if frozen else ''}froze {game_id} ({mins} min before kickoff)" if before else
              f"auto: froze {game_id} late ({-mins} min after kickoff) from the last pre-kickoff build")
        lock_pattern_lineup(game_id, df)
        sg.lock(game_id, df)
    # Grade once the game is surely over (about 4 hours after kickoff). nflverse often posts the stats the
    # same evening; until it does, grade() stops with "not gradable yet" and the next hourly run tries again.
    elif frozen and not (gdir / "grade.json").exists() and now - kick >= timedelta(hours=4):
        try:
            grade(game_id, pd.read_csv(gdir / "projections_frozen.csv"), max_age)
            print(f"auto: graded {game_id}")
        except SystemExit as e:
            print(f"auto: {game_id} not gradable yet ({e})")


def ceiling_check(max_age):
    """Ceiling hit rate across every practice game with saved projections, by position."""
    rows = []
    for gdir in sorted(PRACTICE.glob("20*_*")):
        f = next((gdir / n for n in ("projections_frozen.csv", "projections_backtest.csv") if (gdir / n).exists()), None)
        if not f:
            continue
        try:
            act = actual_points(gdir.name, max_age)[0]
        except SystemExit:
            continue
        df = pd.read_csv(f).merge(act[["gsis_id", "actual"]], on="gsis_id", how="left")
        df["actual"] = df.actual.fillna(0)
        g = df[df.proj_used > 0].copy()
        ceil = g["ceil"] if "ceil" in g and g["ceil"].notna().any() else bs.ceiling(g.proj_used, g.dk_pts_lN_max, g.pos)
        g["hit"] = g.actual > ceil.fillna(g.proj_used * 1.5)
        g["game"] = gdir.name
        rows.append(g[["game", "pos", "player", "proj_used", "actual", "hit"]])
    if not rows:
        sys.exit("No practice games with saved projections and final stats.")
    all_ = pd.concat(rows)
    target = bs.SETTINGS.get("ceiling", {}).get("target_hit_rate", 0.15)
    by = all_.groupby("pos").hit.agg(["mean", "size"])
    lines = ["# Ceiling check", "",
             f"{all_.game.nunique()} practice games, {len(all_)} player-games with a projection. "
             f"A 'big night' ceiling should be beaten about {target:.0%} of the time.", "",
             f"- All positions: beaten **{all_.hit.mean():.0%}** of the time", ""]
    lines += ["| Position | Beat ceiling | Player-games |", "|---|---|---|"]
    lines += [f"| {pos} | {r['mean']:.0%} | {int(r['size'])} |" for pos, r in by.iterrows()]
    lines += ["", "Most practice games are backtests (rebuilt after the fact), so treat this as a first look. "
              "Change a position's ceiling scale in settings.json only after 6+ live graded games agree."]
    (PRACTICE / "ceiling_check.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--freeze", metavar="GAME_ID", help="copy current projections into practice/ before kickoff")
    ap.add_argument("--grade", metavar="GAME_ID", help="grade a frozen game after it finishes")
    ap.add_argument("--backtest", metavar="GAME_ID", help="rebuild and grade a finished game")
    ap.add_argument("--max-age-hours", type=float, default=6)
    ap.add_argument("--auto", metavar="GAME_ID", help="hourly job: freeze within 90 min of kickoff, "
                    "grade once the game is 4+ hours old (retries hourly until stats post); does nothing otherwise")
    ap.add_argument("--backfill-suggested", action="store_true",
                    help="add the page's three suggested lineups to locked games that don't have them yet, "
                         "and re-score them against any contest standings already imported")
    ap.add_argument("--ceiling-check", action="store_true",
                    help="how often players beat their ceiling across all practice games")
    a = ap.parse_args()
    if a.ceiling_check:
        return ceiling_check(a.max_age_hours)
    if a.backfill_suggested:
        return backfill_suggested()
    if a.auto:
        return auto(a.auto, a.max_age_hours)
    if a.freeze:
        src = bs.OUT / f"{a.freeze}_players.csv"
        if not src.exists():
            sys.exit(f"Run build_slate.py --game {a.freeze} first.")
        dst = PRACTICE / a.freeze
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "projections_frozen.csv").write_bytes(src.read_bytes())
        print(f"Frozen {src.name} -> {dst / 'projections_frozen.csv'}")
        lock_pattern_lineup(a.freeze, pd.read_csv(src))
        sg.lock(a.freeze, pd.read_csv(src))
    elif a.grade:
        f = PRACTICE / a.grade / "projections_frozen.csv"
        if not f.exists():
            sys.exit(f"No frozen projections for {a.grade}. Use --backtest instead.")
        grade(a.grade, pd.read_csv(f), a.max_age_hours)
    elif a.backtest:
        ns = argparse.Namespace(game=a.backtest, dk_salaries="__none__", projections="__none__",
                                lookback=4, max_age_hours=a.max_age_hours)
        bs.build(ns)
        proj = pd.read_csv(bs.OUT / f"{a.backtest}_players.csv")
        grade(a.backtest, proj, a.max_age_hours,
              note="Backtest: rebuilt after the fact with stats from before this week, but today's depth "
                   "chart and injury table, so it is a little optimistic.")
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
