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
import re
from pathlib import Path

import lineup_tags as lt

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


def tag_line(t):
    if not t:
        return ''
    bits = [f"Captain: {t['cpt_pos']} ({t['cpt_team']}{', favorite' if t['cpt_favorite'] else ', underdog' if t['cpt_favorite'] is False else ''})"]
    if t['split_fav_dog']:
        bits.append(f"split {t['split_fav_dog']} favorite-underdog")
    bits.append(f"{t['k_dst']} kicker/defense")
    if t['salary_left'] is not None:
        bits.append(f"${t['salary_left']:,} left")
    bits.append(f"{t['chalk']} obvious, {t['contrarian']} off-the-radar picks")
    return '<p class="tags">' + e(' · '.join(bits)) + '</p>'


def lineup_block(lu, graded, g=None):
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
            f'<ul class="pl">{"".join(rows)}</ul>'
            + (tag_line(lt.tag(lu["players"][0]["name"], [p["name"] for p in lu["players"][1:]], g)) if g else "")
            + '</div>')


def frozen_proj(gdir):
    rows = read_csv(gdir / "projections_frozen.csv")
    return {r["player"]: float(r["proj_used"] or 0) for r in rows}


def short_label(label):
    """'Steph final (after inactives)' -> 'Steph final'; 'Nicole (Phelan)' -> 'Nicole'."""
    return label.split("(")[0].strip() or label


def scoreboard(gid, grade, lus, graded):
    """Scoreboard header: teams and final score, then each locked lineup's points."""
    season, week, away, home = gid.split("_")
    a_sc = h_sc = "--"
    if graded:
        m = re.match(r"\s*(\w+)\s+(\d+)\s*@\s*(\w+)\s+(\d+)", grade.get("final", ""))
        if m:
            away, a_sc, home, h_sc = m.groups()
    status = "Final" if graded else "Locked"
    entries = []
    for lu in lus:
        if graded:
            pts = lu["points"]
        else:
            pts = sum(p["proj"] * (1.5 if p["cpt"] else 1) for p in lu["players"])
        name = "Best possible" if lu["label"] == "Hindsight best" else short_label(lu["label"])
        entries.append((name, pts, lu["label"] == "Hindsight best"))
    ours = [x for x in entries if not x[2]]
    top = max((x[1] for x in ours), default=None)
    cells = "".join(
        f'<div class="sbe{" lead" if graded and pts == top and not best else ""}{" ghost" if best else ""}">'
        f'<span class="sbn">{e(name)}</span><span class="sbp">{pts:.1f}</span></div>'
        for name, pts, best in entries)
    lead = "" if graded else '<span class="sbk">Projected points</span>'
    return (f'<div class="sb" role="group" aria-label="{e(away)} at {e(home)} scoreboard">'
            f'<div class="sbt"><span>Week {int(week)} · {e(season)}</span><span class="sbs{" live" if not graded else ""}">{status}</span></div>'
            f'<div class="sbg"><span class="sbteam">{e(away)}</span><span class="sbsc">{e(a_sc)}</span>'
            f'<span class="sbat">@</span><span class="sbsc">{e(h_sc)}</span><span class="sbteam">{e(home)}</span></div>'
            f'{lead}<div class="sbes">{cells}</div></div>')


def is_ref(label):
    """Other players' lineups we log for comparison, not ours."""
    lab = label.lower()
    if lab.startswith("winners' pattern"):  # our own test lineup built from winners' rules
        return False
    return any(w in lab for w in ("winner", "leader", "place"))


def field_html(f):
    """Where each logged lineup would have finished among the real DraftKings entries."""
    n = f["entries"]
    kinds = ("Model", "Winners' pattern test", "Human pick")
    rows = "".join(
        f'<li><b>{e(short_label(l["label"]))}</b> ({e(l["group"].lower())}): {l["points"]:.1f} DK points, '
        f'would have finished <b>{l["place"]:,}</b> of {n:,} (top {max(l["top_pct"], 0.1):g}%).</li>'
        for k in kinds for l in f["lineups"] if l["group"] == k)
    c = f["score_cuts"]
    return ('<details><summary>Against the real field</summary>'
            f'<p class="small">Every real entry in the contest, scored by DraftKings. The winner had {f["winning_score"]:.1f}. '
            f'Top 1% took {c["top1pct_score"]}, top 10% {c["top10pct_score"]}, top 25% {c["top25pct_score"]}.</p>'
            f'<ul>{rows}</ul></details>')


