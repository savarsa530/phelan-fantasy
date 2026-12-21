#!/usr/bin/env python3
"""
Read a raw DraftKings contest-standings export and log what it tells us, so a game needs only an upload.

Where the file comes from: on DraftKings (desktop website), open the finished contest, then
"Export Lineups to CSV". The file is named contest-standings-<contest id>.csv (DK may zip it).
It holds every entry (rank, name, points, lineup) and, beside it, every player's real % drafted
(Captain and FLEX separately) and his DraftKings fantasy points (FPTS).

Upload it either way (a .csv or the .zip DK gives you):
  - into practice/<game id>/ , or
  - into pipeline/data/ like the DK salary files. The game is worked out from the players' names
    and the file is moved into practice/<game id>/.
The hourly rebuild runs `python contest_standings.py --auto`, which imports every new, final export.

What one import writes into practice/<game id>/:
  ownership.csv   every player's real % drafted: own_pct (Captain + FLEX), cpt_pct, flex_pct, and FPTS
  contest.csv     entries, winning score, and the scores it took to finish top 1% / 10% / 25% / 50%
  lineups.csv     the top 5 different lineups, as "Contest winner" / "Top-5 leader" rows (these feed the
                  winners' pattern). Our own rows (model picks, Steph, Nicole, the test lineup) are kept.
  standings_top.csv  the top 100 entries, for reference
  field.json      each of our logged lineups scored with DK's own points, and where it would have placed
                  in the real field. grade.md / grade.json get an "Against the real field" section.

A standings file saved before the game ended (any entry with time remaining) is not imported: grading
needs the final one.

  python contest_standings.py <export.csv|.zip> [--game <game id>]
  python contest_standings.py --auto
"""
import argparse
import csv
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PRACTICE = ROOT / "practice"
DATA = HERE / "data"
TOP_N = 5          # different lineups logged as winners
KEEP_TOP = 100     # entries kept in standings_top.csv
MAX_UNZIPPED = 200 * 1024 * 1024
FIELD_START, FIELD_END = "<!-- field:start -->", "<!-- field:end -->"
OWN_LABELS = ("winners' pattern",)
# DK team abbreviations that differ from nflverse's
DK_TEAM = {"LAR": "LA", "WSH": "WAS", "JAC": "JAX"}


def norm(n):
    n = str(n).lower()
    n = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", n)
    return re.sub(r"[^a-z]", "", n)


