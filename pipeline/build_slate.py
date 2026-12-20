#!/usr/bin/env python3
"""
Build one clean per-game player table for DraftKings Showdown Captain Mode.

Free data: nflverse (schedules + Vegas lines, weekly player stats, snap counts,
injury reports, depth charts, play-by-play for red-zone usage).
Manual inputs (optional, drop in ./data/):
  DKSalaries*.csv       - exported from the DraftKings Showdown contest page. Several games'
                          exports can sit here at once; each game uses the one whose teams match.
  projections.csv       - any outside projections: columns name,team,proj

Usage:
  python build_slate.py --game 2026_15_NE_KC
  python build_slate.py --game 2026_15_NE_KC --dk-salaries data/DKSalaries.csv
  python build_slate.py --list-week 15          # show game ids for a week

Output: output/<game_id>_players.csv  (one row per player + one per DST)

Requires: pandas, pyarrow  (pip install pandas pyarrow)
"""
import argparse
import io
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

import event_model

BASE = "https://github.com/nflverse/nflverse-data/releases/download"
HERE = Path(__file__).resolve().parent
CACHE = Path(os.environ.get("SHOWDOWN_CACHE", Path.home() / ".cache" / "showdown-pipeline"))
OUT = HERE / "output"

SKILL_LIMITS = {"QB": 3, "RB": 4, "WR": 7, "TE": 4, "K": 1}


def load_settings():
    """Weights and on/off switches for the research features (pipeline/settings.json)."""
    f = HERE / "settings.json"
    return json.loads(f.read_text()) if f.exists() else {}


SETTINGS = load_settings()


def ceiling(proj, best, pos, settings=None):
    """'Big night' number: max(1.5x projection, midpoint of projection and best recent game), times
    the position's scale from settings. The game page uses the same formula (template.html)."""
    cfg = (settings if settings is not None else SETTINGS).get("ceiling", {})
    base = np.maximum(proj * 1.5, (proj + best.fillna(proj)) / 2)
    scale = pos.map(cfg.get("scale", {})).fillna(1.0) if cfg.get("on") else 1.0
    return (base * scale).round(1)


def backup_bump(df, pre, out, settings=None):
    """When a starter is ruled out, give the next healthy player at his position a share of the
    starter's projection (research: the top backup took a median 63% of vacated production).
    Returns (points added, name of the starter he is filling in for) per row."""
    cfg = (settings if settings is not None else SETTINGS).get("backup_bump", {})
    bump = pd.Series(0.0, index=df.index)
    who = pd.Series("", index=df.index)
    if not cfg.get("on"):
        return bump, who
    share, min_recent = cfg.get("share", 0.63), cfg.get("min_recent_games", 3)
    sub = df[df.pos.isin(cfg.get("positions", ["QB", "RB", "WR", "TE"])) & df.depth_rank.notna()]
    for _, grp in sub.groupby(["team", "pos"]):
        grp = grp.sort_values("depth_rank")
        taken = set()
        for i, s in grp.iterrows():
            # only a fresh absence: a starter out for weeks is already reflected in the backup's stats
            if not out.loc[i] or not (pre.loc[i] > 0) or (0 if pd.isna(s.games_lN) else s.games_lN) < min_recent:
                continue
            nxt = [j for j, b in grp.iterrows() if b.depth_rank > s.depth_rank and not out.loc[j] and j not in taken]
            if not nxt:
                continue
            j = nxt[0]
            taken.add(j)
            cur = (pre.loc[j] if pd.notna(pre.loc[j]) else 0) + bump.loc[j]
            bump.loc[j] += max(0.0, min(share * pre.loc[i], pre.loc[i] - cur))
            who.loc[j] = s.player
    return bump.round(2), who


