# Showdown data pipeline (step 1)

One command builds a clean per-game player table for DraftKings Showdown Captain Mode
(one game, $50k cap, Captain = 1.5x points and 1.5x salary). The CSV is the input for the
later Google Sheet and webpage.

```
pip install -r requirements.txt
python build_slate.py --list-week 15                 # find the game id
python build_slate.py --game 2026_15_NE_KC            # build the table
```

Output: `output/<game_id>_players.csv`, one row per player plus one row per DST.
Downloads are cached for 6 hours in `~/.cache/showdown-pipeline` (`--max-age-hours` to change).

## Sources

| Data | Source | Free? | Automatic? | Notes |
|---|---|---|---|---|
| Schedule, spread, over/under, moneylines | nflverse `schedules/games.csv` | Yes | Yes | Implied team totals are computed: favorite = (total + spread) / 2. Lines refresh a few times a week; rerun close to kickoff. |
| Weekly player stats (yards, TDs, targets, carries, air yards, target share, kicking) | nflverse `stats_player_week_<season>.csv` | Yes | Yes | DK points are computed from these with full DK scoring, including the 300/100-yard bonuses. |
| Snap share | nflverse `snap_counts_<season>.csv` (from Pro Football Reference) | Yes | Yes | |
| Red-zone and goal-line opportunities | nflverse play-by-play parquet | Yes | Yes | Carries + targets inside the 20 and inside the 10. |
| Injury report | nflverse `injuries_<season>.csv` | Yes | Yes | Only as fresh as the league's practice reports (see timing below). |
| Depth chart | nflverse `depth_charts_<season>.csv` (ESPN) | Yes | Yes | Updated daily. Decides who is in the table. |
| **DraftKings salaries** | FullTime Fantasy's free DK page (`fetch_salaries.py`), or DraftKings → Export to CSV | Yes | **Yes** (FullTime), manual export optional | `fetch_salaries.py --game <id>` writes `data/DKSalaries_auto.csv` (FLEX + 1.5x CPT rows, real DK player IDs). Covers the ~20 fantasy-relevant players only. A manual `data/DKSalaries.csv` wins when its teams match the game. |
| Outside projections | Any site, pasted as `data/projections.csv` (`name,team,proj`) | Varies | **No, manual, optional** | If present, used instead of the baseline. |
| Weather | none yet | | | Gap: nflverse fills temp/wind only after the game. |

## Weekly routine

1. **Early week:** run `--list-week N`, pick the game, run `--game`. You get lines, usage and a baseline projection right away.
2. **When DK posts the Showdown** (usually early in game week): run `python fetch_salaries.py --game <id>`
   then rerun (the GitHub Action does both every hour). For DK's full pool instead, open the Showdown contest
   on DraftKings, click **Export to CSV** on the lineup page, save it as `data/DKSalaries.csv`, rerun. Salary and value
   columns fill in, and anyone DK lists who is outside the depth-chart cut gets added with salary only.
3. **After the final injury report** (for a Monday game, typically Saturday) and again on game day: rerun.
   Players ruled Out on the current week's report get a projection of 0.

## Columns worth knowing

- `proj_baseline`: a deliberately simple, transparent number: 60% last-4-games DK average + 40% season
  average, scaled by Vegas implied total vs. the team's season scoring average (capped 0.7 to 1.3).
  Halved if the player has not played in the last 4 team games. DST = its average sacks/turnovers/TDs
  plus the points-allowed tier for the opponent's implied total. This is a starting point, not a model.
- `proj_used` = outside projection if given, else baseline. `proj_cpt` = 1.5x that.
- `value_flex` / `value_cpt`: projected points per $1,000 of salary.
- `inj_current`: `yes` if the injury entry is from this game's week, `stale` if it is from an earlier week
  (shown for context; does not zero the projection).
- `*_lN` columns cover the last N games each team played (`--lookback`, default 4).
- `flags`: plain-English warnings (stale injury, few recent games, QB change).

## Gaps and caveats

- **No free projection feed reachable here.** FantasyPros/RotoGrinders/etc. would need to be pasted in by hand.
  The baseline is honest but crude: it does not know about game script, matchup, or a new QB.
- **DK salaries come from a third party.** DK's own site and API aren't used. FullTime Fantasy's page is free
  through the 2026 season, its robots.txt allows it, and it publishes no terms we could find; the fetch is two
  requests per hourly run. If that page changes shape or goes away, `fetch_salaries.py` prints why and skips,
  and the manual export or tap-to-edit prices still work. Test offline with
  `python fetch_salaries.py --game 2026_14_PIT_JAX --html tests/fulltime_pit_jax.html`.
- **DST points allowed** uses the opponent's final score, which slightly differs from DK's rule (DK excludes
  points the defense didn't give up, like pick-sixes thrown by its own offense).
- **Weather** is not pulled yet.
- Name matching to DK uses name + team; odd spellings may need a manual fix (unmatched DK players show the
  flag `not on depth chart cut; no stats pulled`).

## Pick page (step 3)

`python build_page.py --game <game id>` bakes the game's CSV (and optional `output/<game id>_reasons.json`
of hand-written one-line reasons) into `../games/<game>.html`, the phone-friendly page with ranked picks, the
lineup builder, the GPP optimizer and the captain-swap helper. Republish that file as the artifact.
The page can also load a pipeline CSV and a DraftKings salary export directly from its "Load another game"
section, without rebuilding.