def live_card(gdir):
    gid = gdir.name
    matchup, wk = game_title(gid)
    grade = json.loads((gdir / "grade.json").read_text()) if (gdir / "grade.json").exists() else None
    notes = (gdir / "notes.md").read_text() if (gdir / "notes.md").exists() else ""
    contest = (read_csv(gdir / "contest.csv") or [{}])[0]
    g = lt.load_game(gdir)
    parts = [f'<article class="card" id="{e(gid)}"><h2 class="sr">{e(matchup)}, {e(wk)}</h2>']
    if grade:
        ours = [l for l in grade["lineups"] if l["label"] not in ("Hindsight best", "Top-projection lineup")
                and not is_ref(l["label"])]
        parts.append(scoreboard(gid, grade, ours + [l for l in grade["lineups"] if l["label"] == "Hindsight best"], True))
        if len(ours) > 1:
            top = max(ours, key=lambda l: l["points"])
            parts.append(f'<p class="win">Best of our lineups: <b>{e(top["label"])}</b> with {top["points"]:.1f} points.</p>')
        lus = ours + [l for l in grade["lineups"] if l["label"] == "Hindsight best"]
        parts.append('<details class="lud"><summary>Show the lineups</summary><div class="lus">' + "".join(lineup_block(l, True, g) for l in lus) + "</div></details>")
        if not grade["salaries"]:
            parts.append('<p class="mute small">No DraftKings prices were saved, so "best possible" ignores the salary cap.</p>')
        if grade.get("field"):
            parts.append(field_html(grade["field"]))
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
        proj = frozen_proj(gdir)
        lus = []
        for r in read_csv(gdir / "lineups.csv"):
            names = [r["cpt"]] + [r[f"flex{i}"] for i in range(1, 6)]
            lus.append(dict(label=r["label"], players=[dict(name=n, cpt=i == 0, proj=proj.get(n, 0), actual=0)
                                                        for i, n in enumerate(names)]))
        parts.append(scoreboard(gid, None, lus, False))
        parts.append('<details class="lud"><summary>Show the lineups</summary><div class="lus">' + "".join(lineup_block(l, False, g) for l in lus) + "</div></details>")
        parts.append('<p class="mute small">Numbers are the model\'s projections. Real points appear the morning after the game.</p>')
    if contest:
        bits = [f"{k.replace('_', ' ')}: {v}" for k, v in contest.items() if v]
        parts.append('<p class="contest"><b>Contest:</b> ' + e("; ".join(bits)) + "</p>")
    if notes:
        parts.append(f'<details><summary>Notes at lock</summary><div class="notes">{notes_html(notes)}</div></details>')
    parts.append("</article>")
    return "".join(parts)


POS_NAME = {"WR": "wide receiver", "RB": "running back", "QB": "quarterback", "TE": "tight end",
            "DST": "defense", "K": "kicker"}


def _count(k, n):
    """'All 5', 'None of the 5', '3 of 5'."""
    if n == 0:
        return "None"
    return f"All {n}" if k == n else ("None of the " + str(n) if k == 0 else f"{k} of {n}")


def _ours(k, n, what):
    return f"Our lineups: {k} of {n} {what}." if n else "Our lineups: none logged yet."


