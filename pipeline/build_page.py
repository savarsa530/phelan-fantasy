#!/usr/bin/env python3
"""
Bake one game's pipeline CSV into the Showdown pick page.

Usage:
  python build_page.py --game 2026_15_NE_KC
Reads  output/<game>_players.csv  (from build_slate.py)
       output/<game>_reasons.json (optional: {"Player Name": "one-line reason"})
       output/<game>_gameday.json (optional: weather snapshot + extra game-day checks)
Writes ../games/<game>.html (the pick page) and ../games/<game>.json (the same data, read by the
page's Refresh button and by the All games page). Players without a written reason get one
generated from their numbers inside the page. Run build_hub.py afterwards to refresh the games list.
"""
import argparse, json, math
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

import winners_pattern as wp

HERE = Path(__file__).resolve().parent
GAMES = HERE.parent / "games"
TEAMS = {"ARI":"Cardinals","ATL":"Falcons","BAL":"Ravens","BUF":"Bills","CAR":"Panthers","CHI":"Bears","CIN":"Bengals",
         "CLE":"Browns","DAL":"Cowboys","DEN":"Broncos","DET":"Lions","GB":"Packers","HOU":"Texans","IND":"Colts",
         "JAX":"Jaguars","KC":"Chiefs","LA":"Rams","LAC":"Chargers","LV":"Raiders","MIA":"Dolphins","MIN":"Vikings",
         "NE":"Patriots","NO":"Saints","NYG":"Giants","NYJ":"Jets","PHI":"Eagles","PIT":"Steelers","SEA":"Seahawks",
         "SF":"49ers","TB":"Buccaneers","TEN":"Titans","WAS":"Commanders"}

def v(x):
    if x is None or (isinstance(x, float) and math.isnan(x)): return None
    return round(float(x), 3) if isinstance(x, (int, float)) else x

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--game", required=True); a = ap.parse_args()
    df = pd.read_csv(HERE / "output" / f"{a.game}_players.csv")
    home = df[df.is_home == 1].iloc[0]; away = df[df.is_home == 0].iloc[0]
    ts = pd.Timestamp(str(home.kickoff_et))
    when = f"{ts.strftime('%A')}, {ts.month}/{ts.day}, {ts.strftime('%I:%M %p').lstrip('0')} ET"
    keep = df[(df.proj_used >= 0.5) | (df.inj_status == "Out")]
    players = [dict(
        n=r.player, t=r.team, pos=r.pos,
        inj=f"{r.inj_status} ({r.inj_detail}), wk {int(r.inj_report_week)}" if isinstance(r.inj_status, str) else "",
        proj=v(r.proj_used), season=v(r.dk_pts_season_avg), l4=v(r.dk_pts_lN_avg), best=v(r.dk_pts_lN_max),
        snap=v(r.snap_pct_lN), tgt=v(r.targets_pg), ts=v(r.target_share_lN), car=v(r.carries_pg),
        rz=None if v(r.rz_opps_lN) is None else int(r.rz_opps_lN), pa=v(r.pass_att_pg), py=v(r.pass_yds_pg),
        dk=v(r.dk_salary_flex), flags=r.flags if isinstance(r.flags, str) else "",
        dr=v(getattr(r, "depth_rank", None)),
        # scoring-event model (event_model.py): shown behind a tap as "How he scores"
        ev=None if v(getattr(r, "proj_events", None)) is None else dict(
            proj=v(r.proj_events), lo=v(r.floor_events), hi=v(r.ceil_events), p100=v(r.p100_events),
            ptd=v(getattr(r, "p_td_events", None)), tds=v(r.ev_tds), tgt=v(r.ev_targets),
            rec=v(r.ev_catch_pts), car=v(r.ev_carries), att=v(r.ev_pass_att), yds=v(r.ev_yards_pts),
            td=v(r.ev_td_pts), bonus=v(r.ev_bonus_pts), neg=v(r.ev_neg_pts), kick=v(r.ev_kick_pts),
            dst=v(r.ev_def_pts))) for r in keep.itertuples()]
    rpath = HERE / "output" / f"{a.game}_reasons.json"
    reasons = json.load(open(rpath)) if rpath.exists() else None
    # optional game-day notes: weather snapshot and extra things to check
    gpath = HERE / "output" / f"{a.game}_gameday.json"
    gameday = json.load(open(gpath)) if gpath.exists() else None
    # auto-scratch: the last ESPN status check (fetch_status.py), shown on the Late news and
    # Inactives steps so nobody has to wonder whether it ran
    spath = HERE / "output" / f"{a.game}_status.json"
    auto = None
    if spath.exists():
        st = json.loads(spath.read_text())
        hit = keep[keep.inj_status.eq("Out") & keep.inj_detail.astype(str).str.startswith("ESPN")]
        auto = dict(checked=st.get("checked"), source=st.get("source", "ESPN"),
                    out=hit.sort_values("dk_pts_season_avg", ascending=False).player.tolist())
    data = dict(game=dict(id=a.game, home=home.team, away=away.team, homeName=TEAMS.get(home.team, home.team),
                          awayName=TEAMS.get(away.team, away.team), when=when, kickoff=ts.tz_localize("America/New_York").isoformat(), spread=v(home.spread), total=v(home.total),
                          homeImp=v(home.team_implied_total), awayImp=v(home.opp_implied_total),
                          asof=f"Data through week {int(home.data_through_week)}, depth chart as of {str(home.depth_chart_as_of)[:10]}."),
                players=players, reasons=reasons, gameday=gameday, auto=auto, pattern=wp.derive(),
                settings=json.loads((HERE / "settings.json").read_text()) if (HERE / "settings.json").exists() else {})
    # "built" is when the data last actually changed, so reruns with nothing new don't republish.
    GAMES.mkdir(exist_ok=True)
    dpath = GAMES / f"{a.game}.json"
    prev = json.loads(dpath.read_text()) if dpath.exists() else {}
    prev_built = prev.pop("built", None)
    data["built"] = prev_built if prev == data and prev_built else \
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dpath.write_text(json.dumps(data, ensure_ascii=False))
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = (HERE / "web" / "template.html").read_text().replace("/*DATA*/null", js)
    (GAMES / f"{a.game}.html").write_text(html)
    print(f"Wrote games/{a.game}.html with {len(players)} players")

if __name__ == "__main__":
    main()
