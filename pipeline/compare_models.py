#!/usr/bin/env python3
"""
Head-to-head: the baseline projection (past DK points, scaled by Vegas) vs the scoring-event projection
(event_model.py: expected count of each scoring type x its points).

Rebuilds each finished game as if before kickoff (stats from earlier weeks only), then scores both
columns against what actually happened. Same caveat as every backtest here: today's depth chart and
injury table are used, so both models get the same small head start.

  python compare_models.py                      # weeks 10 through the latest finished week
  python compare_models.py --weeks 6-15
  python compare_models.py --games 2026_14_PIT_JAX 2026_15_SF_LAC

Writes practice/model_compare_latest.md (summary), .csv (one row per game) and _players.csv.
Nothing else in practice/ or pipeline/output/ is touched.
"""
import argparse
import functools
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

import build_slate as bs
import grade_game as gg

PRACTICE = gg.PRACTICE
MODELS = [("baseline", "proj_baseline", "ceil_base"), ("events", "proj_events", "ceil_events")]


def score(df, proj, ceil, has_sal):
    g = df[(df[proj] > 0) | (df.actual > 0)].copy()
    g[proj] = g[proj].fillna(0)
    err = g.actual - g[proj]
    top6p = set(g.sort_values(proj, ascending=False).player.head(6))
    top6a = set(g.sort_values("actual", ascending=False).player.head(6))
    top = g.sort_values(proj, ascending=False).iloc[0]
    finish = int(g.actual.rank(ascending=False, method="min")[g.player == top.player].iloc[0])
    p = df[df[proj] > 0]
    hit = (p.actual > p[ceil]).mean() if len(p) else np.nan
    lu = gg.best_lineup(df.assign(_p=df[proj]), "_p", has_sal)
    pts_of = dict(zip(df.player, df.actual))
    lu_pts = 1.5 * pts_of.get(lu["cpt"], 0) + sum(pts_of.get(x, 0) for x in lu["flex"]) if lu else np.nan
    return dict(n=len(g), mae=err.abs().mean(), bias=err.mean(),
                rho=g[proj].rank().corr(g.actual.rank()), top6=len(top6p & top6a), top_finish=finish,
                ceil_hit=hit, lineup_pts=lu_pts, lineup_cpt=lu["cpt"] if lu else "")


def run(game_ids, max_age):
    bs.load_all = functools.lru_cache(maxsize=4)(bs.load_all)   # load nflverse once, not per game
    tmp = Path(tempfile.mkdtemp())
    bs.OUT = tmp
    rows, per_player = [], []
    for gid in game_ids:
        sal = PRACTICE / gid / "DKSalaries.csv"
        ns = argparse.Namespace(game=gid, dk_salaries=str(sal) if sal.exists() else "__none__",
                                projections="__none__", lookback=4, max_age_hours=max_age)
        try:
            bs.build(ns)
            act = gg.actual_points(gid, max_age)
        except SystemExit as e:
            print(f"skip {gid}: {e}")
            continue
        df = pd.read_csv(tmp / f"{gid}_players.csv")
        a = act[0]
        df = df.merge(a[["gsis_id", "actual"]], on="gsis_id", how="left")
        by_name = dict(zip(a.player.map(bs.norm_name) + "|" + a.team, a.actual))
        miss = df.actual.isna()
        df.loc[miss, "actual"] = (df.player[miss].map(bs.norm_name) + "|" + df.team[miss]).map(by_name)
        df["actual"] = df.actual.fillna(0)
        df["ceil_base"] = bs.ceiling(df.proj_baseline, df.dk_pts_lN_max, df.pos)
        has_sal = df.dk_salary_flex.notna().sum() >= 6
        row = dict(game_id=gid, final=act[1], total_line=act[4], salaries=has_sal)
        for name, proj, ceil in MODELS:
            for k, v in score(df, proj, ceil, has_sal).items():
                row[f"{name}_{k}"] = v
        rows.append(row)
        keep = df[(df.proj_baseline > 0) | (df.actual > 0)]
        per_player.append(keep[["game_id", "player", "pos", "proj_baseline", "proj_events", "ceil_base",
                                "ceil_events", "actual"]])
        print(f"{gid}: MAE base {row['baseline_mae']:.2f} vs events {row['events_mae']:.2f}; "
              f"rank {row['baseline_rho']:.2f} vs {row['events_rho']:.2f}")
    return pd.DataFrame(rows), pd.concat(per_player) if per_player else pd.DataFrame()