def patterns(dirs):
    """Running summary of winning/leading lineups vs research priors and vs our own lineups, in plain sentences."""
    win, ours = [], []
    for d in dirs:
        g = lt.load_game(d)
        game = game_title(d.name)[0]
        for r in read_csv(d / "lineups.csv"):
            t = lt.tag(r["cpt"], [r[f"flex{i}"] for i in range(1, 6)], g)
            t["game"] = game
            lab = r["label"].lower()
            if "winner" in lab or "leader" in lab:
                win.append(t)
            elif "v1" not in lab and not is_ref(lab):
                ours.append(t)
    if not win:
        return "<p>No winning lineups logged yet.</p>"
    P = lt.PRIORS
    n, no = len(win), len(ours)
    items = []

    # Captain position
    from collections import Counter
    cp = Counter(t["cpt_pos"] for t in win)
    pos_txt = "; ".join(f"{_count(c, n) if c == n else f'{c} of {n}'} had a {POS_NAME.get(k, k)}" for k, c in cp.most_common())
    if len(cp) == 1:
        k = next(iter(cp))
        head = f"{_count(n, n)} winners had a {POS_NAME.get(k, k)} as Captain."
    else:
        head = f"Captain position: {pos_txt}."
    oc = Counter(t["cpt_pos"] for t in ours)
    ours_txt = ("Our lineups: " + ", ".join(f"{_count(c, no).lower() if c == no else c} had a {POS_NAME.get(k, k)}" for k, c in oc.most_common()) + " as Captain."
                if ours else "Our lineups: none logged yet.")
    items.append((head, "In the research, a wide receiver was the winning Captain 33% of the time, a running back 28%, "
                  "a quarterback 21%, a tight end 9%, a defense 6% and a kicker 3%.", ours_txt))

    k = sum(bool(t["cpt_favorite"]) for t in win)
    items.append((f"{_count(k, n)} winners picked their Captain from the team that was favored to win.",
                  f"Research: {P['cpt_favorite']}% of winners did this.",
                  _ours(sum(bool(t["cpt_favorite"]) for t in ours), no, "did")))

    k = sum(t["has_k"] for t in win)
    items.append((f"{_count(k, n)} winners used a kicker.",
                  f"Research: {P['has_k']}% of winners had one.",
                  _ours(sum(t["has_k"] for t in ours), no, "had one")))

    dw = [t for t in win if t["has_dst"]]
    who = ""
    if dw:
        who = " (" + ", ".join(f"{t['game']}, " + ("both defenses" if t["k_dst"] - t["has_k"] >= 2 else "one defense") for t in dw) + ")"
    items.append((f"{_count(len(dw), n)} winners used a defense{who}.",
                  f"Research: {P['has_dst']}% of winners had one. This counts lineups, not defenses: "
                  "a lineup with two defenses counts once.",
                  _ours(sum(t["has_dst"] for t in ours), no, "had one")))

    ws = [t for t in win if t["salary_left"] is not None]
    miss = sorted({t["game"] for t in win if t["salary_left"] is None})
    note = (f" We don't have the prices for {', '.join(miss)}, so " + ("those lineups are" if len(miss) > 1 else "that lineup is")
            + f" left out of the two salary lines, which is why this is out of {len(ws)}, not {n}.") if miss else ""
    os_ = [t for t in ours if t["salary_left"] is not None]
    if ws:
        k = sum(t["salary_left"] == 0 for t in ws)
        items.append((f"{_count(k, len(ws))} winners with known prices spent the full $50,000.",
                      f"Research: only {P['full_cap']}% of winners spent every dollar.{note}",
                      _ours(sum(t["salary_left"] == 0 for t in os_), len(os_), "did")))
        v = sorted(t["salary_left"] for t in ws)
        ov = sorted(t["salary_left"] for t in os_)
        items.append((f"Winners usually left about ${v[len(v) // 2]:,} of the $50,000 unspent.",
                      f"Research: about ${P['median_left']:,}.",
                      f"Our lineups: about ${ov[len(ov) // 2]:,}." if ov else "Our lineups: no prices yet."))

    avg = sum(t["contrarian"] for t in win) / n
    items.append((f"Winners had {avg:.1f} of their 6 players from outside the model's top 6, on average.",
                  "Research: most winners had at least one player few people picked. Until we log real "
                  "pick rates from DraftKings, \"outside the model's top 6\" stands in for \"few people picked\".",
                  f"Our lineups: {sum(t['contrarian'] for t in ours) / no:.1f} on average." if ours else "Our lineups: none logged yet."))

    def frac(k, m):
        return f"{k} of {m}" if m else "-"

    def med(v):
        v = sorted(v)
        return f"${v[len(v) // 2]:,}" if v else "-"

    top = cp.most_common(1)[0][0]
    tw = [t for t in win if t["salary_left"] is not None]
    trows = [
        (f"{POS_NAME.get(top, top).capitalize()} as Captain", frac(cp[top], n), f'{P["cpt_pos"].get(top, 0):.0f}%', frac(oc.get(top, 0), no)),
        ("Captain from the favored team", frac(sum(bool(t["cpt_favorite"]) for t in win), n), f'{P["cpt_favorite"]}%', frac(sum(bool(t["cpt_favorite"]) for t in ours), no)),
        ("Used a kicker", frac(sum(t["has_k"] for t in win), n), f'{P["has_k"]}%', frac(sum(t["has_k"] for t in ours), no)),
        ("Used a defense", frac(len(dw), n), f'{P["has_dst"]}%', frac(sum(t["has_dst"] for t in ours), no)),
        ("Spent the full $50,000", frac(sum(t["salary_left"] == 0 for t in tw), len(tw)), f'{P["full_cap"]}%', frac(sum(t["salary_left"] == 0 for t in os_), len(os_))),
        ("Salary left unspent (middle value)", med([t["salary_left"] for t in tw]), f'${P["median_left"]:,}', med([t["salary_left"] for t in os_])),
        ("Players outside the model's top 6 (average)", f"{avg:.1f}", "at least 1 rarely picked", f"{sum(t['contrarian'] for t in ours) / no:.1f}" if ours else "-"),
    ]
    table = ('<div class="tw"><table><thead><tr><th>What we checked</th><th>Winners</th><th>Research</th>'
             '<th>Our lineups</th></tr></thead><tbody>'
             + "".join(f"<tr><td>{e(a)}</td><td>{e(b)}</td><td>{e(c)}</td><td>{e(d)}</td></tr>" for a, b, c, d in trows)
             + '</tbody></table></div>'
             f'<p class="small mute">Updates by itself each time a game is logged. Winners: {n} lineups from '
             f'{len({t["game"] for t in win})} games. Our lineups: {no} (Steph\'s and Nicole\'s final entries).</p>')

    body = "".join(f'<li><b>{e(h)}</b><span class="small mute">{e(r)}</span><span class="small">{e(o)}</span></li>'
                   for h, r, o in items)
    return (f'<p class="small">Hints, not conclusions: this is based on <b>{n} winning lineup{"s" if n != 1 else ""}</b> so far, '
            'which is far too few to trust. Each line compares them with a study of 163 Showdown games (2024 to 2026) '
            'and with our own lineups.</p>'
            f'{table}<ul class="pat">{body}</ul>')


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
    page = TEMPLATE.replace("{{PATTERNS}}", patterns(dirs)).replace("{{CARDS}}", cards).replace("{{SUMMARY}}", summary).replace(
        "{{BACKTEST}}", bt_block)
    OUT.write_text(page, encoding="utf-8")
    print(f"Wrote {OUT} ({len(dirs)} practice games)")


TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Test runs</title>
<meta name="theme-color" content="#0b1220">
<script src="site.js" data-home="./"></script>
<style>
@font-face{font-family:"Kanit";src:url(fonts/Kanit-BlackItalic.woff2) format("woff2");font-weight:900;font-style:italic;font-display:swap}
@font-face{font-family:"Urbanist";src:url(fonts/Urbanist-Variable.woff2) format("woff2");font-weight:100 900;font-display:swap}
@font-face{font-family:"Mona Sans";src:url(fonts/MonaSans-Variable.woff2) format("woff2");font-weight:200 900;font-stretch:75% 125%;font-display:swap}
@font-face{font-family:"Share Tech Mono";src:url(fonts/ShareTechMono-Regular.woff2) format("woff2");font-weight:400;font-display:swap}
</style>
<style>
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
:root{color-scheme:light dark;
--bg:light-dark(#e9ebe5,#0b1220);--card:light-dark(#fbfbf8,#131c2e);--ink:light-dark(#101c2e,#e8ecf2);--mute:light-dark(#545e52,#a4aebe);
--line:light-dark(#cfd4ca,rgba(255,255,255,.09));--navy:#0b2141;--navy2:#071731;--turf:light-dark(#0b2141,#3a63a8);--field:#2f6b36;--chalk:#ffffff;--acc:#c8102e;--cpt:#c8102e;--silver:#b0b7bc;--good:light-dark(#17723f,#2bd47d)}
*{box-sizing:border-box;min-width:0}
html,body{margin:0}
body{background:var(--bg);color:var(--ink);font:16px/1.5 "Mona Sans",system-ui,sans-serif}
h1,h2{font-family:Urbanist,"Mona Sans",system-ui,sans-serif;line-height:1.05;margin:0}
h1{font-size:clamp(30px,8.5vw,46px);font-weight:900;font-family:Kanit,"Arial Black",sans-serif;font-style:italic;text-transform:uppercase}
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
.tags{font-size:13px;color:var(--mute);margin:6px 0 0}
.tw{overflow-x:auto}
.pat{list-style:none;padding:0;margin:0}.pat li{padding:12px 0;border-bottom:1px solid var(--line,rgba(127,127,127,.3))}.pat li span{display:block;margin-top:4px}
table{border-collapse:collapse;width:100%;font-size:15px}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
th{font-weight:700}
h2.sec{margin:24px 0 10px}
footer{color:var(--mute);font-size:14px}
/* ---- Trail cam theme ---- */
body{background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n' x='0' y='0' width='100%25' height='100%25'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' seed='3' stitchTiles='stitch'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3CfeComponentTransfer%3E%3CfeFuncA type='table' tableValues='0 .07'/%3E%3C/feComponentTransfer%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(#n)'/%3E%3C/svg%3E")}
h2,h3{font-family:Urbanist,"Mona Sans",system-ui,sans-serif;font-weight:800;letter-spacing:.02em;text-transform:uppercase}
.hero{background:var(--navy) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='620' height='420'%3E%3Cg fill='none' stroke='#fff' stroke-opacity='.085' stroke-width='1.3'%3E%3Cpath d='M-30 40 C 80 10, 170 85, 290 52 S 470 8, 650 48'/%3E%3Cpath d='M-30 74 C 86 40, 166 121, 293 86 S 465 41, 650 83'/%3E%3Cpath d='M-30 108 C 92 70, 162 157, 296 120 S 460 74, 650 118'/%3E%3Cpath d='M-30 142 C 98 100, 158 193, 299 154 S 455 107, 650 153'/%3E%3Cpath d='M-30 176 C 104 130, 154 229, 302 188 S 450 140, 650 188'/%3E%3Cpath d='M-30 210 C 110 160, 150 265, 305 222 S 445 173, 650 223'/%3E%3Cpath d='M-30 244 C 116 190, 146 301, 308 256 S 440 206, 650 258'/%3E%3Cpath d='M-30 278 C 122 220, 142 337, 311 290 S 435 239, 650 293'/%3E%3Cpath d='M-30 312 C 128 250, 138 373, 314 324 S 430 272, 650 328'/%3E%3Cpath d='M-30 346 C 134 280, 134 409, 317 358 S 425 305, 650 363'/%3E%3Cpath d='M-30 380 C 140 310, 130 445, 320 392 S 420 338, 650 398'/%3E%3Cpath d='M-30 414 C 146 340, 126 481, 323 426 S 415 371, 650 433'/%3E%3Cellipse cx='470' cy='150' rx='70' ry='34'/%3E%3Cellipse cx='470' cy='150' rx='46' ry='21'/%3E%3Cellipse cx='470' cy='150' rx='22' ry='9'/%3E%3Cellipse cx='120' cy='330' rx='60' ry='26'/%3E%3Cellipse cx='120' cy='330' rx='32' ry='12'/%3E%3C/g%3E%3C/svg%3E") center/620px auto;background-image:radial-gradient(120% 90% at 70% 10%,rgba(255,255,255,.07),transparent 60%),url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='620' height='420'%3E%3Cg fill='none' stroke='#fff' stroke-opacity='.085' stroke-width='1.3'%3E%3Cpath d='M-30 40 C 80 10, 170 85, 290 52 S 470 8, 650 48'/%3E%3Cpath d='M-30 74 C 86 40, 166 121, 293 86 S 465 41, 650 83'/%3E%3Cpath d='M-30 108 C 92 70, 162 157, 296 120 S 460 74, 650 118'/%3E%3Cpath d='M-30 142 C 98 100, 158 193, 299 154 S 455 107, 650 153'/%3E%3Cpath d='M-30 176 C 104 130, 154 229, 302 188 S 450 140, 650 188'/%3E%3Cpath d='M-30 210 C 110 160, 150 265, 305 222 S 445 173, 650 223'/%3E%3Cpath d='M-30 244 C 116 190, 146 301, 308 256 S 440 206, 650 258'/%3E%3Cpath d='M-30 278 C 122 220, 142 337, 311 290 S 435 239, 650 293'/%3E%3Cpath d='M-30 312 C 128 250, 138 373, 314 324 S 430 272, 650 328'/%3E%3Cpath d='M-30 346 C 134 280, 134 409, 317 358 S 425 305, 650 363'/%3E%3Cpath d='M-30 380 C 140 310, 130 445, 320 392 S 420 338, 650 398'/%3E%3Cpath d='M-30 414 C 146 340, 126 481, 323 426 S 415 371, 650 433'/%3E%3Cellipse cx='470' cy='150' rx='70' ry='34'/%3E%3Cellipse cx='470' cy='150' rx='46' ry='21'/%3E%3Cellipse cx='470' cy='150' rx='22' ry='9'/%3E%3Cellipse cx='120' cy='330' rx='60' ry='26'/%3E%3Cellipse cx='120' cy='330' rx='32' ry='12'/%3E%3C/g%3E%3C/svg%3E"),url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='180' height='180'%3E%3Cfilter id='n' x='0' y='0' width='100%25' height='100%25'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' seed='3' stitchTiles='stitch'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3CfeComponentTransfer%3E%3CfeFuncA type='table' tableValues='0 .07'/%3E%3C/feComponentTransfer%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(#n)'/%3E%3C/svg%3E");background-size:auto,620px auto,180px;color:var(--chalk);border-bottom:6px solid var(--acc);box-shadow:none}
.cam{display:flex;flex-wrap:wrap;justify-content:space-between;gap:2px 14px;background:#050505;color:#f1f1ee;font:13px/1.2 "Share Tech Mono",ui-monospace,monospace;letter-spacing:.07em;text-transform:uppercase;padding:7px max(4vw,16px)}
.cam .rec{color:#ff3b4d}.cam .rec:before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:#ff3b4d;margin-right:6px;vertical-align:1px;box-shadow:0 0 6px #ff3b4d}
.chip,.pill{font-family:inherit;font-weight:700;letter-spacing:0}
.btnbase,button{background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='c' x='0' y='0' width='100%25' height='100%25'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.9 .25' numOctaves='2' seed='11' stitchTiles='stitch'/%3E%3CfeColorMatrix type='saturate' values='0'/%3E%3CfeComponentTransfer%3E%3CfeFuncA type='table' tableValues='0 .12'/%3E%3C/feComponentTransfer%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(#c)'/%3E%3C/svg%3E")}

.turfband{height:16px;background:var(--field) url("data:image/jpeg;base64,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") 0 0/256px;box-shadow:inset 0 -2px 0 rgba(255,255,255,.55),inset 0 4px 6px rgba(0,0,0,.35)}
.hero{border-bottom:5px solid var(--acc)}
.back{border-radius:4px;background:rgba(0,0,0,.25)}
.card{border-radius:8px;border-top:4px solid var(--navy);box-shadow:0 6px 18px -12px rgba(16,28,46,.45)}
.card h2{font-size:26px}
.lu{border-radius:6px;background:light-dark(#fff,#0d1626)}
.lu.best{border:1px dashed var(--line);border-left:4px solid var(--field)}
.pt{font-variant-numeric:tabular-nums;font-weight:600}
.cp{font:800 11px "Mona Sans",sans-serif;letter-spacing:.05em;border-radius:3px}
.pill{border-radius:3px;font-size:13px}
th{font-size:14px}

.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.card{position:relative}
.sb{margin:-16px -16px 14px;border-radius:7px 7px 0 0;color:#fff;padding:10px 14px 12px;
  background:#0a0d12 radial-gradient(rgba(255,255,255,.07) 1px,transparent 1.4px) 0 0/6px 6px;
  border-bottom:4px solid var(--acc);box-shadow:inset 0 0 0 3px #1d2533,inset 0 0 0 4px #000}
.sbt{display:flex;justify-content:space-between;align-items:center;font-size:13px;font-weight:600;color:#c9d1dc;letter-spacing:.04em;text-transform:uppercase}
.sbs{background:#1f2836;border-radius:3px;padding:1px 8px;color:#fff}.sbs.live:before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#ff3b4d;margin-right:6px;vertical-align:1px;box-shadow:0 0 6px #ff3b4d}
.sbg{display:grid;grid-template-columns:1fr auto auto auto 1fr;align-items:center;gap:10px;margin:8px 0 6px}
.sbteam{font:800 22px/1 "Mona Sans",sans-serif;letter-spacing:.04em}.sbteam:last-child{text-align:right}
.sbsc{min-width:62px;text-align:center;background:#000;border:1px solid #2a3343;border-radius:4px;padding:4px 6px;font:800 34px/1 "Mona Sans",sans-serif;font-variant-numeric:tabular-nums;color:#ffb21a;text-shadow:0 0 10px rgba(255,178,26,.55)}
.sbat{color:#8995a6;font-weight:700}
.sbk{display:block;font-size:12px;color:#9aa6b6;text-transform:uppercase;letter-spacing:.06em;margin:6px 0 4px}
.sbes{display:grid;grid-template-columns:repeat(auto-fit,minmax(96px,1fr));gap:6px}
.sbe{background:#000;border:1px solid #2a3343;border-radius:4px;padding:6px 8px;display:flex;flex-direction:column;gap:2px}
.sbn{font-size:13px;font-weight:600;color:#d6dde7;line-height:1.2}
.sbp{font:800 24px/1 "Mona Sans",sans-serif;font-variant-numeric:tabular-nums;color:#ff5466;text-shadow:0 0 8px rgba(255,84,102,.5)}
.sbe.lead{border-color:#ffb21a}.sbe.lead .sbp{color:#ffb21a;text-shadow:0 0 8px rgba(255,178,26,.55)}
.sbe.ghost .sbp{color:#9aa6b6;text-shadow:none}
.lud{margin-top:0;border-top:0;padding-top:0}
</style>
</head>
<body>
<div class="cam"><span>Practice log</span><span>Trail cam 02</span><span class="rec">REC</span></div>
<header class="band hero"><div class="wrap">
<h1>Test runs</h1>
<p>Can the data pick a better lineup? Every practice game is locked before kickoff, with what we knew then, and graded against what really happened.</p>
</div></header>
<div class="turfband" aria-hidden="true"></div>
<main class="band"><div class="wrap">
<section aria-labelledby="sc"><h2 id="sc" class="sec" style="margin-top:0">Scorecard</h2>{{SUMMARY}}
<p class="small mute">One game tells us very little. Football swings a lot from week to week, so look for patterns after six or more games.</p>
{{BACKTEST}}</section>
<section aria-labelledby="pt"><h2 id="pt" class="sec">What winning lineups have in common</h2>{{PATTERNS}}</section>
<h2 class="sec">Games</h2>
{{CARDS}}
<footer>Real points come from free nflverse stats, scored with DraftKings Showdown rules.</footer>
</div></main>
</body>
</html>
"""

if __name__ == "__main__":
    main()