# ---------------------------------------------------------------- download
def fetch(rel, season, max_age_hours):
    """Download an nflverse release file into the cache, unless a fresh copy exists."""
    rel = rel.format(season=season)
    dest = CACHE / os.path.basename(rel)
    CACHE.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (time.time() - dest.stat().st_mtime) < max_age_hours * 3600:
        return dest
    print(f"  downloading {rel}")
    req = urllib.request.Request(f"{BASE}/{rel}", headers={"User-Agent": "showdown-pipeline"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())
    return dest


# nflverse's official Python loader (nflreadpy) for each table; the direct release download above is the
# fallback if nflreadpy isn't installed or a call fails. Both read the same nflverse files.
NFLREADPY = {
    "games": lambda nfl, season: nfl.load_schedules(),
    "stats": lambda nfl, season: nfl.load_player_stats(season, summary_level="week"),
    "snaps": lambda nfl, season: nfl.load_snap_counts(season),
    "inj": lambda nfl, season: nfl.load_injuries(season),
    "depth": lambda nfl, season: nfl.load_depth_charts(season),
    "players": lambda nfl, season: nfl.load_players(),
    "pbp": lambda nfl, season: nfl.load_pbp(season),
}
RELEASE_FILES = {
    "games": "schedules/games.csv",
    "stats": "stats_player/stats_player_week_{season}.csv",
    "snaps": "snap_counts/snap_counts_{season}.csv",
    "inj": "injuries/injuries_{season}.csv",
    "depth": "depth_charts/depth_charts_{season}.csv",
    "players": "players/players.csv",
    "pbp": "pbp/play_by_play_{season}.parquet",
}
PBP_COLS = ["game_id", "week", "season_type", "posteam", "yardline_100", "play_type",
            "rusher_player_id", "receiver_player_id"]


def load(kind, season, max_age):
    """One nflverse table as a pandas DataFrame, cached on disk for max_age hours."""
    try:
        import nflreadpy as nfl
        from nflreadpy.config import update_config
        update_config(cache_mode="filesystem", cache_dir=CACHE / "nflreadpy",
                      cache_duration=int(max_age * 3600), verbose=False)
        df = NFLREADPY[kind](nfl, season)
        df = df.select(PBP_COLS) if kind == "pbp" else df
        # match the direct-download route: same column types as reading the release CSV
        out = df.to_pandas()
        return out if kind == "pbp" else pd.read_csv(io.StringIO(out.to_csv(index=False)), low_memory=False)
    except Exception as e:  # nflreadpy missing or a download failed: read the release file directly
        if not isinstance(e, ImportError):
            print(f"  nflreadpy could not load {kind} ({e}); downloading the release file instead")
        p = fetch(RELEASE_FILES[kind], season, max_age)
        if p.suffix == ".parquet":
            return pd.read_parquet(p, columns=PBP_COLS)
        return pd.read_csv(p, low_memory=False)


def load_all(season, max_age):
    return {k: load(k, season, max_age) for k in NFLREADPY}


# ---------------------------------------------------------------- scoring
def dk_points(s):
    """DraftKings NFL scoring for player rows (classic = Showdown FLEX scoring)."""
    z = lambda c: s[c].fillna(0) if c in s else 0
    pts = (
        0.04 * z("passing_yards") + 4 * z("passing_tds") - z("passing_interceptions")
        + 3 * (z("passing_yards") >= 300) + 2 * z("passing_2pt_conversions")
        + 0.1 * z("rushing_yards") + 6 * z("rushing_tds") + 3 * (z("rushing_yards") >= 100)
        + 2 * z("rushing_2pt_conversions")
        + z("receptions") + 0.1 * z("receiving_yards") + 6 * z("receiving_tds")
        + 3 * (z("receiving_yards") >= 100) + 2 * z("receiving_2pt_conversions")
        - z("fumbles_lost_total") + 6 * z("special_teams_tds")
        # offensive fumble recovery TD (own team's fumble). nflverse keeps these in fumble_recovery_tds only.
        + 6 * (z("fumble_recovery_tds") * (z("fumble_recovery_own") > 0))
        # kicker
        + 3 * (z("fg_made_0_19") + z("fg_made_20_29") + z("fg_made_30_39"))
        + 4 * z("fg_made_40_49") + 5 * (z("fg_made_50_59") + z("fg_made_60_"))
        + z("pat_made")
    )
    return pts.round(2)


def pa_points(pa):
    """DK DST points-allowed tier."""
    if pa == 0: return 10
    if pa <= 6: return 7
    if pa <= 13: return 4
    if pa <= 20: return 1
    if pa <= 27: return 0
    if pa <= 34: return -1
    return -4


def dst_weeks(stats):
    """Per team and week: the DST's non-points-allowed DK points, and the points that team's defense
    scored that DK does NOT count against the other DST (defensive TDs and safeties).

    DK points allowed count offensive TDs, return TDs (punt, kick, FG, blocked kick), 2-pt conversions,
    2-pt/extra-point returns, extra points and field goals. They leave out interception and fumble return
    TDs and safeties, so those come off the final score before the tier is looked up.
    nflverse puts defensive fumble-return TDs in fumble_recovery_tds, not def_tds, so both are counted."""
    z = lambda c: stats[c].fillna(0) if c in stats else pd.Series(0, index=stats.index)
    s = pd.DataFrame({
        "team": stats.team, "week": stats.week, "opponent": stats.opponent_team,
        "sacks": z("def_sacks"), "ints": z("def_interceptions"), "fr": z("fumble_recovery_opp"),
        "dtd": z("def_tds") + z("fumble_recovery_tds") * (z("fumble_recovery_opp") > 0),
        "sty": z("def_safeties"), "st_td": z("special_teams_tds"),
        "blk": z("def_fg_blocks") + z("def_punt_blocks") + z("def_pat_blocks"),
        "ret2": z("def_2pt_made")})
    wk = s.groupby(["team", "week"]).agg(opponent=("opponent", "first"), **{
        c: (c, "sum") for c in ["sacks", "ints", "fr", "dtd", "sty", "st_td", "blk", "ret2"]}).reset_index()
    wk["non_pa"] = (wk.sacks + 2 * wk.ints + 2 * wk.fr + 6 * wk.dtd + 2 * wk.sty + 6 * wk.st_td
                    + 2 * wk.blk + 2 * wk.ret2)
    wk["not_pa"] = 6 * wk.dtd + 2 * wk.sty
    return wk


# ---------------------------------------------------------------- helpers
def norm_name(n):
    n = str(n).lower()
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", n)
    return re.sub(r"[^a-z]", "", n)


def game_lines(g):
    """Return per-team view of the game: spread, total, implied totals."""
    home, away = g.home_team, g.away_team
    spread = g.spread_line  # nflverse: positive = home team favored by that many
    total = g.total_line
    out = {}
    if pd.notna(spread) and pd.notna(total):
        home_imp = (total + spread) / 2
        out[home] = dict(opp=away, is_home=1, spread=-spread, total=total,
                         implied=round(home_imp, 2), opp_implied=round(total - home_imp, 2),
                         moneyline=g.home_moneyline)
        out[away] = dict(opp=home, is_home=0, spread=spread, total=total,
                         implied=round(total - home_imp, 2), opp_implied=round(home_imp, 2),
                         moneyline=g.away_moneyline)
    else:
        out[home] = dict(opp=away, is_home=1)
        out[away] = dict(opp=home, is_home=0)
    return out


def team_scoring(games, season, before_week):
    """Average points scored / allowed per team, regular season, before the target week."""
    g = games[(games.season == season) & (games.week < before_week) & games.home_score.notna()]
    rows = []
    for _, r in g.iterrows():
        rows.append((r.home_team, r.week, r.home_score, r.away_score))
        rows.append((r.away_team, r.week, r.away_score, r.home_score))
    t = pd.DataFrame(rows, columns=["team", "week", "pf", "pa"])
    return t


# ---------------------------------------------------------------- main build

# DraftKings team codes that differ from nflverse's
DK_TO_NFLVERSE = {"LAR": "LA", "JAC": "JAX", "WSH": "WAS"}


def pick_salary_file(args, teams):
    """Salaries for this game: a manual DK export wins, then fetch_salaries.py's auto file.

    A file is used only when its teams match this game, so last week's export
    sitting in data/ can't leak into a new game.
    """
    want = set(teams)
    # Any DraftKings export dropped in data/ counts, whatever it's called ("DKSalaries (3).csv"),
    # so several games' exports can sit side by side. Newest name last wins ties.
    cands = [args.dk_salaries] if args.dk_salaries else []
    cands += sorted(str(p) for p in (HERE / "data").glob("*.csv")
                    if p.name.lower().startswith("dksalaries") and str(p) != args.dk_salaries)
    auto = getattr(args, "dk_salaries_auto", None) or \
        str(HERE / "data" / "auto" / f"{args.game}.csv")
    cands.append(auto)
    for path in cands:
        if not path or not Path(path).exists():
            continue
        try:
            dk = pd.read_csv(path)
        except Exception as e:
            print(f"  could not read {Path(path).name} ({e}); ignoring")
            continue
        if "TeamAbbrev" not in dk.columns:
            continue
        dk["TeamAbbrev"] = dk.TeamAbbrev.astype(str).str.upper().replace(DK_TO_NFLVERSE)
        got = set(dk.TeamAbbrev)
        if got != want:
            print(f"  salaries in {Path(path).name} are for {sorted(got)}, not this game; ignoring")
            continue
        print(f"  DK salaries from {Path(path).name}")
        return dk
    return None

def build(args):
    season = int(args.game.split("_")[0])
    print("Loading nflverse data...")
    d = load_all(season, args.max_age_hours)
    games = d["games"]

    gm = games[games.game_id == args.game]
    if gm.empty:
        sys.exit(f"Game id {args.game} not found. Try --list-week.")
    g = gm.iloc[0]
    week = int(g.week)
    teams = [g.away_team, g.home_team]
    lines = game_lines(g)
    print(f"Game: {g.away_team} @ {g.home_team}  {g.gameday} {g.gametime} ET  "
          f"spread_line={g.spread_line} total={g.total_line}")

    stats = d["stats"]
    stats = stats[(stats.season_type == "REG") & (stats.week < week)].copy()
    stats["dk_pts"] = dk_points(stats)

    tscore = team_scoring(games, season, week)

    # --- roster for this game: latest depth chart, skill positions + K
    dc = d["depth"]
    dc = dc[dc.dt == dc.dt.max()]
    dc = dc[dc.team.isin(teams)].copy()
    dc["pos"] = dc.pos_abb.replace({"PK": "K"})
    dc = dc[dc.pos.isin(SKILL_LIMITS)]
    dc = dc[dc.pos_rank <= dc.pos.map(SKILL_LIMITS)]
    dc = dc.sort_values("pos_rank").drop_duplicates("gsis_id")
    roster = dc[["team", "pos", "pos_rank", "player_name", "gsis_id"]].rename(
        columns={"pos_rank": "depth_rank", "player_name": "player"})
    depth_date = dc.dt.max()

    # --- usage windows: last N games each TEAM played
    rows = []
    for team in teams:
        tw = sorted(tscore[tscore.team == team].week.unique())
        win = tw[-args.lookback:]
        ts = stats[stats.team == team]
        tw_stats = ts[ts.week.isin(win)]
        team_tgts = tw_stats.targets.sum()
        team_carries = tw_stats.carries.sum()
        for _, p in roster[roster.team == team].iterrows():
            ps = ts[ts.player_id == p.gsis_id]
            pw = ps[ps.week.isin(win)]
            moved_from = ""
            if ps.empty:
                # newcomer (trade or signing): use his own games for his old team instead of nothing
                ps = stats[stats.player_id == p.gsis_id].sort_values("week")
                pw = ps.tail(args.lookback)
                moved_from = "/".join(sorted(ps.team.dropna().unique()))
            n = len(pw)
            pg = lambda c: round(pw[c].sum() / n, 2) if n else np.nan
            rows.append(dict(
                gsis_id=p.gsis_id,
                games_season=len(ps),
                games_lN=n,
                pass_att_pg=pg("attempts"),
                pass_yds_pg=pg("passing_yards"),
                carries_pg=pg("carries"),
                rush_yds_pg=pg("rushing_yards"),
                targets_pg=pg("targets"),
                rec_pg=pg("receptions"),
                rec_yds_pg=pg("receiving_yards"),
                target_share_lN=round(pw.targets.sum() / team_tgts, 3) if team_tgts and not moved_from else np.nan,
                rush_share_lN=round(pw.carries.sum() / team_carries, 3) if team_carries and not moved_from else np.nan,
                air_yards_share_lN=round(pw.air_yards_share.mean(), 3) if n else np.nan,
                tds_lN=int(pw[["passing_tds", "rushing_tds", "receiving_tds"]].sum().sum()) if n else 0,
                dk_pts_season_avg=round(ps.dk_pts.mean(), 2) if len(ps) else np.nan,
                dk_pts_lN_avg=round(pw.dk_pts.mean(), 2) if n else np.nan,
                dk_pts_lN_max=round(pw.dk_pts.max(), 2) if n else np.nan,
                dk_pts_lN_min=round(pw.dk_pts.min(), 2) if n else np.nan,
                last_week_played=int(ps.week.max()) if len(ps) else np.nan,
                _win=tuple(win),
                moved_from=moved_from,
            ))
    use = pd.DataFrame(rows)
    df = roster.merge(use, on="gsis_id", how="left")

    # --- snap share (pfr id -> gsis id via players table)
    snaps = d["snaps"]
    pl = d["players"][["gsis_id", "pfr_id"]].dropna()
    snaps = snaps.merge(pl, left_on="pfr_player_id", right_on="pfr_id", how="left")
    snap_rows = []
    for team in teams:
        win = sorted(tscore[tscore.team == team].week.unique())[-args.lookback:]
        s = snaps[(snaps.team == team) & snaps.week.isin(win) & (snaps.game_type == "REG")]
        agg = s.groupby("gsis_id").agg(snap_pct_lN=("offense_pct", "mean"),
                                       snap_pct_last=("offense_pct", "last")).reset_index()
        snap_rows.append(agg)
    snapdf = pd.concat(snap_rows)
    snapdf[["snap_pct_lN", "snap_pct_last"]] = snapdf[["snap_pct_lN", "snap_pct_last"]].round(3)
    df = df.merge(snapdf, on="gsis_id", how="left")

    # --- red-zone / goal-line opportunities from play-by-play
    pbp = d["pbp"]
    pbp = pbp[(pbp.season_type == "REG") & pbp.play_type.isin(["run", "pass"]) & (pbp.week < week)]
    rz = []
    for team in teams:
        win = sorted(tscore[tscore.team == team].week.unique())[-args.lookback:]
        tp = pbp[(pbp.posteam == team) & pbp.week.isin(win)]
        for lim, name in [(20, "rz_opps_lN"), (10, "gl_opps_lN")]:
            sub = tp[tp.yardline_100 <= lim]
            ids = pd.concat([sub.rusher_player_id, sub.receiver_player_id]).dropna()
            rz.append(ids.value_counts().rename(name).rename_axis("gsis_id").reset_index())
    rzdf = pd.concat(rz).groupby("gsis_id").sum().reset_index()
    df = df.merge(rzdf, on="gsis_id", how="left")
    df[["rz_opps_lN", "gl_opps_lN"]] = df[["rz_opps_lN", "gl_opps_lN"]].fillna(0).astype(int)

    # --- injuries: most recent report entry this season for each player
    inj = d["inj"]
    inj = inj[inj.team.isin(teams) & (inj.season_type == "REG")].sort_values("week")
    latest_inj_week = int(inj.week.max()) if len(inj) else None
    inj = inj.drop_duplicates("gsis_id", keep="last")
    inj = inj[["gsis_id", "week", "report_status", "report_primary_injury", "practice_status"]].rename(
        columns={"week": "inj_report_week", "report_status": "inj_status",
                 "report_primary_injury": "inj_detail", "practice_status": "practice"})
    df = df.merge(inj, on="gsis_id", how="left")
    # an injury tag only counts for this game if it is from the current week's report;
    # older ones are shown for context
    df["inj_current"] = (df.inj_report_week == week).map({True: "yes", False: "stale"})
    df.loc[df.inj_report_week.isna(), "inj_current"] = ""

    # DraftKings' export carries its own Status column (O/OUT, IR, Q, D). It is usually newer
    # than the free injury feed, so when the feed has nothing current for a player, use DK's.
    dk = pick_salary_file(args, teams)
    if dk is not None and "Status" in dk.columns:
        dk_map = {"O": "Out", "OUT": "Out", "IR": "Out", "D": "Doubtful", "Q": "Questionable"}
        fx = dk[dk["Roster Position"] == "FLEX"]
        st = dict(zip(fx.Name.map(norm_name) + "|" + fx.TeamAbbrev,
                      fx.Status.fillna("").astype(str).str.strip().str.upper()))
        keys = df.player.map(norm_name) + "|" + df.team
        dk_st = keys.map(st).fillna("")
        use_dk = dk_st.isin(list(dk_map)) & df.inj_current.ne("yes")
        df.loc[use_dk, "inj_status"] = dk_st[use_dk].map(dk_map)
        df.loc[use_dk, "inj_detail"] = dk_st[use_dk].map(lambda x: f"DraftKings lists {x}")
        df.loc[use_dk, "inj_report_week"] = week
        df.loc[use_dk, "inj_current"] = "yes"
        if use_dk.any():
            print(f"  injury tags from the DK export: {int(use_dk.sum())} players")

    # Auto-scratch: ESPN's live statuses (fetch_status.py) update through game day, including the
    # inactive list 90 minutes before kickoff. Out there means out here, whatever the older
    # reports said; Doubtful/Questionable only fill in where nothing current exists.
    sp = OUT / f"{args.game}_status.json"
    if sp.exists():
        try:
            rows = json.loads(sp.read_text()).get("players", [])
        except Exception as e:
            rows = []
            print(f"  could not read {sp.name} ({e}); ignoring")
        es = {norm_name(r["name"]) + "|" + r["team"]: r for r in rows}
        keys = df.player.map(norm_name) + "|" + df.team
        hit = keys.map(es)
        is_out = hit.map(lambda r: isinstance(r, dict) and r["status"] == "Out")
        is_tag = hit.map(lambda r: isinstance(r, dict) and r["status"] != "Out") & df.inj_current.ne("yes")
        use = is_out | is_tag
        for i in df.index[use]:
            r = hit[i]
            t = pd.Timestamp(r["updated"]).tz_convert("America/New_York") if r.get("updated") else None
            when = f", {t.strftime('%a %-I:%M %p')} ET" if t is not None else ""
            what = r["espn"] if r["espn"] and r["espn"] != r["status"] else ""
            df.loc[i, "inj_status"] = r["status"]
            df.loc[i, "inj_detail"] = "ESPN" + (f" {what}" if what else "") + \
                (f": {r['detail']}" if r.get("detail") else "") + when
            df.loc[i, "inj_report_week"] = week
            df.loc[i, "inj_current"] = "yes"
        if use.any():
            print(f"  statuses from ESPN: {int(is_out.sum())} out, {int(is_tag.sum())} other tags")

    # --- DST rows
    dst_rows = []
    dw = dst_weeks(stats)
    not_pa = dw.set_index(["team", "week"]).not_pa
    for team in teams:
        wk = dw[dw.team == team].copy()
        pa = tscore[tscore.team == team][["week", "pa"]]
        wk = wk.merge(pa, on="week")
        # the opponent's defensive TDs and safeties don't count as points allowed on DK
        wk["pa"] = wk.pa - [not_pa.get((o, w), 0) for o, w in zip(wk.opponent, wk.week)]
        wk["dk_pts"] = wk.non_pa + wk.pa.apply(pa_points)
        win = sorted(wk.week)[-args.lookback:]
        ww = wk[wk.week.isin(win)]
        dst_rows.append(dict(
            team=team, pos="DST", depth_rank=1, player=f"{team} DST", gsis_id=f"DST_{team}",
            games_season=len(wk), games_lN=len(ww),
            dk_pts_season_avg=round(wk.dk_pts.mean(), 2), dk_pts_lN_avg=round(ww.dk_pts.mean(), 2),
            dk_pts_lN_max=round(ww.dk_pts.max(), 2), dk_pts_lN_min=round(ww.dk_pts.min(), 2),
            _dst_non_pa_avg=wk.non_pa.mean(),
            last_week_played=int(wk.week.max()),
        ))
    df = pd.concat([df, pd.DataFrame(dst_rows)], ignore_index=True)

    # --- Vegas context per team
    names = {"opp": "opp", "is_home": "is_home", "spread": "spread", "total": "total",
             "implied": "team_implied_total", "opp_implied": "opp_implied_total", "moneyline": "moneyline"}
    for key, col in names.items():
        df[col] = df.team.map(lambda t: lines[t].get(key, np.nan))
    avg_pf = tscore.groupby("team").pf.mean()
    df["team_avg_pts_scored"] = df.team.map(avg_pf).round(1)

    # --- baseline projection (transparent, simple; replace with outside projections when you have them)
    # blend recent and season form, then scale by how many points Vegas expects vs. the team's norm.
    base = 0.6 * df.dk_pts_lN_avg.fillna(df.dk_pts_season_avg) + 0.4 * df.dk_pts_season_avg.fillna(df.dk_pts_lN_avg)
    team_games = tscore.groupby("team").week.nunique()
    fill_in = ((df.pos == "QB") & (df.depth_rank == 1) & (df.games_lN >= 2)
               & (df.games_season <= df.team.map(team_games) - 3))
    # ...and only when another QB on his team has started more this season (the regular starter)
    qb_most = df[df.pos == "QB"].groupby("team").games_season.max()
    fill_in &= df.games_season < df.team.map(qb_most)
    fill_teams = set(df.loc[fill_in, "team"])
    recent_pf = {t: tscore[(tscore.team == t)].sort_values("week").pf.tail(args.lookback).mean()
                 for t in teams}
    # for a team now led by a fill-in QB, the season scoring average is from the old starter;
    # Vegas' implied total already reflects the fill-in, so compare it with recent games instead
    norm_pf = df.team.map(lambda t: recent_pf[t] if t in fill_teams else np.nan).fillna(df.team_avg_pts_scored)
    factor = (df.team_implied_total / norm_pf).clip(0.7, 1.3)
    base = base.where(~fill_in, df.dk_pts_lN_avg)
    is_dst = df.pos == "DST"
    # hasn't played in the recent window (injury, benched, inactive): halve the season-based number
    base = base.where(~((df.games_lN == 0) & ~is_dst), base * 0.5)
    proj = base * factor.where(~is_dst, 1.0)
    # DST: average non-points-allowed scoring + tier for the opponent's implied total
    proj = proj.where(~is_dst, df._dst_non_pa_avg + df.opp_implied_total.apply(
        lambda x: pa_points(round(x)) if pd.notna(x) else 0))
    out = df.inj_status.eq("Out") & df.inj_current.eq("yes")
    pre_out = proj.copy()
    proj = proj.where(~out, 0)
    # backup bump: the next healthy player behind a freshly ruled-out starter takes most of his work
    df["bump_pts"], df["fill_for"] = backup_bump(df, pre_out, out)
    proj = proj + df.bump_pts
    df["proj_baseline"] = proj.round(2)

    # --- scoring-event projection (event_model.py): expected count of each DK scoring type x its points,
    # simulated for a spread. A separate column so it can be graded against the baseline.
    ev_cfg = SETTINGS.get("event_model", {})
    ev_cols = ["proj_events", "floor_events", "ceil_events", "p100_events", "p_td_events", "ev_targets", "ev_carries",
               "ev_pass_att", "ev_tds", "ev_yards_pts", "ev_catch_pts", "ev_td_pts", "ev_bonus_pts",
               "ev_neg_pts", "ev_kick_pts", "ev_def_pts"]
    if ev_cfg.get("on"):
        ev = event_model.project_game(df, stats, pbp, games, tscore, teams, week, season, args.lookback,
                                      out, SETTINGS, seed=ev_cfg.get("seed", 7))
        df[ev_cols] = ev[ev_cols]
        # same backup bump as the baseline, sized off the event projection
        ev_pre = pd.Series(np.nan, index=df.index)
        ev_all = event_model.project_game(df, stats, pbp, games, tscore, teams, week, season, args.lookback,
                                          pd.Series(False, index=df.index), SETTINGS,
                                          seed=ev_cfg.get("seed", 7)).proj_events if out.any() else df.proj_events
        ev_pre[:] = ev_all
        ev_bump, _ = backup_bump(df, ev_pre, out)
        df["proj_events"] = (df.proj_events + ev_bump).round(2)
        df["ceil_events"] = (df.ceil_events + ev_bump).round(2)
    else:
        for c in ev_cols:
            df[c] = np.nan

    flags = []
    for idx, r in df.iterrows():
        f = []
        if r.pos != "DST" and (pd.isna(r.games_season) or r.games_season == 0):
            f.append("no stats this season")
        elif r.pos != "DST" and r.games_lN == 0:
            f.append(f"no games in last {args.lookback} team games - projection halved")
        elif r.pos != "DST" and r.games_lN < min(args.lookback, 2):
            f.append(f"only {int(r.games_lN)} recent games")
        if isinstance(r.get("moved_from"), str) and r.moved_from:
            f.append(f"new to team - stats are from {r.moved_from}")
        if r.get("inj_status") in ("Out", "Doubtful", "Questionable"):
            f.append(f"{r.inj_status} ({r.inj_detail}) wk{int(r.inj_report_week)}")
        if fill_in.loc[idx]:
            f.append(f"fill-in starter ({int(r.games_season)} of {int(team_games.get(r.team, 0))} games) - "
                     "projected from his recent starts only; models have underrated fill-ins before")
        elif r.pos == "QB" and r.depth_rank == 1 and r.games_lN < args.lookback:
            f.append("QB starter change - projection unreliable")
        if r.fill_for:
            share = round(100 * SETTINGS.get("backup_bump", {}).get("share", 0.63))
            f.append(f"filling in for {r.fill_for} (ruled out) - projection raised {r.bump_pts:.1f} pts, "
                     f"about {share}% of his projection, the share backups have taken on average")
        flags.append("; ".join(f))
    df["flags"] = flags

    # --- optional: outside projections
    df["proj_external"] = np.nan
    if args.projections and Path(args.projections).exists():
        pj = pd.read_csv(args.projections)
        pj["_k"] = pj.name.map(norm_name) + "|" + pj.team.str.upper()
        df["_k"] = df.player.map(norm_name) + "|" + df.team
        df.loc[is_dst, "_k"] = df.team + "dst|" + df.team
        df["proj_external"] = df._k.map(dict(zip(pj._k, pj.proj)))
        print(f"  outside projections matched: {df.proj_external.notna().sum()} of {len(pj)}")
    use_ev = ev_cfg.get("on") and ev_cfg.get("use_for_picks") and df.proj_events.notna().any()
    df["proj_used"] = df.proj_external.fillna(df.proj_events if use_ev else df.proj_baseline)
    df["proj_cpt"] = (df.proj_used * 1.5).round(2)
    df["ceil"] = ceiling(df.proj_used, df.dk_pts_lN_max, df.pos)
    if use_ev:
        df["ceil"] = df.ceil_events.where(df.proj_external.isna() & df.ceil_events.notna(), df.ceil)

    # --- optional: DraftKings salaries
    for c in ["dk_salary_flex", "dk_salary_cpt", "dk_id_flex", "dk_id_cpt"]:
        df[c] = np.nan
    if dk is not None:
        dk["_k"] = dk.Name.map(norm_name) + "|" + dk.TeamAbbrev.str.upper()
        dk.loc[dk.Position == "DST", "_k"] = dk.TeamAbbrev.str.upper() + "dst|" + dk.TeamAbbrev.str.upper()
        df["_k"] = df.player.map(norm_name) + "|" + df.team
        df.loc[df.pos == "DST", "_k"] = df.team + "dst|" + df.team
        for rp, sfx in [("FLEX", "flex"), ("CPT", "cpt")]:
            sub = dk[dk["Roster Position"] == rp]
            df[f"dk_salary_{sfx}"] = df._k.map(dict(zip(sub._k, sub.Salary)))
            df[f"dk_id_{sfx}"] = df._k.map(dict(zip(sub._k, sub.ID)))
        missing = set(dk[dk["Roster Position"] == "FLEX"]._k) - set(df._k)
        if missing:
            # players DK lists that are not on our depth chart cut: add them with salary only
            extra = dk[(dk["Roster Position"] == "FLEX") & dk._k.isin(missing)]
            add = pd.DataFrame(dict(team=extra.TeamAbbrev.str.upper(), pos=extra.Position,
                                    player=extra.Name, dk_salary_flex=extra.Salary,
                                    dk_id_flex=extra.ID, flags="not on depth chart cut; no stats pulled"))
            cpt = dk[dk["Roster Position"] == "CPT"]
            add["dk_salary_cpt"] = extra._k.map(dict(zip(cpt._k, cpt.Salary))).values
            add["dk_id_cpt"] = extra._k.map(dict(zip(cpt._k, cpt.ID))).values
            df = pd.concat([df, add], ignore_index=True)
            print(f"  {len(add)} DK players were outside the depth-chart cut (added with salary only)")
        print(f"  DK salaries matched: {df.dk_salary_flex.notna().sum()} rows")
    df["value_flex"] = (df.proj_used / df.dk_salary_flex * 1000).round(2)
    df["value_cpt"] = (df.proj_cpt / df.dk_salary_cpt * 1000).round(2)

    df.insert(0, "game_id", args.game)
    df.insert(1, "kickoff_et", f"{g.gameday} {g.gametime}")
    df["lookback_games"] = args.lookback
    df["data_through_week"] = week - 1
    df["depth_chart_as_of"] = depth_date
    df["latest_injury_report_week"] = latest_inj_week

    cols = ["game_id", "kickoff_et", "team", "opp", "is_home", "pos", "depth_rank", "player", "gsis_id",
            "inj_status", "inj_detail", "practice", "inj_report_week", "inj_current",
            "dk_salary_flex", "dk_salary_cpt", "dk_id_flex", "dk_id_cpt",
            "proj_baseline", "proj_external", "proj_used", "proj_cpt", "ceil", "bump_pts", "fill_for",
            "proj_events", "floor_events", "ceil_events", "p100_events", "p_td_events", "ev_targets", "ev_carries",
            "ev_pass_att", "ev_tds", "ev_yards_pts", "ev_catch_pts", "ev_td_pts", "ev_bonus_pts",
            "ev_neg_pts", "ev_kick_pts", "ev_def_pts",
            "value_flex", "value_cpt",
            "spread", "total", "team_implied_total", "opp_implied_total", "moneyline", "team_avg_pts_scored",
            "games_season", "games_lN", "last_week_played", "snap_pct_lN", "snap_pct_last",
            "pass_att_pg", "pass_yds_pg", "carries_pg", "rush_yds_pg", "rush_share_lN",
            "targets_pg", "target_share_lN", "air_yards_share_lN", "rec_pg", "rec_yds_pg",
            "rz_opps_lN", "gl_opps_lN", "tds_lN",
            "dk_pts_season_avg", "dk_pts_lN_avg", "dk_pts_lN_min", "dk_pts_lN_max",
            "flags", "lookback_games", "data_through_week", "depth_chart_as_of", "latest_injury_report_week"]
    df = df[cols].sort_values(["proj_used", "team"], ascending=[False, True])

    OUT.mkdir(exist_ok=True)
    path = OUT / f"{args.game}_players.csv"
    df.to_csv(path, index=False)
    print(f"Wrote {path} ({len(df)} rows)")
    return path


def list_week(args):
    games = load("games", 0, args.max_age_hours)
    season = args.season or int(games.season.max())
    g = games[(games.season == season) & (games.week == args.list_week)]
    print(g[["game_id", "gameday", "weekday", "gametime", "away_team", "home_team",
             "spread_line", "total_line"]].to_string(index=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game", help="nflverse game id, e.g. 2026_15_NE_KC")
    ap.add_argument("--dk-salaries", default=str(HERE / "data" / "DKSalaries.csv"))
    ap.add_argument("--dk-salaries-auto", default=None,
                    help="fallback written by fetch_salaries.py (default data/auto/<game>.csv); "
                         "used when no matching manual export")
    ap.add_argument("--projections", default=str(HERE / "data" / "projections.csv"))
    ap.add_argument("--lookback", type=int, default=4, help="recent team games for usage stats")
    ap.add_argument("--max-age-hours", type=float, default=6, help="re-download data older than this")
    ap.add_argument("--list-week", type=int)
    ap.add_argument("--season", type=int)
    a = ap.parse_args()
    if a.list_week:
        list_week(a)
    elif a.game:
        build(a)
    else:
        ap.print_help()
