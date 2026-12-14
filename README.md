# Phelan’s Phantasy Phootball

A phone-friendly pick sheet and lineup builder for **DraftKings Showdown Captain Mode**
(one NFL game, $50k cap, Captain = 1.5x points and 1.5x salary).

**Live page:** https://savarsa530.github.io/phelan-fantasy/

The page has ranked picks with reasons, a lineup builder that keeps you under the cap,
a tournament (GPP) optimizer that favors ceiling and stacks, and a captain-swap helper for
when a lineup is a few hundred dollars over. Lineups you build are saved in your own browser.

## Updating it each week

The live page is just `index.html` at the top of this repo. Whatever is committed there is
what everyone sees, usually within a minute or two of the commit.

### Quick way (no code)

1. Open the live page.
2. Scroll to **Load another game** and load a new pipeline CSV and/or the DraftKings salary
   export (from the Showdown contest page, **Export to CSV**).
3. The page rebuilds from those files right in your browser. Nothing is saved to the repo, so
   anyone else opening the link still sees the last committed game.

### Full rebuild (updates the page for everyone)

Needs Python 3.10+.

```
cd pipeline
pip install -r requirements.txt
python build_slate.py --list-week 16          # find the game id, e.g. 2026_16_XXX_YYY
# optional: save DraftKings' Export to CSV as data/DKSalaries.csv for real salaries
python build_slate.py --game 2026_16_XXX_YYY  # writes output/<game>_players.csv
# optional: write one-line reasons in output/<game>_reasons.json ({"Player Name": "reason"})
python build_page.py --game 2026_16_XXX_YYY   # writes pipeline/web/index.html
cp web/index.html ../index.html
cd ..
git add index.html pipeline/output pipeline/data
git commit -m "Week 16: XXX @ YYY"
git push
```

Rerun `build_slate.py` and `build_page.py` after the final injury report and again on game day;
lines and injuries move.

Or ask Claude in the project thread to do the weekly rebuild and push it.

## What's in here

| Path | What it is |
|---|---|
| `index.html` | The live page (self-contained: data is baked in). |
| `pipeline/build_slate.py` | Pulls free nflverse data (lines, usage, injuries, depth charts) into one CSV per game. |
| `pipeline/build_page.py` | Bakes a game's CSV and reasons into `pipeline/web/template.html`. |
| `pipeline/output/` | Per-game CSVs and reasons. |
| `pipeline/data/` | Manual inputs: `DKSalaries.csv`, optional `projections.csv`. |
| `pipeline/README.md` | Data sources, columns, and known gaps. |

Projections are a simple, transparent baseline, not a model. This is a planning aid, not advice.
