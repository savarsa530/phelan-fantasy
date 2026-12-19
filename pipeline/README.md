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
nflverse tables load through `nflreadpy`, nflverse's official Python loader (same files as the R `nflverse` package), with a direct GitHub-release download as the fallback. Both are cached for 6 hours in `~/.cache/showdown-pipeline` (`--max-age-hours` to change).

## Sources

| Data | Source | Free? | Automatic? | Notes |
|---|---|---|---|---|
| Schedule, spread, over/under, moneylines | nflverse `schedules/games.csv` | Yes | Yes | Implied team totals are computed: favorite = (total + spread) / 2. Lines refresh a few times a week; rerun close to kickoff. |
| Weekly player stats (yards, TDs, targets, carries, air yards, target share, kicking) | nflverse `stats_player_week_<season>.csv` | Yes | Yes | DK points are computed from these with full DK scoring, including the 300/100-yard bonuses. |
| Snap share | nflverse `snap_counts_<season>.csv` (from Pro Football Reference) | Yes | Yes | |
| Red-zone and goal-line opportunities | nflverse play-by-play parquet | Yes | Yes | Carries + targets inside the 20 and inside the 10. |
| Injury report | nflverse `injuries_<season>.csv` | Yes | Yes | Only as fresh as the league's practice reports (see timing below). |
| **Game-day statuses and inactives (auto-scratch)** | ESPN's free league injury list (`fetch_status.py`) | Yes | Yes | One request covers all teams; writes `output/<game>_status.json`. Out, IR, suspended and the 90-minute inactive list (healthy scratches too) zero the projection and give the backup his bump. Inactive tags count only if posted within 4 hours of this kickoff, other tags within 8 days. From 3.5 hours before kickoff the Action runs every 15 minutes for that game, and the lock is refreshed on each run until kickoff. GitHub runs scheduled builds hours apart on busy days (12/19: none between 2:15 and 3:50 PM ET, so the 3:30 inactives missed the build), so each game page also asks ESPN directly from 3.5 hours out, on open, on Refresh and every 5 minutes, with the same rules. Replay test: `python fetch_status.py --game 2026_15_SF_LAC --json tests/espn_injuries_sf_lac.json`. |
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
   Players ruled Out on the current week's report get a projection of 0. On game day this is automatic:
   ESPN's statuses (including the inactive list 90 minutes before kickoff) are pulled every 15 minutes
   from 3.5 hours out.

## Scoring-event projection (`event_model.py`)

A second projection built the way serious projections are: for every DraftKings scoring type, the expected
number of times it happens x its points, added up. The counts come from the player's own stats, by position
(QB: pass attempts, completion rate, yards per completion, interception rate, carries; RB: carry share,
goal-line carries, yards per carry, targets; WR/TE: target share, red-zone targets, catch rate, yards per
catch; K: the team's expected field goals and extra points; DST: sacks, takeaways and the points-allowed
tier, half from the defense, half from the opposing offense), the team's expected volume (nudged by the
spread and implied total), and touchdowns from the Vegas implied total. Small samples are pulled toward the
league average. The game is simulated 5,000 times to get a range, not just an average.

Columns: `proj_events` (average), `floor_events` / `ceil_events` (15th / 85th percentile),
`p100_events` (chance of a 100-yard or 300-passing-yard bonus), expected counts (`ev_targets`,
`ev_carries`, `ev_pass_att`, `ev_tds`) and the points by scoring type (`ev_yards_pts`, `ev_catch_pts`,
`ev_td_pts`, `ev_bonus_pts`, `ev_neg_pts`, `ev_kick_pts`, `ev_def_pts`).

Switches in `settings.json` -> `event_model`: `on` writes the columns; `use_for_picks` makes the pages and
lineups use it instead of the baseline (off until it proves itself on live games). `grade_game.py` grades it
beside the pick model, and `python compare_models.py --weeks 10-15` rebuilds finished games and compares
the two (writes `practice/model_compare_latest.md`; the 12/18 first look is `practice/model_compare.md`).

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
- `flags`: plain-English warnings (stale injury, few recent games, QB change, filling in for a starter).
- `ceil`: the "big night" number, max(1.5x projection, midpoint of projection and best of last 4), times
  the position's scale in `settings.json`. Saved at lock so grading can check it.
- `bump_pts` / `fill_for`: points added to a backup because the starter ahead of him was ruled out, and
  whom he's filling in for (see Research features).

## Research features (settings.json)

Three rules from the Showdown research (spec and whiteboard, Dec 17) live in `pipeline/settings.json`.
Each has an `"on"` switch, so a bad week can be undone by setting it to `false` and rebuilding; no code change.

- **Captain rules** (`captain_rules`): from a 163-game study. Total 42 or less: running back captains get a
  small boost (x1.10) and QB captains a small cut (x0.92) in the lineup optimizer. Total 49+: wide receiver
  captains x1.08. Spread over 7: the third model lineup takes another favorite captain instead of the
  underdog. The multipliers are our own judgment; the study gives win shares, not weights. The
  "Copy what's won so far" lineup ignores these rules, so the two can be compared.
- **Backup bump** (`backup_bump`): when a starter is ruled out, the next healthy player at his position on
  the depth chart gets 63% of the starter's projection, capped at the starter's number. The pipeline does
  this only when the starter played 3 of the last 4 games, since a long absence is already in the backup's
  stats. The page's Mark out button always does it.
- **Ceiling check** (`ceiling`): each graded game reports how often players beat their ceiling (target about
  15%). `python grade_game.py --ceiling-check` runs it across every practice game and writes
  `practice/ceiling_check.md`. Change a position's `scale` only after 6+ live graded games agree.

`grade_game.py` also records the total band and whether the hindsight-best captain fit each captain rule
(`total_band`, `cpt_rule_match`, `spread_rule_match` in `practice/scorecard.csv`), plus `ceiling_hit_rate`.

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
