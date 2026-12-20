# DraftKings NFL Showdown Captain Mode: official rules and scoring

Copied from DraftKings' rules page (pasted by Steph, 12/19/2026). This is the source of truth for every
scoring number in the pipeline. If DK changes a value, change it here first, then in the code listed at
the bottom.

## Lineup

- 6 players: 1 Captain (CPT) + 5 FLEX. Any position can fill any slot (QB, WR, RB, TE, K, DST).
- Must include players from **both teams**.
- Salary cap **$50,000**.
- The Captain scores **1.5x** the normal points for every stat and costs more salary than the same player at FLEX.
- A player can't be both Captain and FLEX in the same lineup.
- Each player locks at his team's scheduled kickoff. If a game starts early, players lock when DK's feed shows it began; swaps made after the real start get the lineup disqualified and refunded.

## Offense (QB, RB, WR, TE)

| Stat | Points |
|---|---|
| Passing TD | +4 |
| Passing yards | +1 per 25 (+0.04/yd) |
| 300+ yard passing game | +3 |
| Interception thrown | -1 |
| Rushing TD | +6 |
| Rushing yards | +1 per 10 (+0.1/yd) |
| 100+ yard rushing game | +3 |
| Receiving TD | +6 |
| Receiving yards | +1 per 10 (+0.1/yd) |
| 100+ yard receiving game | +3 |
| Reception | +1 |
| Punt / kickoff / FG return for TD | +6 |
| Fumble lost | -1 |
| 2-point conversion (pass, run or catch) | +2 |
| Offensive fumble recovery TD | +6 |

## Kicker

Kickers score only for extra points and field goals made. Non-kickers never score for these. Misses cost nothing.

| Stat | Points |
|---|---|
| Extra point | +1 |
| FG 0-39 yards | +3 |
| FG 40-49 yards | +4 |
| FG 50+ yards | +5 |

## Defense / Special Teams (DST)

| Stat | Points |
|---|---|
| Sack | +1 |
| Interception | +2 |
| Fumble recovery | +2 |
| Punt / kickoff / FG return for TD | +6 |
| Interception return TD | +6 |
| Fumble recovery TD | +6 |
| Blocked punt or FG return TD | +6 |
| Safety | +2 |
| Blocked kick | +2 |
| 2-point conversion / extra-point return | +2 |
| 0 points allowed | +10 |
| 1-6 points allowed | +7 |
| 7-13 points allowed | +4 |
| 14-20 points allowed | +1 |
| 21-27 points allowed | 0 |
| 28-34 points allowed | -1 |
| 35+ points allowed | -4 |

**What counts as points allowed:** rushing TDs, passing TDs, offensive fumble recovery TDs, punt return TDs,
kick return TDs, FG return TDs, blocked FG TDs, blocked punt TDs, 2-point conversions, 2-point
conversion / extra-point returns, extra points and field goals.

So interception return TDs, fumble return TDs by the defense, and safeties are **not** points allowed,
even though they count on the scoreboard.

A DST also gets a fumble recovery when its own offense recovers a fumble by the opposing defense (after a turnover).

## Player pool

All players expected on the active roster for the game. DK can add players up to 24 hours before lock,
which can make an existing lineup invalid (DK emails entrants). Positions are DK's call.

## Cancelled, postponed, suspended games

- Cancelled, or postponed to outside the Scoring Period: all contests refunded.
- Rescheduled inside the Scoring Period: the game stays in.
- Scoring Period: from the first scheduled kickoff to 11:59 PM ET on the first Wednesday after the last game.
- DK uses official NFL stats only. If a Showdown game is suspended and doesn't resume within the Scoring
  Period: suspended in the first half means a refund; at halftime or later means paid as scored.

## Where the pipeline uses these numbers

- `build_slate.py`: `dk_points()` (offense and kicker), `pa_points()` (points-allowed tiers),
  `dst_weeks()` (DST stats and which points don't count as allowed). Used for past games and the baseline projection.
- `grade_game.py`: `actual_points()` grades finished games with the same three functions.
- `event_model.py`: the scoring-event model multiplies expected counts by these same values.
- `web/template.html`: the "How Showdown scores" card, the $50,000 cap, the 1.5x Captain and the both-teams check.
- `grade_game.py`, `winners_pattern.py`, `contest_standings.py`: lineup math (1.5x Captain, $50,000 cap, both teams).

## Known small gaps (rare plays, left out on purpose)

- The scoring-event model doesn't simulate 2-point conversions or return TDs for individual players
  (about one successful 2-pointer every 10 team-games this season). The baseline model and the grader do count them.
- nflverse doesn't say whether a defensive TD came on a blocked kick (which DK does count as allowed).
  We treat every defensive TD as not allowed. This is a handful of plays a season.
