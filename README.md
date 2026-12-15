# Phelan’s Phantasy Phootball

A phone-friendly pick sheet and lineup builder for **DraftKings Showdown Captain Mode**
(one NFL game, $50k cap, Captain = 1.5x points and 1.5x salary).

**Live page:** https://savarsa530.github.io/phelan-fantasy/

**New here?** Read the [Quick Start](QUICKSTART.md).

The home page lists every game we're playing. Tap one to open its own pick page. Each game page has ranked picks with reasons, a lineup builder that keeps you under the cap,
a tournament (GPP) optimizer that favors ceiling and stacks, and a captain-swap helper for
when a lineup is a few hundred dollars over. Lineups are saved in your own browser, one per game, and the
home page shows where each one stands. Every page has an **All games** link and a 🌙/☀️ switch at the top.

## Updating it each week

The home page is `index.html` at the top of this repo; each game's page is `games/<game id>.html`.
A GitHub Action (`.github/workflows/rebuild.yml`) rebuilds them, so there's usually nothing to run by hand.

**It rebuilds by itself** (every game in `pipeline/games.txt` that hasn't kicked off yet; once a game starts, its page is frozen):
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
DraftKings salary page at FullTime Fantasy and fills in every price for each game in `games.txt`.
That page lists the ~20 players worth rostering, not DK's whole pool, so anyone deeper keeps an
"est." price. Nothing to do unless you want DK's full list; then upload the export:

1. On DraftKings (easiest on a computer), open the Showdown contest for the game → **Export to CSV**.
   The download is named `DKSalaries.csv` (or `DKSalaries (2).csv` and so on, that's fine).
2. In this repo, open the `pipeline/data` folder → **Add file** → **Upload files**, drop in
   the export(s), and click **Commit changes**. You can upload several games' exports at once:
   each game uses the file whose two teams match it, so the names don't matter.
3. Those game pages rebuild with real salaries. The "est." tags and the placeholder banner go away.

<a id="add-a-game"></a>
### Add a game (or take one off)

1. Find the game id: it's `<season>_<week>_<away>_<home>`, like `2026_16_DAL_PHI`.
   Running `python pipeline/build_slate.py --list-week 16` prints them.
2. Edit `pipeline/games.txt` on GitHub (pencil icon), add the id on its own line, and commit.
   Delete a line to take a game off the home page. Finished games can stay; they move under **Finished games**.
3. Within a few minutes the game shows up on the home page. Salaries fill in by themselves within an hour
   of DK posting them, or right away if you upload the DK export (see above). Until then, salaries are estimates.
4. Optional: add `pipeline/output/<game id>_reasons.json` with one-line reasons (`{"Player Name": "reason"}`).
   Players without one get a reason written from their numbers.

### Run it on your own computer (optional)

Needs Python 3.10+.

```
cd pipeline
pip install -r requirements.txt
python build_slate.py --game 2026_15_NE_KC   # once per game in games.txt
python build_page.py --game 2026_15_NE_KC    # writes ../games/2026_15_NE_KC.html and .json
python build_hub.py                          # writes ../index.html, the games list
```

Or ask Claude in the project thread to do any of this.

## What's in here

| Path | What it is |
|---|---|
| `index.html` | Home page: the list of games (built by `pipeline/build_hub.py` from `pipeline/web/hub.html`). |
| `games/<id>.html` | One game's pick page (self-contained: data is baked in). |
| `games/<id>.json` | The same data on its own, read by that page's Refresh button and by the home page. |
| `site.js` | The shared top bar on every page: **All games** link and the 🌙/☀️ switch. |
| `pipeline/games.txt` | Which games get pages, one id per line. |
| `.github/workflows/rebuild.yml` | The automatic rebuild. |
| `pipeline/build_slate.py` | Pulls free nflverse data (lines, usage, injuries, depth charts) into one CSV per game. |
| `pipeline/build_page.py` | Bakes a game's CSV and reasons into `pipeline/web/template.html`, writing `games/<id>.html`. |
| `pipeline/output/` | Per-game CSVs and reasons. |
| `pipeline/data/` | Manual inputs: DraftKings exports `DKSalaries*.csv`, any number of games (each wins over the automatic copy for the game whose teams it matches), optional `projections.csv`. |
| `pipeline/README.md` | Data sources, columns, and known gaps. |

Projections are a simple, transparent baseline, not a model. This is a planning aid, not advice.
