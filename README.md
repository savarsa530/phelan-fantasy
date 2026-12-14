# Phelan’s Phantasy Phootball

A phone-friendly pick sheet and lineup builder for **DraftKings Showdown Captain Mode**
(one NFL game, $50k cap, Captain = 1.5x points and 1.5x salary).

**Live page:** https://savarsa530.github.io/phelan-fantasy/

**New here?** Read the [Quick Start](QUICKSTART.md).

The page has ranked picks with reasons, a lineup builder that keeps you under the cap,
a tournament (GPP) optimizer that favors ceiling and stacks, and a captain-swap helper for
when a lineup is a few hundred dollars over. Lineups you build are saved in your own browser.

## Updating it each week

The live page is `index.html` at the top of this repo. A GitHub Action
(`.github/workflows/rebuild.yml`) rebuilds it, so there's usually nothing to run by hand.

**It rebuilds by itself:**
- every hour, which picks up new injury reports and Vegas lines;
- whenever any of the files below change on GitHub.

It only republishes when the data actually changed. The page shows **Data updated** with the time, and its
**Refresh data** button (or just reopening the tab) pulls the newest version without a reload.

Late scratches (a player sick the morning of the game) can beat the free injury feed. For those, tap
**Mark out (late scratch)** on the player: he drops out of your lineup and the suggested lineups, on your phone only.

Each rebuild shows up on the live page a minute or two after it finishes. You can also start one by hand:
**Actions** tab → **Rebuild picks page** → **Run workflow**.

### Real DraftKings salaries (automatic, once they post)

DraftKings usually posts a week's salaries between Sunday night and Tuesday of game week.
The hourly rebuild now picks them up on its own: `pipeline/fetch_salaries.py` reads the free
DraftKings salary page at FullTime Fantasy and fills in every price for the game in `game.txt`.
That page lists the ~20 players worth rostering, not DK's whole pool, so anyone deeper keeps an
"est." price. Nothing to do unless you want DK's full list; then upload the export:

1. On DraftKings (easiest on a computer), open the Showdown contest for the game → **Export to CSV**.
   The download is named `DKSalaries.csv`.
2. In this repo, open the `pipeline/data` folder → **Add file** → **Upload files**, drop in
   `DKSalaries.csv` (replace the old one), and click **Commit changes**.
3. The page rebuilds with real salaries. The "est." tags and the placeholder banner go away.

### Switch to next week's game

1. Find the game id: it's `<season>_<week>_<away>_<home>`, like `2026_16_DAL_PHI`.
   Running `python pipeline/build_slate.py --list-week 16` prints them.
2. Edit `pipeline/game.txt` on GitHub (pencil icon), put the new id on the only line, and commit.
3. Salaries fill in by themselves within an hour of DK posting them (see above). Until then, salaries are placeholders.
4. Optional: add `pipeline/output/<game id>_reasons.json` with one-line reasons (`{"Player Name": "reason"}`).
   Players without one get a reason written from their numbers.

### Run it on your own computer (optional)

Needs Python 3.10+.

```
cd pipeline
pip install -r requirements.txt
python build_slate.py --game $(cat game.txt)
python build_page.py --game $(cat game.txt)
cp web/index.html ../index.html
```

Or ask Claude in the project thread to do any of this.

## What's in here

| Path | What it is |
|---|---|
| `index.html` | The live page (self-contained: data is baked in). |
| `data.json` | The same data on its own, read by the page's Refresh button. |
| `pipeline/game.txt` | Which game the page is built for. |
| `.github/workflows/rebuild.yml` | The automatic rebuild. |
| `pipeline/build_slate.py` | Pulls free nflverse data (lines, usage, injuries, depth charts) into one CSV per game. |
| `pipeline/build_page.py` | Bakes a game's CSV and reasons into `pipeline/web/template.html`. |
| `pipeline/output/` | Per-game CSVs and reasons. |
| `pipeline/data/` | Manual inputs: `DKSalaries.csv` (wins over the automatic copy when its teams match the game), optional `projections.csv`. |
| `pipeline/README.md` | Data sources, columns, and known gaps. |

Projections are a simple, transparent baseline, not a model. This is a planning aid, not advice.
