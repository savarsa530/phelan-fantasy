#!/usr/bin/env python3
"""
Build tests.html (the "Test runs" page) from the practice/ folder.

Each practice/<game_id>/ folder can hold:
  lineups.csv   lineups locked before kickoff (label,cpt,flex1..flex5)
  notes.md      what we knew at lock: overrides, weather, injuries, alternatives we rejected
  grade.json    written by grade_game.py after the game
  contest.csv   real contest result (optional)
practice/scorecard.csv holds one row per graded game (live and backtest).

Usage: python build_tests_page.py            -> writes ../tests.html
"""
import csv
import html
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PRACTICE = ROOT / "practice"
OUT = ROOT / "tests.html"

e = html.escape


def game_title(gid):
    season, week, away, home = gid.split("_")
    return f"{away} @ {home}", f"Week {int(week)}, {season}"


def read_csv(p):
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def notes_html(text):
    out, items, para = [], [], []

    def flush():
        if para:
            out.append(f"<p>{e(' '.join(para))}</p>")
            para.clear()
        if items:
            out.append("<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>")
            items.clear()

    for line in text.splitlines():
        s = line.strip()
        if not s:
            flush()
        elif s.startswith("- "):
            if para:
                flush()
            items.append(s[2:])
        else:
            if items:
                flush()
            para.append(s)
    flush()
    return "".join(out)


def pct(x):
    return "" if x in (None, "") else f"{float(x):.0%}"


def lineup_block(lu, graded):
    """One lineup: label, total, and its six players."""
    rows = []
    for p in lu["players"]:
        role = '<span class="cp">CPT</span>' if p["cpt"] else ""
        mult = 1.5 if p["cpt"] else 1
        pts = f'{p["actual"] * mult:.1f}' if graded else f'{p["proj"] * mult:.1f}'
        rows.append(f'<li><span class="nm">{role}{e(p["name"])}</span><span class="pt">{pts}</span></li>')
    if graded:
        tot = f'<b>{lu["points"]:.1f} pts</b> <span class="mute">{pct(lu.get("pct"))} of best possible</span>'
    else:
        tot = f'<span class="mute">projected {sum(p["proj"] * (1.5 if p["cpt"] else 1) for p in lu["players"]):.1f}</span>'
    return (f'<div class="lu{" best" if lu["label"] == "Hindsight best" else ""}">'
            f'<div class="luh"><span class="lbl">{e(lu["label"])}</span><span>{tot}</span></div>'
            f'<ul class="pl">{"".join(rows)}</ul></div>')


def frozen_proj(gdir):
    rows = read_csv(gdir / "projections_frozen.csv")
    return {r["player"]: float(r["proj_used"] or 0) for r in rows}


