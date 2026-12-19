# Baseline vs scoring-event projections (first look, 12/18/2026)

**Baseline** = past DK points, blended recent/season, scaled by the Vegas implied total (what the pages use today).
**Scoring-event** = `pipeline/event_model.py`: expected count of each DK scoring type x its points, from each
player's own usage and efficiency, the team's expected volume and the Vegas line.

Both were rebuilt for every finished game as if before kickoff (stats from earlier weeks only). Both use
*today's* depth chart and injury table, so older weeks are less trustworthy: a QB who started in week 5 but
not now is missing from the week-5 rebuild. That hurts the event model more, because it hands all of a team's
passing to whoever is QB1 today.

## Weeks 10-15 (73 games; today's depth chart is close to right)

| Measure | Baseline | Scoring-event | Event model better in |
|---|---|---|---|
| Average miss (MAE, DK pts per player, lower is better) | 4.73 | **4.23** | 59 of 73 games |
| Bias (+ = projected too low) | -0.63 | +0.17 | |
| Rank agreement (Spearman, higher is better) | 0.552 | **0.627** | 58 of 73 games |
| Top-6 overlap (of 6) | 3.12 | 3.29 | 24 of 73 (ties 36) |
| Top projected player finished top 3 | 55% | 51% | |
| Ceiling beaten (target about 15%) | 19% | 18% | |
| Top-projection lineup, actual pts (no cap unless salaries) | 94.2 | 98.2 | 38 of 73 (ties 5) |

Average miss by position: QB 6.60 -> 4.86, RB 4.97 -> 4.58, WR 4.97 -> 4.64, TE 3.36 -> 3.02, K 3.80 -> 3.66, DST 4.11 -> 3.97.
Ceiling beaten by position (baseline -> event): DST 27% -> 16%, K 21% -> 16%, QB 13% -> 18%, RB 18% -> 20%, TE 17% -> 16%, WR 20% -> 20%.

Games with real DK salaries ($50k cap):

| Game | Baseline lineup (CPT, actual pts) | Scoring-event lineup (CPT, actual pts) |
|---|---|---|
| 2026_14_PIT_JAX | Trevor Lawrence, 80.7 | Jakobi Meyers, 76.6 |
| 2026_15_SF_LAC | Brock Purdy, 90.5 | Eddy Pineiro, 112.0 |

## Weeks 4-9 (88 games; depth chart further out of date)

| Measure | Baseline | Scoring-event |
|---|---|---|
| Average miss (MAE) | 5.20 | 5.01 (better in 49 of 88) |
| Rank agreement | **0.468** | 0.453 (better in 39 of 88) |
| Top-6 overlap | 3.10 | 2.95 |
| Top-projection lineup, actual pts | **89.2** | 85.3 |

Average miss by position: QB 7.37 -> **7.62 (worse)**, RB 5.47 -> 5.23, WR 5.45 -> 5.11, TE 4.13 -> 3.66, K 4.15 -> 4.09, DST 3.85 -> 3.70.

## Reading it

- Recent weeks: the event model is clearly better on misses and on ordering players, in about 4 of every 5 games.
- Earlier weeks: about a draw overall. It is still better at every position except QB, where it is worse. That
  fits the depth-chart problem above, but that explanation is a guess until live games confirm it.
- Lineups: mixed. 98 vs 94 points recently, 85 vs 89 earlier. Lineup points swing on one or two touchdowns, so
  this is the least settled measure.
- Ceilings: the event model's 85th percentile lands near the 15% target for defenses and kickers, where the
  baseline's ceiling is too low. Its QB ceiling is a bit too low.
- Not switched on for picks. `settings.json` `event_model.use_for_picks` stays false until the live, frozen
  games (starting with NE @ KC) agree. Every graded game now reports both models side by side.

## Where DK points come from (2026 regular season, share of each position's points)

| Position | Yards | Catches | Touchdowns | Bonuses | INT / fumbles | Kicks |
|---|---|---|---|---|---|---|
| QB | 62% (53% passing, 9% rushing) | 0% | 40% (34% passing, 6% rushing) | 3% | -5% | |
| RB | 55% (41% rushing, 14% receiving) | 19% | 24% | 3% | -1% | |
| WR | 47% | 34% | 17% | 3% | 0% | |
| TE | 40% | 39% | 21% | 1% | 0% | |
| K | | | | | | 75% field goals, 25% extra points |

How often (players with real usage): a QB throws or runs for a TD in 82% of games; an RB scores in 34%,
a WR in 29%, a TE in 31%. 100-yard / 300-yard bonuses: QB 18%, WR 13%, RB 10%, TE 4%.

Rerun with `python pipeline/compare_models.py --weeks 10-15` (or `--games <ids>`).
