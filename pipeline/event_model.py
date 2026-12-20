#!/usr/bin/env python3
"""
Scoring-event projection ("event model"): build each player's DraftKings points from the things that
actually score, instead of from his past point totals.

For every scoring type DK pays for (yards, catches, touchdowns, interceptions, fumbles, the 100/300-yard
bonuses, kicker field goals and extra points, defense sacks/takeaways/points allowed):

    expected points = how many times we expect it to happen  x  points each time

How many times comes from three things we already pull:
  - the team's expected volume: recent pass attempts / targets / carries, nudged by the Vegas spread
    (favorites run more, underdogs throw more) and implied total (more expected points = a few more plays)
  - the player's share of that volume (targets, carries, red-zone and goal-line looks)
  - how efficient he has been (catch rate, yards per catch/carry, interception rate), pulled toward the
    league average when he has few attempts, so one big game doesn't dominate

Touchdowns, field goals and extra points come from the Vegas implied total (expected team points x the
league's touchdowns-per-point and field-goals-per-point), split between passing and rushing by the
team's mix, and handed out by red-zone share.

Then the game is simulated many times (settings.json "event_model" -> sims) to get a spread, not just an
average: proj_events is the average, floor_events / ceil_events are the 15th / 85th percentiles (a
"big night" the player should beat about 15% of the time), and p100_events is the chance of a 100-yard
(or 300 passing-yard) bonus.

Constants marked GUESS are our own judgment, not fitted. Everything else is measured from this season's
nflverse data before the target week.
"""
import numpy as np
import pandas as pd

# GUESS: how much the game script moves volume per point of spread (favorite by 7 -> ~8% more carries,
# ~6% fewer passes). Direction is well established; the size is a judgment call.
RUSH_PER_PT, PASS_PER_PT = 0.012, 0.008
# GUESS: plays scale weakly with the implied total (more points expected -> a few more snaps)
VOLUME_ELASTICITY = 0.3
# Shrinkage: how many attempts of league-average play we mix in before trusting a player's own rate
SHRINK = dict(catch=30, ypr=25, ypc=60, comp=120, ypcomp=80, int=250, kfg=12, td_mix=12)
# GUESS: game-to-game swings shared by a whole team (pace, script) and in scoring
SD_VOLUME, SD_SCORING = 0.12, 0.18
# per-catch / per-carry / per-completion yardage spread (CV of a single play), measured-ish from pbp
CV_CATCH, SD_CARRY, CV_COMP = 0.85, 5.8, 0.95


def _blend(recent, season, w=0.6):
    """60% recent window, 40% season, falling back to whichever exists (same weights as the baseline)."""
    r, s = pd.Series(recent, dtype=float), pd.Series(season, dtype=float)
    return (w * r.fillna(s) + (1 - w) * s.fillna(r))


def _shrink(num, den, prior, k):
    return (num.fillna(0) + k * prior) / (den.fillna(0) + k)