def live_card(gdir):
    gid = gdir.name
    matchup, wk = game_title(gid)
    grade = json.loads((gdir / "grade.json").read_text()) if (gdir / "grade.json").exists() else None
    notes = (gdir / "notes.md").read_text() if (gdir / "notes.md").exists() else ""
    contest = (read_csv(gdir / "contest.csv") or [{}])[0]
    parts = [f'<article class="card" id="{e(gid)}"><div class="ch"><div><h2>{e(matchup)}</h2>'
             f'<div class="mute">{e(wk)}</div></div>']
    if grade:
        parts.append(f'<span class="pill done">Graded</span></div>')
        parts.append(f'<p class="final">Final: <b>{e(grade["final"])}</b></p>')
        ours = [l for l in grade["lineups"] if l["label"] not in ("Hindsight best", "Top-projection lineup")]
        if len(ours) > 1:
            top = max(ours, key=lambda l: l["points"])
            parts.append(f'<p class="win">Best of our lineups: <b>{e(top["label"])}</b> with {top["points"]:.1f} points.</p>')
        lus = ours + [l for l in grade["lineups"] if l["label"] == "Hindsight best"]
        parts.append('<div class="lus">' + "".join(lineup_block(l, True) for l in lus) + "</div>")
        if not grade["salaries"]:
            parts.append('<p class="mute small">No DraftKings prices were saved, so "best possible" ignores the salary cap.</p>')
        better = "better" if grade["mae"] < grade["naive_mae"] else "worse"
        parts.append(
            '<details><summary>How good were the projections?</summary><ul>'
            f'<li>Average miss: <b>{grade["mae"]:.1f} points</b> per player. Just using each player\'s season average '
            f'would have missed by {grade["naive_mae"]:.1f}, so the model was <b>{better}</b>.</li>'
            f'<li>Order of players: {grade["spearman"]:.2f} (1 = perfect order, 0 = random; season average got {grade["naive_spearman"]:.2f}).</li>'
            f'<li>{grade["top6_overlap"]} of the model\'s top 6 players finished in the actual top 6.</li>'
            f'<li>The model\'s top player, {e(grade["top_proj"])}, finished <b>#{grade["top_proj_finish"]}</b>.</li>'
            '</ul><p class="small"><b>Biggest misses</b></p><ul>'
            + "".join(f'<li>{e(m["player"])} ({e(m["team"])} {e(m["pos"])}): expected {m["proj"]:.1f}, scored {m["actual"]:.1f}</li>'
                      for m in grade["misses"]) + "</ul></details>")
    else:
        parts.append('<span class="pill lock">Locked, waiting for results</span></div>')
        proj = frozen_proj(gdir)
        lus = []
        for r in read_csv(gdir / "lineups.csv"):
            names = [r["cpt"]] + [r[f"flex{i}"] for i in range(1, 6)]
            lus.append(dict(label=r["label"], players=[dict(name=n, cpt=i == 0, proj=proj.get(n, 0), actual=0)
                                                        for i, n in enumerate(names)]))
        parts.append('<div class="lus">' + "".join(lineup_block(l, False) for l in lus) + "</div>")
        parts.append('<p class="mute small">Numbers are the model\'s projections. Real points appear the morning after the game.</p>')
    if contest:
        bits = [f"{k.replace('_', ' ')}: {v}" for k, v in contest.items() if v]
        parts.append('<p class="contest"><b>Contest:</b> ' + e("; ".join(bits)) + "</p>")
    if notes:
        parts.append(f'<details><summary>Notes at lock</summary><div class="notes">{notes_html(notes)}</div></details>')
    parts.append("</article>")
    return "".join(parts)