def report(res, pp):
    b, e = "baseline", "events"
    n = len(res)
    m = lambda k, who: res[f"{who}_{k}"].mean()
    wins = lambda k, better: int((better(res[f"{e}_{k}"], res[f"{b}_{k}"])).sum())
    lines = ["# Baseline vs scoring-event projections", "",
             f"{n} finished games, rebuilt as if before kickoff (stats from earlier weeks only; today's depth "
             "chart and injury table, the same head start for both models).", "",
             "| Measure | Baseline | Scoring-event | Event model better in |", "|---|---|---|---|",
             f"| Average miss (MAE, DK pts per player, lower is better) | {m('mae', b):.2f} | {m('mae', e):.2f} | "
             f"{wins('mae', lambda x, y: x < y)} of {n} games |",
             f"| Bias (+ = projected too low) | {m('bias', b):+.2f} | {m('bias', e):+.2f} | |",
             f"| Rank agreement (Spearman, higher is better) | {m('rho', b):.3f} | {m('rho', e):.3f} | "
             f"{wins('rho', lambda x, y: x > y)} of {n} games |",
             f"| Top-6 overlap (of 6) | {m('top6', b):.2f} | {m('top6', e):.2f} | "
             f"{wins('top6', lambda x, y: x > y)} of {n} (ties {int((res[f'{e}_top6'] == res[f'{b}_top6']).sum())}) |",
             f"| Top projected player finished top 3 | {(res[f'{b}_top_finish'] <= 3).mean():.0%} | "
             f"{(res[f'{e}_top_finish'] <= 3).mean():.0%} | |",
             f"| Ceiling beaten (target about 15%) | {m('ceil_hit', b):.0%} | {m('ceil_hit', e):.0%} | |",
             f"| Top-projection lineup, actual pts | {m('lineup_pts', b):.1f} | {m('lineup_pts', e):.1f} | "
             f"{wins('lineup_pts', lambda x, y: x > y)} of {n} (ties {int((res[f'{e}_lineup_pts'].round(2) == res[f'{b}_lineup_pts'].round(2)).sum())}) |",
             ""]
    if len(pp):
        lines += ["## By position (average miss, DK pts)", "", "| Position | Player-games | Baseline | Scoring-event |",
                  "|---|---|---|---|"]
        for pos, g in pp.groupby("pos"):
            lines.append(f"| {pos} | {len(g)} | {(g.actual - g.proj_baseline.fillna(0)).abs().mean():.2f} | "
                         f"{(g.actual - g.proj_events.fillna(0)).abs().mean():.2f} |")
        lines += ["", "## Ceiling beaten, by position (target about 15%)", "",
                  "| Position | Baseline | Scoring-event |", "|---|---|---|"]
        for pos, g in pp[pp.proj_baseline > 0].groupby("pos"):
            lines.append(f"| {pos} | {(g.actual > g.ceil_base).mean():.0%} | {(g.actual > g.ceil_events).mean():.0%} |")
        lines.append("")
    sal = res[res.salaries]
    if len(sal):
        lines += ["## Games with real DK salaries ($50k cap applied)", "",
                  "| Game | Baseline lineup (CPT, actual pts) | Scoring-event lineup (CPT, actual pts) |", "|---|---|---|"]
        for _, r in sal.iterrows():
            lines.append(f"| {r.game_id} | {r.baseline_lineup_cpt}, {r.baseline_lineup_pts:.1f} | "
                         f"{r.events_lineup_cpt}, {r.events_lineup_pts:.1f} |")
        lines.append("")
    lines += ["Football is noisy: a difference of a few hundredths in MAE or rank agreement over one week is "
              "not a real difference. Look for a gap that holds across weeks.", ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weeks", default="10-99")
    ap.add_argument("--games", nargs="*")
    ap.add_argument("--season", type=int, default=2026)
    ap.add_argument("--max-age-hours", type=float, default=6)
    ap.add_argument("--out", default=str(PRACTICE / "model_compare_latest"))
    a = ap.parse_args()
    if a.games:
        ids = a.games
    else:
        lo, hi = (int(x) for x in a.weeks.split("-"))
        g = pd.read_csv(bs.fetch("schedules/games.csv", 0, a.max_age_hours))
        g = g[(g.season == a.season) & (g.game_type == "REG") & g.week.between(lo, hi) & g.home_score.notna()]
        ids = list(g.sort_values(["week", "gameday", "gametime"]).game_id)
    res, pp = run(ids, a.max_age_hours)
    if res.empty:
        raise SystemExit("No finished games to compare.")
    res.round(3).to_csv(a.out + ".csv", index=False)
    pp.round(2).to_csv(a.out + "_players.csv", index=False)
    md = report(res, pp)
    Path(a.out + ".md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