def league_rates(stats, games, season, week):
    """League-wide rates from every regular-season game before the target week."""
    s = stats
    t = lambda c: float(s[c].fillna(0).sum())
    pos = s.position.fillna("")
    rec_rows = s[pos.isin(["WR", "TE", "RB"])]
    rb = s[pos == "RB"]
    qb = s[pos == "QB"]
    g = games[(games.season == season) & (games.week < week) & games.home_score.notna() & (games.game_type == "REG")]
    team_games = 2 * len(g)
    points = float(g.home_score.sum() + g.away_score.sum())
    off_tds = t("passing_tds") + t("rushing_tds")
    fgm = t("fg_made")
    return dict(
        catch=rec_rows.receptions.sum() / max(rec_rows.targets.sum(), 1),
        ypr={p: s[pos == p].receiving_yards.sum() / max(s[pos == p].receptions.sum(), 1) for p in ["WR", "TE", "RB"]},
        ypc={"RB": rb.rushing_yards.sum() / max(rb.carries.sum(), 1),
             "QB": qb.rushing_yards.sum() / max(qb.carries.sum(), 1),
             "WR": s[pos == "WR"].rushing_yards.sum() / max(s[pos == "WR"].carries.sum(), 1)},
        comp=qb.completions.sum() / max(qb.attempts.sum(), 1),
        ypcomp=qb.passing_yards.sum() / max(qb.completions.sum(), 1),
        int=qb.passing_interceptions.sum() / max(qb.attempts.sum(), 1),
        td_per_pt=off_tds / max(points, 1),
        pass_td_share=t("passing_tds") / max(off_tds, 1),
        fg_per_pt=fgm / max(points, 1),
        xp_per_td=t("pat_made") / max(off_tds + t("def_tds") + t("special_teams_tds"), 1),
        pts_per_fg=(3 * (t("fg_made_0_19") + t("fg_made_20_29") + t("fg_made_30_39")) + 4 * t("fg_made_40_49")
                    + 5 * (t("fg_made_50_59") + t("fg_made_60_"))) / max(fgm, 1),
        fum_per_touch=(rec_rows.fumbles_lost_total.sum()) / max(rec_rows.carries.sum() + rec_rows.receptions.sum(), 1),
        qb_fum_pg=qb.fumbles_lost_total.sum() / max(len(qb), 1),
        # nflverse keeps defensive fumble-return TDs in fumble_recovery_tds, not def_tds
        dst_td_pg=(t("def_tds") + t("special_teams_tds")
                   + float((s.fumble_recovery_tds.fillna(0) * (s.fumble_recovery_opp.fillna(0) > 0)).sum()))
                  / max(team_games, 1),
        dst_saf_pg=t("def_safeties") / max(team_games, 1),
        dst_blk_pg=(t("def_fg_blocks") + t("def_punt_blocks") + t("def_pat_blocks") + t("def_2pt_made"))
                   / max(team_games, 1),
        dst_fr_pg=t("fumble_recovery_opp") / max(team_games, 1),
        two_pt_pg=(t("passing_2pt_conversions")) / max(team_games, 1),
    )


def team_volume(stats, pbp, team, weeks):
    """Per-week team totals (targets, carries, pass attempts, red-zone looks) for the given weeks."""
    ts = stats[(stats.team == team) & stats.week.isin(weeks)]
    wk = ts.groupby("week").agg(targets=("targets", "sum"), carries=("carries", "sum"),
                                att=("attempts", "sum"), pass_td=("passing_tds", "sum"),
                                rush_td=("rushing_tds", "sum"), sacks_taken=("sacks_suffered", "sum"),
                                ints_thrown=("passing_interceptions", "sum"),
                                fum_lost=("fumbles_lost_total", "sum"),
                                def_sacks=("def_sacks", "sum"), def_int=("def_interceptions", "sum"),
                                def_fr=("fumble_recovery_opp", "sum"),
                                def_td=("def_tds", "sum"), st_td=("special_teams_tds", "sum"))
    return wk.reindex(weeks).fillna(0)


