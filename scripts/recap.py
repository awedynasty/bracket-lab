#!/usr/bin/env python3
"""Daily recap for the YouTube Short (Python standard library only).

Reads the site's data after the nightly update and writes docs/data/recap.json:
  * last night's biggest results (upsets first, then the best wins),
  * the biggest one-day moves in tournament odds,
  * today's 1 seeds and the bubble,
  * the projected Selection Sunday 1 seeds,
  * a ~30-second voiceover script, one line per scene.

The Recap page (#/recap) animates these scenes; scripts/render_short.js records them to MP4.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
EASTERN = ZoneInfo("America/New_York")
SITE = "awedynasty.github.io/bracket-lab"


def _pct(x):
    """Whole percent, rounding .5 up (matches the page's Math.round)."""
    return int(x * 100 + 0.5)


def _load(path):
    return json.loads(Path(path).read_text())


def _join(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def build(today: dt.date | None = None) -> dict:
    today = today or dt.datetime.now(EASTERN).date()
    yesterday = (today - dt.timedelta(days=1)).isoformat()
    meta = _load(DATA / "teams.json")
    bracket = _load(DATA / "bracket.json")
    T = {t["id"]: t for t in meta["teams"]}
    name = lambda i: T[i]["name"]  # noqa: E731
    rank_label = "NET" if meta.get("quadSource") == "NET" else "BPI"
    rank = lambda i: T[i].get("net") if rank_label == "NET" else T[i].get("bpiRank")  # noqa: E731

    # ---- last night's results ----
    seen, games = set(), []
    for tid in T:
        f = DATA / "team" / f"{tid}.json"
        if not f.exists():
            continue
        for g in _load(f)["games"]:
            if g["date"] != yesterday or not g["final"] or g["id"] in seen or g["oppId"] not in T:
                continue
            seen.add(g["id"])
            win, lose = (tid, g["oppId"]) if g["result"] == "W" else (g["oppId"], tid)
            a, b = (int(x) for x in g["score"].split("-")) if "-" in g["score"] else (0, 0)
            rw, rl = rank(win) or 365, rank(lose) or 365
            games.append({"winner": win, "loser": lose, "score": f"{max(a, b)}-{min(a, b)}",
                          "winnerRank": rw, "loserRank": rl,
                          "upset": rw - rl,                       # >0: the worse-ranked team won
                          "quality": 730 - rw - rl})             # both teams good = big game
    upsets = sorted((g for g in games if g["upset"] >= 25 and g["loserRank"] <= 60), key=lambda g: -g["upset"])
    bigs = sorted((g for g in games if g not in upsets), key=lambda g: -g["quality"])
    results = (upsets + bigs)[:3]

    # ---- one-day movers in tournament odds ----
    snaps = sorted((DATA / "history").glob("*.json"))
    prev = next((s for s in reversed(snaps) if s.stem < today.isoformat()), None)
    movers = {"up": [], "down": [], "since": None}
    if prev:
        old = _load(prev)["teams"]
        rows = []
        for tid, t in T.items():
            a = (old.get(tid) or {}).get("inField")
            z = (t.get("proj") or {}).get("inField")
            if a is not None and z is not None and abs(z - a) >= 0.01:
                rows.append({"id": tid, "from": round(a, 3), "to": round(z, 3), "change": round(z - a, 3)})
        rows.sort(key=lambda r: -r["change"])
        movers = {"up": [r for r in rows if r["change"] > 0][:3],
                  "down": [r for r in rows if r["change"] < 0][::-1][:3], "since": prev.stem}

    # ---- today and projected ----
    ones_today = [r["id"] for r in bracket["field"] if r["seed"] == 1]
    proj = bracket.get("projected") or {}
    ones_proj = [r["id"] for r in proj.get("field", []) if r["seed"] == 1]
    bub = bracket["bubble"]
    last_in = [{"id": r["id"], "chance": r["chance"]} for r in bub["lastFourIn"][:3]]
    first_out = [{"id": r["id"], "chance": r["chance"]} for r in bub["firstFourOut"][:3]]
    newcomers = [i for i in ones_proj if i not in ones_today]
    dropped = [i for i in ones_today if i not in ones_proj]

    # ---- 30-second script (one line per scene) ----
    day = today.strftime("%A, %B %-d")
    lines = {"title": f"Here's your Bracket Lab daily for {day}."}
    if results:
        g = results[0]
        if g["upset"] >= 25:
            lines["results"] = (f"Upset alert: {name(g['winner'])}, ranked {g['winnerRank']}, took down "
                                f"number {g['loserRank']} {name(g['loser'])}, {g['score']}.")
        else:
            lines["results"] = f"Last night's headliner: {name(g['winner'])} beat {name(g['loser'])}, {g['score']}."
    else:
        lines["results"] = "A quiet night on the court, so let's get to the bracket."
    if movers["up"] or movers["down"]:
        parts = []
        if movers["up"]:
            u = movers["up"][0]
            parts.append(f"{name(u['id'])}'s tournament odds jumped to {_pct(u['to'])} percent")
        if movers["down"]:
            d = movers["down"][0]
            parts.append(f"{name(d['id'])} slid to {_pct(d['to'])}")
        lines["movers"] = "Biggest movers: " + ", while ".join(parts) + "."
    lines["ones"] = f"If the season ended today, your one seeds are {_join(name(i) for i in ones_today)}."
    lines["bubble"] = (f"Last teams in: {_join(name(r['id']) for r in last_in[:2])}. "
                       f"First out: {_join(name(r['id']) for r in first_out[:2])}.")
    if newcomers:
        lines["future"] = (f"Play out the rest of the season and {_join(name(i) for i in newcomers)} "
                           f"{'climbs' if len(newcomers) == 1 else 'climb'} to the top line"
                           + (f", pushing out {_join(name(i) for i in dropped)}." if dropped else "."))
    else:
        lines["future"] = "Play out the rest of the season and the same four hold the top line."
    lines["outro"] = "Full bracket and every team's odds at Nasta's Bracket Lab."

    scenes = [
        {"kind": "title", "seconds": 3, "title": "Bracket Lab Daily", "sub": day},
        {"kind": "results", "seconds": 5, "title": "Last Night", "games": results, "rankLabel": rank_label},
        {"kind": "movers", "seconds": 5, "title": "Tournament Odds Movers", **movers},
        {"kind": "ones", "seconds": 4, "title": "1 Seeds Today", "ids": ones_today},
        {"kind": "bubble", "seconds": 5, "title": "On the Bubble", "lastIn": last_in, "firstOut": first_out},
        {"kind": "future", "seconds": 5, "title": "Projected Selection Sunday", "ids": ones_proj,
         "newcomers": newcomers},
        {"kind": "outro", "seconds": 3, "title": "Nasta's Bracket Lab", "sub": SITE},
    ]
    scenes = [s for s in scenes if s["kind"] != "movers" or s.get("up") or s.get("down")]
    # Always exactly 30 seconds: stretch the content scenes if one dropped out.
    extra = 30 - sum(s["seconds"] for s in scenes)
    content = [s for s in scenes if s["kind"] not in ("title", "outro")]
    for k in range(int(extra)):
        content[k % len(content)]["seconds"] += 1
    for s in scenes:
        s["line"] = lines.get(s["kind"], "")
    script = " ".join(s["line"] for s in scenes if s["line"])
    recap = {
        "date": today.isoformat(),
        "resultsDate": yesterday,
        "scenes": scenes,
        "script": script,
        "words": len(script.split()),
        "seconds": sum(s["seconds"] for s in scenes),
        "youtubeTitle": f"Bracketology {today.strftime('%-m/%-d')}: {name(ones_today[0]) if ones_today else ''} leads the 1 seeds"
                        + (f", {name(results[0]['winner'])} makes noise" if results and results[0]["upset"] >= 25 else ""),
        "hashtags": "#bracketology #marchmadness #collegebasketball #cbb #shorts",
    }
    (DATA / "recap.json").write_text(json.dumps(recap, separators=(",", ":")))
    return recap


if __name__ == "__main__":
    r = build()
    print(r["youtubeTitle"])
    print(f"{r['words']} words / {r['seconds']} s")
    print(r["script"])