def main():
    dirs = sorted([d for d in PRACTICE.iterdir() if d.is_dir() and (d / "lineups.csv").exists()],
                  key=lambda d: d.name, reverse=True)
    cards = "".join(live_card(d) for d in dirs) or '<p>No practice games yet.</p>'
    sc = read_csv(PRACTICE / "scorecard.csv")
    bt = [r for r in sc if r.get("mode") == "backtest"]
    live = [r for r in sc if r.get("mode") == "live"]

    def avg(rows, k):
        v = [float(r[k]) for r in rows if r.get(k)]
        return sum(v) / len(v) if v else None

    summary = ""
    if live:
        wins = sum(float(r["mae"]) < float(r["naive_mae"]) for r in live if r.get("naive_mae"))
        summary = (f'<p>Live games graded: <b>{len(live)}</b>. Average miss {avg(live, "mae"):.1f} points per player; '
                   f'the model beat plain season averages in {wins} of {len(live)}.</p>')
    else:
        summary = "<p>No live games graded yet. The first one fills in the morning after kickoff.</p>"
    bt_rows = "".join(
        f'<tr><td>{e(r["final"])}</td><td>{float(r["mae"]):.1f}</td><td>{float(r["naive_mae"]):.1f}</td>'
        f'<td>{r["top6_overlap"]} of 6</td><td>#{r["top_proj_finish"]}</td></tr>' for r in bt)
    bt_block = ""
    if bt:
        wins = sum(float(r["mae"]) < float(r["naive_mae"]) for r in bt)
        bt_block = (f'<details><summary>Replay of last week ({len(bt)} games, no money)</summary>'
                    f'<p class="small">Rebuilt after the fact using only stats from before each game. '
                    f'Average miss {avg(bt, "mae"):.1f} vs {avg(bt, "naive_mae"):.1f} for season averages; '
                    f'the model was closer in {wins} of {len(bt)} games.</p>'
                    '<div class="tw"><table><thead><tr><th>Final</th><th>Model miss</th><th>Season avg miss</th>'
                    f'<th>Top 6 right</th><th>Model\'s #1 finished</th></tr></thead><tbody>{bt_rows}</tbody></table></div></details>')
    page = TEMPLATE.replace("{{CARDS}}", cards).replace("{{SUMMARY}}", summary).replace(
        "{{BACKTEST}}", bt_block)
    OUT.write_text(page, encoding="utf-8")
    print(f"Wrote {OUT} ({len(dirs)} practice games)")


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Test runs</title>
<meta name="theme-color" content="#0a2246">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&family=Barlow:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{color-scheme:light dark;
--bg:light-dark(#eef1f6,#070f1e);--card:light-dark(#ffffff,#0f1b31);--ink:light-dark(#0b1a30,#e9eef6);--mute:light-dark(#525f76,#a3afc3);
--line:light-dark(#d4dae5,#24344f);--navy:#0a2246;--chalk:#ffffff;--acc:#c8102e;--silver:#b0b7bc;--good:light-dark(#17723f,#7fdc9f)}
*{box-sizing:border-box;min-width:0}
html,body{margin:0}
body{background:var(--bg);color:var(--ink);font:16px/1.5 Barlow,system-ui,sans-serif}
h1,h2{font-family:"Barlow Condensed",Barlow,sans-serif;line-height:1.05;margin:0}
h1{font-size:clamp(34px,7vw,52px);font-weight:800}
h2{font-size:26px;font-weight:800}
a{color:inherit}
.band{padding:clamp(20px,4vw,40px) max(4vw,16px)}
.wrap{max-width:900px;margin:0 auto}
.hero{background:var(--navy) repeating-linear-gradient(90deg,transparent 0 calc(10% - 2px),rgba(255,255,255,.06) calc(10% - 2px) 10%);color:var(--chalk);border-bottom:8px solid var(--acc);box-shadow:inset 0 -11px 0 #fff}
.hero p{opacity:.92;margin:8px 0 0;max-width:60ch}
.back{display:inline-flex;align-items:center;min-height:44px;font-weight:600;text-decoration:none;border:1px solid var(--silver);border-radius:999px;padding:0 14px;margin-bottom:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin:0 0 16px}
.ch{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap}
.mute{color:var(--mute)}.small{font-size:14px}
.pill{border-radius:999px;padding:4px 12px;font-weight:700;font-size:14px;white-space:nowrap}
.pill.lock{background:var(--navy);color:#fff}.pill.done{background:var(--good);color:light-dark(#fff,#062012)}
.final{font-size:18px;margin:12px 0 4px}.win{margin:4px 0 10px}
.lus{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));margin-top:12px}
.lu{border:1px solid var(--line);border-radius:12px;padding:10px 12px}
.lu.best{border-style:dashed}
.luh{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:6px}
.lbl{font-weight:700}
.pl{list-style:none;margin:0;padding:0}
.pl li{display:flex;justify-content:space-between;gap:8px;padding:4px 0;border-top:1px solid var(--line)}
.pt{font-variant-numeric:tabular-nums}
.cp{background:var(--acc);color:#fff;border-radius:6px;font-size:12px;font-weight:700;padding:1px 6px;margin-right:6px}
details{margin-top:12px;border-top:1px solid var(--line);padding-top:8px}
summary{cursor:pointer;font-weight:700;min-height:44px;display:flex;align-items:center}
summary:focus-visible,a:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.notes p,.notes ul{margin:6px 0}
.contest{margin:10px 0 0}
.tw{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:15px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
th{font-weight:700}
h2.sec{margin:24px 0 10px}
footer{color:var(--mute);font-size:14px}
</style>
</head>
<body>
<header class="band hero"><div class="wrap">
<a class="back" href="./">&larr; Showdown picks</a>
<h1>Test runs</h1>
<p>Can the data pick a better lineup? Every practice game is locked before kickoff, with what we knew then, and graded against what really happened.</p>
</div></header>
<main class="band"><div class="wrap">
<section aria-labelledby="sc"><h2 id="sc" class="sec" style="margin-top:0">Scorecard</h2>{{SUMMARY}}
<p class="small mute">One game tells us very little. Football swings a lot from week to week, so look for patterns after six or more games.</p>
{{BACKTEST}}</section>
<h2 class="sec">Games</h2>
{{CARDS}}
<footer>Real points come from free nflverse stats, scored with DraftKings Showdown rules.</footer>
</div></main>
</body>
</html>
"""

if __name__ == "__main__":
    main()