def player_usage(stats, pbp, gsis_id, team, team_weeks, window):
    """A player's share of his team's volume over the games he played, recent window and season."""
    ps = stats[stats.player_id == gsis_id]
    own = ps[ps.team == team]
    moved = own.empty and not ps.empty
    if moved:  # newcomer: use his games for his old team
        own = ps
    out = {}
    for tag, weeks in (("r", window), ("s", None)):
        rows = own if weeks is None else own[own.week.isin(weeks)]
        if rows.empty:
            out[tag] = None
            continue
        tv = []
        for _, r in rows.iterrows():
            tv.append(stats[(stats.team == r.team) & (stats.week == r.week)][["targets", "carries"]].sum())
        tv = pd.DataFrame(tv)
        pw = pbp[pbp.week.isin(rows.week) & pbp.posteam.isin(rows.team.unique())]
        rz = pw[pw.yardline_100 <= 20]
        gl = pw[pw.yardline_100 <= 10]
        team_rz_tgt = rz.receiver_player_id.notna().sum()
        team_gl_car = gl.rusher_player_id.notna().sum()
        out[tag] = dict(
            n=len(rows),
            tgt_sh=rows.targets.sum() / max(tv.targets.sum(), 1),
            car_sh=rows.carries.sum() / max(tv.carries.sum(), 1),
            rz_tgt_sh=(rz.receiver_player_id == gsis_id).sum() / team_rz_tgt if team_rz_tgt else np.nan,
            gl_car_sh=(gl.rusher_player_id == gsis_id).sum() / team_gl_car if team_gl_car else np.nan,
            att_pg=rows.attempts.sum() / len(rows),
        )
    tot = own if not own.empty else ps
    sums = tot[["targets", "receptions", "receiving_yards", "carries", "rushing_yards", "attempts",
                "completions", "passing_yards", "passing_interceptions", "fg_made", "fg_made_0_19",
                "fg_made_20_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59", "fg_made_60_",
                "fumbles_lost_total"]].fillna(0).sum()
    return out, sums, len(tot)


def _poisson_cap(rng, lam, size):
    return rng.poisson(np.clip(lam, 0, None), size=size)