def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _num(x):
    try:
        return float(str(x).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None


def _rows(p):
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _write(p, fields, rows):
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- reading the export

def read_text(path):
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            members = [m for m in z.infolist() if m.filename.lower().endswith(".csv")
                       and not m.filename.startswith(("/", "__MACOSX")) and ".." not in m.filename]
            if len(members) != 1:
                sys.exit(f"{path.name}: expected one .csv inside, found {len(members)}")
            if members[0].file_size > MAX_UNZIPPED:
                sys.exit(f"{path.name}: the .csv inside is too large to be a standings export")
            return z.read(members[0]).decode("utf-8-sig")
    return path.read_text(encoding="utf-8-sig")


def is_standings(text):
    head = text.split("\n", 1)[0]
    return all(k in head for k in ("Rank", "EntryName", "Points", "Lineup", "%Drafted", "FPTS"))


def parse(text):
    """-> entries [{rank, entry, points, done, cpt, flex}], players {dk name: {cpt_pct, flex_pct, fpts}}"""
    rd = csv.DictReader(io.StringIO(text))
    entries, players = [], {}
    for r in rd:
        if r.get("Player"):
            name = r["Player"].strip()
            p = players.setdefault(name, dict(cpt_pct=0.0, flex_pct=0.0, fpts=None))
            pct, pts = _num(r.get("%Drafted")) or 0.0, _num(r.get("FPTS"))
            if r.get("Roster Position", "").strip().upper() == "CPT":
                p["cpt_pct"] = pct
                if pts is not None and p["fpts"] is None:
                    p["fpts"] = round(pts / 1.5, 2)   # DK shows Captain points already x1.5
            else:
                p["flex_pct"] = pct
                if pts is not None:
                    p["fpts"] = pts
        if not r.get("EntryId"):
            continue
        lu = r.get("Lineup") or ""
        slots = [s.strip() for s in re.split(r"\b(CPT|FLEX) ", lu) if s.strip()]
        cpt, flex = None, []
        for tag, name in zip(slots[::2], slots[1::2]):
            if tag == "CPT":
                cpt = name
            else:
                flex.append(name)
        entries.append(dict(rank=int(r["Rank"]), entry=re.sub(r"\s*\(\d+/\d+\)\s*$", "", r["EntryName"]).strip(),
                            points=_num(r["Points"]) or 0.0, done=(_num(r.get("TimeRemaining")) or 0) == 0,
                            cpt=cpt, flex=flex))
    entries.sort(key=lambda e: e["rank"])
    return entries, players


# ---------------------------------------------------------------- matching names to our files

def game_teams(game_id):
    parts = game_id.split("_")
    return parts[2], parts[3]


def dk_salary_files(game_id):
    away, home = game_teams(game_id)
    out = [PRACTICE / game_id / "DKSalaries.csv"]
    for f in sorted(DATA.glob("DKSalaries*.csv")):
        for r in _rows(f)[:1]:
            info = r.get("Game Info", "").split(" ")[0]
            teams = [DK_TEAM.get(t, t) for t in info.split("@")]
            if teams == [away, home]:
                out.append(f)
    return [f for f in out if f.exists()]


def name_map(game_id):
    """DK display name -> the name our files use. DSTs become 'JAX DST'; others match projections."""
    m = {}
    for f in dk_salary_files(game_id):
        for r in _rows(f):
            nm = r["Name"].strip()
            team = DK_TEAM.get(r["TeamAbbrev"], r["TeamAbbrev"])
            m.setdefault(nm, f"{team} DST" if r["Position"] == "DST" else nm)
    proj = _rows(PRACTICE / game_id / "projections_frozen.csv") or _rows(HERE / "output" / f"{game_id}_players.csv")
    ours = {norm(r["player"]): r["player"] for r in proj}
    for dk, nm in list(m.items()):
        m[dk] = ours.get(norm(nm), nm)
    return m


def detect_game(players):
    """Find the game whose DK salary file shares the most player names with the export."""
    names = {norm(n) for n in players}
    ids = set()
    gt = HERE / "games.txt"
    if gt.exists():
        ids |= {l.split("#")[0].strip() for l in gt.read_text().splitlines() if l.split("#")[0].strip()}
    ids |= {d.name for d in PRACTICE.iterdir() if d.is_dir() and re.match(r"\d{4}_\d+_\w+_\w+$", d.name)}
    best, best_n = None, 0
    for gid in ids:
        have = {norm(r["Name"]) for f in dk_salary_files(gid) for r in _rows(f)}
        n = len(names & have)
        if n > best_n:
            best, best_n = gid, n
    if not best or best_n < min(10, len(names) // 2):
        return None
    return best


# ---------------------------------------------------------------- import

def place_of(points, scores_desc):
    """Where a score lands: 1 + entries that scored more."""
    lo, hi = 0, len(scores_desc)
    while lo < hi:
        mid = (lo + hi) // 2
        if scores_desc[mid] > points + 1e-6:
            lo = mid + 1
        else:
            hi = mid
    return lo + 1


def group_of(label):
    lab = label.lower()
    if lab.startswith("winners' pattern"):
        return "Winners' pattern test"
    if lab.startswith("event projector"):
        return "Event projector test"
    if lab.startswith("suggested lineup"):
        return "Model suggestion"
    if lab in ("top-projection lineup",) or lab.startswith(("model", "page pick")):
        return "Model"
    if lab == "hindsight best":
        return "Best possible (hindsight)"
    if "winner" in lab or "leader" in lab:
        return "Contest winner"
    if "mid-game" in lab or "halftime" in lab or "snapshot" in lab:
        return "Snapshot"
    return "Human pick"


def import_standings(path, game_id=None):
    path = Path(path)
    text = read_text(path)
    if not is_standings(text):
        sys.exit(f"{path.name} doesn't look like a DraftKings contest-standings export")
    entries, players = parse(text)
    if not entries:
        sys.exit(f"{path.name}: no entries found")
    game_id = game_id or detect_game(players)
    if not game_id:
        sys.exit(f"{path.name}: couldn't tell which game this is. Move it into practice/<game id>/ or pass --game.")
    if not all(e["done"] for e in entries):
        print(f"{path.name} ({game_id}) was saved before the game ended; not imported. Upload the final one.")
        return None
    gdir = PRACTICE / game_id
    gdir.mkdir(parents=True, exist_ok=True)
    names = name_map(game_id)
    nm = lambda n: names.get(n, n)

    # ownership.csv: real % drafted for every player in the export
    own = sorted(({"player": nm(k), "own_pct": round(v["cpt_pct"] + v["flex_pct"], 2),
                   "cpt_pct": v["cpt_pct"], "flex_pct": v["flex_pct"], "fpts": v["fpts"]}
                  for k, v in players.items()), key=lambda r: -r["own_pct"])
    _write(gdir / "ownership.csv", ["player", "own_pct", "cpt_pct", "flex_pct", "fpts"], own)

    played = [e for e in entries if e["cpt"]]
    scores = sorted((e["points"] for e in played), reverse=True)
    n = len(entries)

    def score_at(share):
        return round(scores[max(0, min(len(scores), round(n * share)) - 1)], 2)

    # standings_top.csv
    _write(gdir / "standings_top.csv", ["rank", "entry", "points", "cpt", "flex1", "flex2", "flex3", "flex4", "flex5"],
           [dict(rank=e["rank"], entry=e["entry"], points=e["points"], cpt=nm(e["cpt"]),
                 **{f"flex{i + 1}": nm(f) for i, f in enumerate(e["flex"])}) for e in played[:KEEP_TOP]])

    # top TOP_N different lineups -> winner rows
    seen, winners = {}, []
    for e in played:
        key = (e["cpt"], tuple(sorted(e["flex"])))
        if key in seen:
            seen[key]["ties"] += 1
            continue
        if len(winners) == TOP_N:
            break
        seen[key] = dict(e, ties=1)
        winners.append(seen[key])
    rank_count = {}
    for e in played:
        rank_count[e["rank"]] = rank_count.get(e["rank"], 0) + 1
    win_rows = []
    for e in winners:
        tie = rank_count[e["rank"]]
        who = e["entry"] if tie == 1 else f"{e['entry']} and {tie - 1} more"
        kind = "Contest winner" if e["rank"] == 1 else f"Top-{TOP_N} leader"
        win_rows.append(dict(label=f"{kind} ({ordinal(e['rank'])} {who}, {e['points']:.2f})", cpt=nm(e["cpt"]),
                             **{f"flex{i + 1}": nm(f) for i, f in enumerate(e["flex"])}))
    lf = gdir / "lineups.csv"
    cols = ["label", "cpt"] + [f"flex{i}" for i in range(1, 6)]
    old = _rows(lf)
    keep = [r for r in old if group_of(r["label"]) != "Contest winner"]
    _write(lf, cols, keep + win_rows)

    # contest.csv: keep what's there (Steph's and Nicole's results), refresh the field numbers
    cf = gdir / "contest.csv"
    c = (_rows(cf) or [{}])[0]
    c.update(entries=n, winning_score=round(scores[0], 2), top1pct_score=score_at(0.01),
             top10pct_score=score_at(0.10), top25pct_score=score_at(0.25), median_score=score_at(0.50),
             standings_file=path.name)
    fields = list(c.keys())
    _write(cf, fields, [c])

    # field.json: our lineups scored with DK's points, and where they'd have placed
    pts = {nm(k): v["fpts"] or 0.0 for k, v in players.items()}
    exact = {}
    for e in played:
        exact.setdefault((nm(e["cpt"]), tuple(sorted(nm(f) for f in e["flex"]))), e["rank"])
    grade = json.loads((gdir / "grade.json").read_text()) if (gdir / "grade.json").exists() else {}
    lus = [(l["label"], l["cpt"], l["flex"]) for l in grade.get("lineups", [])
           if l["label"] in ("Hindsight best", "Top-projection lineup")]
    lus += [(r["label"], r["cpt"], [r[f"flex{i}"] for i in range(1, 6)]) for r in keep]
    out = []
    for label, cpt, flex in lus:
        missing = [p for p in [cpt, *flex] if p not in pts]
        p = round(1.5 * pts.get(cpt, 0) + sum(pts.get(f, 0) for f in flex), 2)
        place = place_of(p, scores)
        out.append(dict(label=label, group=group_of(label), points=p, place=place,
                        top_pct=round(100 * place / n, 1), entered_rank=exact.get((cpt, tuple(sorted(flex)))),
                        missing=missing))
    field = dict(game_id=game_id, entries=n, winning_score=scores[0], winner=win_rows[0]["label"] if win_rows else None,
                 score_cuts={k: c[k] for k in ("top1pct_score", "top10pct_score", "top25pct_score", "median_score")},
                 lineups=out, source=path.name, source_bytes=path.stat().st_size)
    (gdir / "field.json").write_text(json.dumps(field, indent=1) + "\n")
    # fill in Steph's and Nicole's place when their exact lineup is in the standings and the place is blank
    for who, prefix in (("steph", "steph final"), ("nicole", "nicole")):
        hit = next((l for l in out if l["label"].lower().startswith(prefix) and l["entered_rank"]), None)
        if hit:
            if not str(c.get(f"{who}_place") or "").strip():
                c[f"{who}_place"] = hit["entered_rank"]
            if not str(c.get(f"{who}_score") or "").strip():
                c[f"{who}_score"] = hit["points"]
    _write(cf, list(c.keys()), [c])
    apply_field(gdir)
    print(f"Imported {path.name} -> {game_id}: {n} entries, winner {scores[0]:.2f}, "
          f"{len(own)} players' ownership, {len(win_rows)} winning lineups logged")
    return game_id


# ---------------------------------------------------------------- grade.md / grade.json

def field_markdown(field):
    n = field["entries"]
    cuts = field["score_cuts"]
    lines = [FIELD_START, "", "## Against the real field", "",
             f"Scored with DraftKings' own points from the final standings ({n:,} entries). "
             f"Winning score {field['winning_score']:.2f}. To finish top 1% took {cuts['top1pct_score']}, "
             f"top 10% {cuts['top10pct_score']}, top 25% {cuts['top25pct_score']}, top half {cuts['median_score']}.",
             "", "Model picks and human picks are listed apart.", "",
             "| Lineup | Kind | DK pts | Would have placed | Top % |", "|---|---|---|---|---|"]
    order = ["Model", "Winners' pattern test", "Human pick", "Snapshot", "Best possible (hindsight)"]
    for grp in order:
        for l in [x for x in field["lineups"] if x["group"] == grp]:
            where = f"{l['place']:,} of {n:,}"
            if l.get("entered_rank"):
                where += " (this exact lineup was entered)"
            if l.get("missing"):
                where += f" (no DK points for {', '.join(l['missing'])})"
            top = "under 0.1%" if l["top_pct"] < 0.1 else f"{l['top_pct']}%"
            lines.append(f"| {l['label']} | {grp} | {l['points']:.2f} | {where} | {top} |")
    lines += ["", FIELD_END]
    return "\n".join(lines)


def apply_field(gdir):
    """Put field.json into grade.md and grade.json, if the game has been graded."""
    ff = gdir / "field.json"
    if not ff.exists():
        return
    field = json.loads(ff.read_text())
    gm, gj = gdir / "grade.md", gdir / "grade.json"
    if gm.exists():
        md = gm.read_text()
        md = re.sub(re.escape(FIELD_START) + ".*?" + re.escape(FIELD_END) + r"\n?", "", md, flags=re.S).rstrip()
        gm.write_text(md + "\n\n" + field_markdown(field) + "\n")
    if gj.exists():
        j = json.loads(gj.read_text())
        j["field"] = field
        gj.write_text(json.dumps(j, indent=1, default=str) + "\n")


# ---------------------------------------------------------------- auto (hourly job)

def auto():
    found = [(f, f.parent.name) for f in PRACTICE.glob("*/contest-standings*") if f.suffix.lower() in (".csv", ".zip")]
    found += [(f, None) for f in DATA.glob("contest-standings*") if f.suffix.lower() in (".csv", ".zip")]
    for f, gid in found:
        gdir = PRACTICE / gid if gid else None
        if gdir and (gdir / "field.json").exists():
            done = json.loads((gdir / "field.json").read_text())
            graded_since = (gdir / "grade.json").exists() and not any(
                l.get("label") == "Top-projection lineup" for l in done.get("lineups", []))
            if done.get("source") == f.name and done.get("source_bytes") == f.stat().st_size and not graded_since:
                continue
        try:
            got = import_standings(f, gid)
        except SystemExit as e:
            print(f"::warning::{e}")
            continue
        if got and f.parent == DATA:
            dst = PRACTICE / got / f.name
            shutil.move(str(f), dst)
            print(f"moved {f.name} -> practice/{got}/")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="contest-standings .csv or .zip")
    ap.add_argument("--game", help="game id, if it can't be worked out from the file")
    ap.add_argument("--auto", action="store_true", help="import every new final export in practice/*/ and pipeline/data/")
    a = ap.parse_args()
    if a.auto:
        return auto()
    if not a.file:
        ap.print_help()
        return
    import_standings(a.file, a.game)


if __name__ == "__main__":
    main()
