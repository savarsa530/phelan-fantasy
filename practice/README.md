# Practice log: are the picks any good?

The goal is to get good at the basics before spending money on tools. Each practice game gets graded the
same way, so after a few weeks we know whether the sheet helps and where it misses.

## The method

**Before kickoff (lock your answers in)**
1. Build the game: `python pipeline/build_slate.py --game <id>` (add DK salaries if you have them).
2. Freeze it: `python pipeline/grade_game.py --freeze <id>`. This saves the exact projections we'd use.
3. Write down the lineup(s) in `practice/<id>/lineups.csv`, using player names as the page shows them:
   ```
   label,cpt,flex1,flex2,flex3,flex4,flex5
   Page pick,Patrick Mahomes,Travis Kelce,Kenneth Walker III,...
   Nicole,...
   ```
   A practice lineup can be on paper only. No money needs to go in.

**After the game (the next morning, when nflverse posts the stats)**
4. Grade it: `python pipeline/grade_game.py --grade <id>`. It writes `practice/<id>/grade.md` and adds a row
   to `practice/scorecard.csv`.
5. If anyone played the game for real, upload the contest's final standings (next section). That fills in
   `contest.csv`, real ownership and the winning lineups by itself.

## Uploading the DraftKings contest standings (one file does it all)

On the DraftKings website, open the finished contest and use **Export Lineups to CSV**. You get
`contest-standings-<number>.csv` (sometimes zipped). Upload it, as is, to `pipeline/data/` (same place as the
salary files) or to `practice/<game id>/`. The hourly rebuild (`pipeline/contest_standings.py --auto`) then:

- works out which game it is from the players' names and moves it into `practice/<game id>/`
- writes `ownership.csv` with every player's real % drafted (Captain + FLEX, and each separately) and DK points
- logs the top 5 different lineups in `lineups.csv` as "Contest winner" / "Top-5 leader" rows (these feed the
  winners' pattern), replacing any winner rows typed in by hand. Our own rows are kept.
- adds the field to `contest.csv`: entries, winning score, and the score it took to finish top 1/10/25/50%.
  If Steph's or Nicole's exact lineup is in the standings, their place is filled in.
- writes `field.json` and an "Against the real field" section in `grade.md`: each of our lineups (model picks,
  the winners' pattern test, human picks, listed apart) scored with DK's own points, and where it would have
  finished among the real entries.

A file saved while the game is still on (anyone with time left) is skipped: only the final standings count.
Run it by hand with `python pipeline/contest_standings.py <file> [--game <id>]`.

## Money: what we paid and what we won (`money.csv`)

The home page scoreboard ("How we're doing") tallies entry fees and winnings from `practice/money.csv`, one row
per real entry. DraftKings' standings file doesn't include prize money, so this part is typed in by hand:

```
game_id,player,contest_id,entry_fee,won,note
2026_15_SF_LAC,Nicole,198824629,1,0,
```

Leave `won` empty until you know it (the page shows "Not logged"); put `0` for an entry that didn't cash. A free
ticket is `entry_fee` 0 with a note. Everything else on the scoreboard (field size, winning score, each lineup's
points and place) comes from the contest standings upload above, so nothing else needs typing.

## What gets measured

| Measure | What it tells us | Good looks like |
|---|---|---|
| Average miss (MAE) | How far off each player's projection was, in DK points | Lower than the benchmark |
| Benchmark | Same measures for the laziest projection, each player's season average | We should beat it every week |
| Rank agreement (Spearman) | Did we put the players in the right order? Order matters more than exact points | Above about 0.6 |
| Top-6 overlap | How many of our top 6 projected players finished top 6 | 4 or more |
| Top projected player's finish | Was our natural captain actually the best player? | Top 3 |
| Lineup % of best | Our lineup's real points as a share of the best possible lineup in hindsight | Only meaningful with DK salaries saved |

One game tells us almost nothing. Football has huge week-to-week swings, so read the scorecard after six or
more games, and change the method only when a pattern repeats.

## Starting point: Week 14 backtest (14 games, built 12/14/2026)

These were rebuilt after the fact with only stats from before each game, but with today's depth chart and
injury table, so they are a little flattering. No DK salaries, so the lineup column is not meaningful yet.

- Average miss: **4.5 DK pts** per player (benchmark 4.9). Beat the benchmark in **14 of 14** games.
- Rank agreement: **0.61** on average (benchmark 0.55). Better order than the benchmark in **12 of 14**.
- Top-6 overlap: **3.4 of 6** on average.
- Our top projected player finished #1 in 5 of 14 games and top 3 in 8 of 14.
- Worst games were the surprises: IND 27 @ PHI 0 and CHI @ MIA. The baseline can't see a blowout coming.

So the simple baseline is a real but small improvement over "just use season averages". It is a floor to
beat, not a finished model.

## Learning from winning lineups

For each game, add the contest winner's (or leader's) lineup to `lineups.csv` with a label containing
"winner" or "leader". `pipeline/lineup_tags.py` tags every lineup with captain position and team, the
favorite-underdog split, kicker/defense count, salary left, and obvious vs off-the-radar picks. The Test runs
page sums the winners up next to the research priors and next to our own lineups.

Real ownership isn't free, so "obvious" means in the model's top 6 projected players. If you save the
DraftKings "% drafted" numbers as `practice/<game>/ownership.csv` (`player,own_pct`), real ownership is used
instead (obvious = 20%+ drafted, off-the-radar = under 10%; players not in the file use the stand-in).

Treat the summary as hints until there are a good number of games behind it.

## Winners' pattern lineup (a test running next to the model)

`pipeline/winners_pattern.py` reads every logged winner (label contains "winner" or "leader") and turns
what most of them share into rules: Captain position, Captain from the favored team, kicker, defense. A
rule switches on when at least 60% of winners share it, and only once 3 or more winners are logged. Inside
the rules it takes the highest projection under the cap. The rules are re-derived on every rebuild, so
logging more winners (aim for the top 5 of each contest) updates them with no code change.

- Every game page shows it as "Test lineup: winners' pattern", apart from the model's suggested lineups.
- The hourly rebuild freezes each game about an hour before kickoff (`grade_game.py --auto`) and writes
  this lineup into `lineups.csv` as its own entry, then grades the game once stats post the next day.
  Its points sit next to "Top-projection lineup" in `grade.md` and on the Test runs page.
- The game being graded never feeds its own rules (`derive(exclude_game=...)`).