def project_game(df, stats, pbp, games, tscore, teams, week, season, lookback, out_mask, settings, seed=0):
    """Return a DataFrame indexed like df with proj_events, floor/ceil_events, p100_events and the
    expected-points breakdown by scoring type (ev_* columns)."""
    cfg = settings.get("event_model", {})
    nsim = int(cfg.get("sims", 5000))
    rng = np.random.default_rng(seed)
    L = league_rates(stats, games, season, week)
    res = pd.DataFrame(index=df.index, columns=[
        "proj_events", "floor_events", "ceil_events", "p100_events", "p_td_events",
        "ev_targets", "ev_carries", "ev_pass_att", "ev_tds",
        "ev_yards_pts", "ev_catch_pts", "ev_td_pts", "ev_bonus_pts", "ev_neg_pts", "ev_kick_pts", "ev_def_pts"],
        dtype=float)
    sims = {}       # row index -> simulated points (nsim,)
    team_sim = {}   # team -> dict of simulated team TDs / FGs / points
    pts_allowed = {}

    for team in teams:
        tw = sorted(tscore[tscore.team == team].week.unique())
        win = tw[-lookback:]
        allw = tw
        vr, vs = team_volume(stats, pbp, team, win), team_volume(stats, pbp, team, allw)
        rows = df[(df.team == team)]
        r0 = rows.iloc[0]
        implied = r0.team_implied_total
        recent_pf = tscore[tscore.team == team].sort_values("week").pf.tail(lookback).mean()
        season_pf = tscore[tscore.team == team].pf.mean()
        norm_pf = 0.6 * recent_pf + 0.4 * season_pf
        if pd.isna(implied):
            implied = norm_pf
        fav = -(r0.spread if pd.notna(r0.spread) else 0.0)  # points favored (negative = underdog)
        vol = float(np.clip((implied / norm_pf) ** VOLUME_ELASTICITY, 0.85, 1.15)) if norm_pf else 1.0
        rush_m = float(np.clip(1 + RUSH_PER_PT * fav, 0.85, 1.15)) * vol
        pass_m = float(np.clip(1 - PASS_PER_PT * fav, 0.88, 1.12)) * vol
        team_tgt = float(_blend(vr.targets.mean(), vs.targets.mean()).iloc[0]) * pass_m
        team_car = float(_blend(vr.carries.mean(), vs.carries.mean()).iloc[0]) * rush_m
        team_att = float(_blend(vr.att.mean(), vs.att.mean()).iloc[0]) * pass_m
        # touchdowns / field goals from the Vegas implied total
        lam_td = implied * L["td_per_pt"]
        ptd = vs.pass_td.sum(), vs.rush_td.sum()
        pass_sh = (ptd[0] + SHRINK["td_mix"] * L["pass_td_share"]) / (ptd[0] + ptd[1] + SHRINK["td_mix"])
        lam_fg = implied * L["fg_per_pt"]

        # shared team swings
        vol_sim = np.exp(rng.normal(-SD_VOLUME ** 2 / 2, SD_VOLUME, nsim))
        sc_sim = np.exp(rng.normal(-SD_SCORING ** 2 / 2, SD_SCORING, nsim))
        tds = rng.poisson(lam_td * sc_sim)
        pass_tds = rng.binomial(tds, pass_sh)
        rush_tds = tds - pass_tds
        fgs = rng.poisson(lam_fg * sc_sim)
        xps = rng.binomial(tds, min(L["xp_per_td"], 1.0))
        raw_pts = 6 * tds + xps + 3 * fgs
        team_pts = raw_pts * (implied / max(raw_pts.mean(), 1e-6))
        team_sim[team] = dict(tds=tds, fgs=fgs, xps=xps, pts=team_pts, vol=vol_sim)

        # ---- player shares
        info = {}
        for i, r in rows.iterrows():
            if r.pos in ("DST",) or pd.isna(r.gsis_id) or str(r.gsis_id).startswith("DST"):
                continue
            u, sums, n_all = player_usage(stats, pbp, r.gsis_id, team, tw, win)
            info[i] = (u, sums, n_all)

        def share(i, key):
            u = info[i][0]
            rr, ss = u.get("r"), u.get("s")
            val = _blend(rr[key] if rr else np.nan, ss[key] if ss else np.nan).iloc[0]
            if rr is None and ss is not None:
                val *= 0.5  # hasn't played in the recent window: halve, like the baseline
            return 0.0 if pd.isna(val) else float(val)

        act = [i for i in info if not out_mask.loc[i]]
        tgt = {i: share(i, "tgt_sh") for i in act}
        car = {i: share(i, "car_sh") for i in act}
        for d in (tgt, car):  # can't hand out more than the whole team's volume
            s = sum(d.values())
            if s > 0.97:
                for k in d:
                    d[k] *= 0.97 / s
        rz = {i: share(i, "rz_tgt_sh") for i in act}
        gl = {i: share(i, "gl_car_sh") for i in act}
        rec_td_w = {i: 0.5 * tgt[i] + 0.5 * (rz[i] if rz[i] else tgt[i]) for i in act}
        rush_td_w = {i: 0.4 * car[i] + 0.6 * (gl[i] if gl[i] else car[i]) for i in act}
        for d in (rec_td_w, rush_td_w):
            s = sum(d.values())
            if s > 0.97:
                for k in d:
                    d[k] *= 0.97 / s

        # passer: the top healthy QB on the depth chart throws everything
        qbs = rows[(rows.pos == "QB") & ~out_mask.loc[rows.index]].sort_values("depth_rank")
        passer = qbs.index[0] if len(qbs) else None

        # allocate simulated TDs to players (multinomial with an "everyone else" bucket)
        def alloc(total, weights):
            keys = list(weights)
            p = np.array([weights[k] for k in keys], dtype=float)
            p = np.append(p, max(0.0, 1 - p.sum()))
            got = np.array([rng.multinomial(n, p) for n in total]) if len(total) else np.zeros((0, len(p)))
            return {k: got[:, j] for j, k in enumerate(keys)}
        rec_td_sim = alloc(pass_tds, rec_td_w)
        rush_td_sim = alloc(rush_tds, rush_td_w)

        for i in act:
            r = df.loc[i]
            sums = info[i][1]
            pos = r.pos
            if pos == "K":
                continue
            # receiving
            e_tgt = team_tgt * tgt[i]
            cr = float(_shrink(pd.Series([sums.receptions]), pd.Series([sums.targets]), L["catch"], SHRINK["catch"]).iloc[0])
            ypr_prior = L["ypr"].get(pos, L["ypr"]["WR"])
            ypr = float(_shrink(pd.Series([sums.receiving_yards]), pd.Series([sums.receptions]), ypr_prior, SHRINK["ypr"]).iloc[0])
            tg = rng.poisson(e_tgt * vol_sim)
            rec = rng.binomial(tg, min(cr, 0.95))
            k = 1 / CV_CATCH ** 2
            ryds = np.where(rec > 0, rng.gamma(np.maximum(rec, 1) * k, ypr / k), 0.0)
            # rushing
            e_car = team_car * car[i]
            ypc_prior = L["ypc"].get(pos, L["ypc"]["RB"])
            ypc = float(_shrink(pd.Series([sums.rushing_yards]), pd.Series([sums.carries]), ypc_prior, SHRINK["ypc"]).iloc[0])
            ca = rng.poisson(e_car * vol_sim)
            uyds = rng.normal(ca * ypc, np.sqrt(ca) * SD_CARRY)
            # passing
            pa = np.zeros(nsim); pyds = np.zeros(nsim); ints = np.zeros(nsim); ptd = np.zeros(nsim)
            if i == passer:
                cp = float(_shrink(pd.Series([sums.completions]), pd.Series([sums.attempts]), L["comp"], SHRINK["comp"]).iloc[0])
                ypcp = float(_shrink(pd.Series([sums.passing_yards]), pd.Series([sums.completions]), L["ypcomp"], SHRINK["ypcomp"]).iloc[0])
                ir = float(_shrink(pd.Series([sums.passing_interceptions]), pd.Series([sums.attempts]), L["int"], SHRINK["int"]).iloc[0])
                pa = rng.poisson(team_att * vol_sim)
                comp = rng.binomial(pa, min(cp, 0.9))
                kk = 1 / CV_COMP ** 2
                pyds = np.where(comp > 0, rng.gamma(np.maximum(comp, 1) * kk, ypcp / kk), 0.0)
                ints = rng.poisson(pa * ir)
                ptd = pass_tds
            td = rec_td_sim.get(i, 0) + rush_td_sim.get(i, 0)
            fum = rng.poisson(L["qb_fum_pg"] if pos == "QB" else (rec + ca) * L["fum_per_touch"])
            yards_pts = 0.1 * ryds + 0.1 * uyds + 0.04 * pyds
            catch_pts = rec.astype(float)
            td_pts = 6.0 * td + 4.0 * ptd
            bonus = 3.0 * ((ryds >= 100).astype(float) + (uyds >= 100) + (pyds >= 300))
            neg = -1.0 * ints - fum
            tot = yards_pts + catch_pts + td_pts + bonus + neg
            sims[i] = tot
            hit = (ryds >= 100) | (uyds >= 100) | (pyds >= 300)
            res.loc[i, ["ev_targets", "ev_carries", "ev_pass_att", "ev_tds", "ev_yards_pts", "ev_catch_pts",
                        "ev_td_pts", "ev_bonus_pts", "ev_neg_pts", "p100_events", "p_td_events"]] = [
                e_tgt, e_car, pa.mean(), (np.asarray(td) + ptd).mean(), yards_pts.mean(), catch_pts.mean(),
                td_pts.mean(), bonus.mean(), neg.mean(), hit.mean(), ((np.asarray(td) + ptd) > 0).mean()]

        # kicker
        ks = rows[(rows.pos == "K") & ~out_mask.loc[rows.index]].sort_values("depth_rank")
        if len(ks):
            i = ks.index[0]
            sums = info[i][1] if i in info else pd.Series(dtype=float)
            fgm = sums.get("fg_made", 0)
            fpts = (3 * (sums.get("fg_made_0_19", 0) + sums.get("fg_made_20_29", 0) + sums.get("fg_made_30_39", 0))
                    + 4 * sums.get("fg_made_40_49", 0) + 5 * (sums.get("fg_made_50_59", 0) + sums.get("fg_made_60_", 0)))
            per_fg = (fpts + SHRINK["kfg"] * L["pts_per_fg"]) / (fgm + SHRINK["kfg"])
            tot = per_fg * fgs + xps
            sims[i] = tot
            res.loc[i, ["ev_kick_pts", "ev_tds"]] = [tot.mean(), 0.0]

        info_team = dict(vr=vr, vs=vs)
        pts_allowed[team] = info_team

    # defenses: sacks, takeaways, return/defensive TDs and the points-allowed tier from the other team's sim
    for team in teams:
        opp = [t for t in teams if t != team][0]
        i = df.index[(df.team == team) & (df.pos == "DST")]
        if not len(i):
            continue
        i = i[0]
        me, them = pts_allowed[team], pts_allowed[opp]
        lam = lambda col_me, col_them: float(0.5 * _blend(me["vr"][col_me].mean(), me["vs"][col_me].mean()).iloc[0]
                                            + 0.5 * _blend(them["vr"][col_them].mean(), them["vs"][col_them].mean()).iloc[0])
        sk = rng.poisson(lam("def_sacks", "sacks_taken"), nsim)
        it = rng.poisson(lam("def_int", "ints_thrown"), nsim)
        fr = rng.poisson(0.5 * L["dst_fr_pg"] + 0.5 * _blend(me["vr"].def_fr.mean(), me["vs"].def_fr.mean()).iloc[0], nsim)
        td = rng.poisson(L["dst_td_pg"], nsim)
        sf = rng.poisson(L["dst_saf_pg"] + L["dst_blk_pg"], nsim)
        pa = np.round(team_sim[opp]["pts"])  # DK tiers are whole points; 6.4 is "1-6", not "7-13"
        tier = np.select([pa < 0.5, pa <= 6, pa <= 13, pa <= 20, pa <= 27, pa <= 34], [10, 7, 4, 1, 0, -1], -4)
        tot = sk + 2 * it + 2 * fr + 6 * td + 2 * sf + tier
        sims[i] = tot.astype(float)
        res.loc[i, ["ev_def_pts", "ev_tds", "p_td_events"]] = [tot.mean(), td.mean(), (td > 0).mean()]

    for i, s in sims.items():
        res.loc[i, "proj_events"] = s.mean()
        res.loc[i, "floor_events"] = np.percentile(s, 15)
        res.loc[i, "ceil_events"] = np.percentile(s, 85)
    for i in df.index[out_mask]:
        res.loc[i, ["proj_events", "floor_events", "ceil_events"]] = 0.0
    return res.astype(float).round(2)


def scoring_mix(stats):
    """Where DK points come from, by position: the share of all points from each scoring type, and how
    often each event happens per player-game. Answers 'which scoring types come up most?'."""
    s = stats.copy()
    z = lambda c: s[c].fillna(0)
    parts = pd.DataFrame({
        "pass_yds": 0.04 * z("passing_yards"), "rush_yds": 0.1 * z("rushing_yards"),
        "rec_yds": 0.1 * z("receiving_yards"), "catches": z("receptions"),
        "pass_td": 4 * z("passing_tds"), "rush_rec_td": 6 * (z("rushing_tds") + z("receiving_tds")),
        "bonus": 3 * ((z("passing_yards") >= 300).astype(int) + (z("rushing_yards") >= 100) + (z("receiving_yards") >= 100)),
        "int_fum": -z("passing_interceptions") - z("fumbles_lost_total"),
        "fg": 3 * (z("fg_made_0_19") + z("fg_made_20_29") + z("fg_made_30_39")) + 4 * z("fg_made_40_49")
              + 5 * (z("fg_made_50_59") + z("fg_made_60_")),
        "xp": z("pat_made"),
    })
    parts["pos"] = s.position
    return parts
