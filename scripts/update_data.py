#!/usr/bin/env python3
"""Nightly data update for Nasta's Bracket Lab.

Pulls data for every Division I men's basketball team and writes JSON files
into docs/data/, which the website reads.

Sources
  * SportsDataIO  - team list, conferences, colors, records, AP rank
                    (needs the SPORTSDATA_KEY environment variable)
  * ESPN          - game-by-game schedules/results, logos, BPI, SOR, SOS
  * NCAA.com      - NET rankings (used for quads once the season's NET is out)
  * Barttorvik    - T-Rank and Wins Above Bubble (Torvik's published season CSV)

Run it with:   SPORTSDATA_KEY=yourkey python3 scripts/update_data.py
Uses only the Python standard library, so there is nothing to install.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data"
ALIASES = json.loads((Path(__file__).parent / "team_aliases.json").read_text())

ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball"
ESPN_BPI = "https://site.web.api.espn.com/apis/fitt/v3/sports/basketball/mens-college-basketball/powerindex?limit=500"
NET_URL = "https://www.ncaa.com/rankings/basketball-men/d1/ncaa-mens-basketball-net-rankings"
SDIO = "https://api.sportsdata.io/v3/cbb/scores/json"
EASTERN = ZoneInfo("America/New_York")

# NCAA quadrant cutoffs: the opponent's rank must be <= the number to fall in
# that quad. Order: Quad 1, Quad 2, Quad 3 (anything worse is Quad 4).
QUAD_CUTOFFS = {
    "H": (30, 75, 160),   # home
    "N": (50, 100, 200),  # neutral site
    "A": (75, 135, 240),  # away
}


# Short labels for conference names (anything not listed shows as-is).
CONF_SHORT = {
    "American": "AAC", "Atlantic Coast": "ACC", "Atlantic Sun": "ASUN", "Atlantic 10": "A-10",
    "Coastal Athletic Association": "CAA", "Conference USA": "CUSA", "Horizon League": "Horizon",
    "Ivy League": "Ivy", "The Metro": "MAAC", "Mid-American": "MAC", "Mid-Eastern": "MEAC",
    "Missouri Valley": "MVC", "Mountain West": "MWC", "Northeast": "NEC", "Ohio Valley": "OVC",
    "Patriot League": "Patriot", "Southeastern": "SEC", "Southwestern Athletic": "SWAC",
    "West Coast": "WCC", "United Athletic": "UAC",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def log(msg: str) -> None:
    print(msg, flush=True)


def fetch(url: str, *, as_json: bool = True, headers: dict | None = None, tries: int = 4):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (bracket-lab)", **(headers or {})})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read().decode("utf-8")
            return json.loads(body) if as_json else body
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code in (401, 403, 404):
                raise
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)


_ABBR = {
    "fla": "florida", "ill": "illinois", "mich": "michigan", "ky": "kentucky", "ark": "arkansas",
    "ariz": "arizona", "colo": "colorado", "tenn": "tennessee", "caro": "carolina", "ga": "georgia",
    "ala": "alabama", "ind": "indiana", "la": "louisiana", "mo": "missouri", "wash": "washington",
    "conn": "connecticut", "val": "valley", "miss": "mississippi", "okla": "oklahoma", "neb": "nebraska",
    "va": "virginia", "pa": "pennsylvania", "cal": "california", "u": "university", "col": "college",
}


def norm(name: str) -> str:
    """Normalize a school name so the different sources' spellings line up."""
    s = name.lower().replace("&", " and ").replace("é", "e").replace("-", " ")
    s = re.sub(r"\((ny|ca|nc|mn)\)", "", s)        # St. John's (NY) -> St. John's
    s = re.sub(r"\(([a-z]+)\)", r"\1", s)          # Miami (OH) -> Miami OH
    s = re.sub(r"[^a-z0-9. ]", "", s)
    words = []
    for i, w in enumerate(s.split()):
        base = w.rstrip(".")
        if base == "st":
            base = "saint" if i == 0 else "state"
        elif w.endswith("."):
            base = _ABBR.get(base, base)
        if base:
            words.append(base)
    return " ".join(words)


class TeamMatcher:
    """Finds the ESPN team id for a school name from another source."""

    def __init__(self, espn_teams: list[dict]):
        self.keys: dict[str, set[str]] = {}
        for t in espn_teams:
            for k in {t["location"], t["shortDisplayName"], t.get("nickname", ""), t["displayName"]}:
                if k:
                    self.keys.setdefault(norm(k), set()).add(t["id"])

    def find(self, name: str, mascot: str = "") -> str | None:
        if name in ALIASES:
            return ALIASES[name]
        for candidate in (f"{name} {mascot}".strip(), name):
            ids = self.keys.get(norm(candidate), set())
            if len(ids) == 1:
                return next(iter(ids))
        return None


def to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Sources
# --------------------------------------------------------------------------- #
def load_espn_teams() -> list[dict]:
    data = fetch(f"{ESPN}/teams?limit=500")
    teams = [t["team"] for t in data["sports"][0]["leagues"][0]["teams"]]
    log(f"ESPN: {len(teams)} teams")
    return teams


def load_sportsdata(matcher: TeamMatcher) -> dict[str, dict]:
    """SportsDataIO team info, home arena and roster, keyed by ESPN id."""
    key = os.environ.get("SPORTSDATA_KEY", "").strip()
    if not key:
        log("SportsDataIO: SPORTSDATA_KEY not set - skipping (conferences fall back to ESPN)")
        return {}
    auth = {"Ocp-Apim-Subscription-Key": key}
    try:
        conferences = fetch(f"{SDIO}/LeagueHierarchy", headers=auth)
    except Exception as e:  # keep the site updating even if the key expires
        log(f"SportsDataIO: request failed ({e}) - skipping")
        return {}

    def optional(endpoint):
        try:
            return fetch(f"{SDIO}/{endpoint}", headers=auth)
        except Exception as e:
            log(f"SportsDataIO {endpoint}: request failed ({e}) - skipping")
            return []

    stadiums = {s["StadiumID"]: s for s in optional("Stadiums")}
    rosters: dict[int, list] = {}
    for p in optional("PlayersByActive"):
        rosters.setdefault(p.get("TeamID"), []).append(p)

    out, missed = {}, []
    for conf in conferences:
        for t in conf.get("Teams", []):
            if not t.get("Active", True):
                continue
            espn_id = matcher.find(t["School"], t.get("Name", ""))
            if not espn_id:
                missed.append(t["School"])
                continue
            arena = stadiums.get((t.get("Stadium") or {}).get("StadiumID")) or t.get("Stadium")
            out[espn_id] = {
                "conf": conf["Name"],
                "ap": t.get("ApRank"),
                "wins": t.get("Wins"),
                "losses": t.get("Losses"),
                "confWins": t.get("ConferenceWins"),
                "confLosses": t.get("ConferenceLosses"),
                "color": t.get("PrimaryColor"),
                "altColor": t.get("SecondaryColor"),
                "arena": {
                    "name": arena.get("Name"),
                    "city": ", ".join(x for x in (arena.get("City"), arena.get("State")) if x),
                    "capacity": arena.get("Capacity"),
                    "lat": arena.get("GeoLat"),
                    "lon": arena.get("GeoLong"),
                } if arena else None,
                "roster": [
                    {
                        "num": p.get("Jersey"),
                        "name": f"{p.get('FirstName', '')} {p.get('LastName', '')}".strip(),
                        "pos": p.get("Position"),
                        "cls": p.get("Class"),
                        "ht": p.get("Height"),
                        "wt": p.get("Weight"),
                        "home": ", ".join(x for x in (p.get("BirthCity"), p.get("BirthState")) if x),
                    }
                    for p in sorted(rosters.get(t["TeamID"], []), key=lambda p: (p.get("Jersey") is None, p.get("Jersey") or 0))
                ],
            }
    log(f"SportsDataIO: matched {len(out)} teams, {len(stadiums)} stadiums, "
        f"{sum(len(v['roster']) for v in out.values())} players" + (f", unmatched: {missed}" if missed else ""))
    return out


def load_bpi() -> dict[str, dict]:
    data = fetch(ESPN_BPI)
    cats = {c["name"]: c["names"] for c in data["categories"]}
    out = {}
    for row in data["teams"]:
        vals = {}
        for c in row["categories"]:
            names = cats.get(c["name"], [])
            vals.update({n: v for n, v in zip(names, c.get("values", []))})
        out[row["team"]["id"]] = {
            "bpi": round(vals["bpi"], 1) if vals.get("bpi") is not None else None,
            "bpiRank": to_int(vals.get("bpirank")),
            "sor": to_int(vals.get("sorrank")),
            "sos": to_int(vals.get("sospastrank")),
            "ncsos": to_int(vals.get("sosoutofconfpastrank")),
        }
    log(f"ESPN BPI: {len(out)} teams")
    return out


NET_MANUAL = Path(__file__).parent / "net_manual.tsv"


def load_net_manual(matcher: TeamMatcher) -> tuple[dict[str, int], dt.date | None]:
    """Official NET pasted by the owner from stats.ncaa.org (that site blocks automated tools).
    First line carries "date: YYYY-MM-DD"."""
    if not NET_MANUAL.exists():
        return {}, None
    lines = NET_MANUAL.read_text().splitlines()
    m = re.search(r"date:\s*(\d{4}-\d{2}-\d{2})", " ".join(l for l in lines if l.startswith("#")))
    as_of = dt.date.fromisoformat(m.group(1)) if m else None
    rows = [l.split("\t") for l in lines if l and not l.startswith("#")][1:]
    out = {}
    for r in rows:
        espn_id = matcher.find(r[0])
        if espn_id and r[1].strip().isdigit():
            out[espn_id] = int(r[1])
    return out, as_of


def load_net(matcher: TeamMatcher, season_start: dt.date) -> tuple[dict[str, int], str | None]:
    """NET rank keyed by ESPN id: NCAA.com's page, or the owner's pasted copy of the official
    nitty gritty when that's newer (NCAA.com can lag the official release)."""
    web, web_as_of = load_net_ncaa_com(matcher, season_start)
    manual, manual_as_of = load_net_manual(matcher)
    web_date = dt.date.fromisoformat(web_as_of) if web_as_of else None
    if manual and manual_as_of and manual_as_of >= season_start and (not web or not web_date or manual_as_of > web_date):
        log(f"NET: using the pasted official NET from {manual_as_of} ({len(manual)} teams)")
        return manual, manual_as_of.isoformat()
    return web, web_as_of


def load_net_ncaa_com(matcher: TeamMatcher, season_start: dt.date) -> tuple[dict[str, int], str | None]:
    """NET rank keyed by ESPN id. Empty if the NCAA hasn't released this season's NET yet."""
    try:
        page = fetch(NET_URL, as_json=False)
    except Exception as e:
        log(f"NET: request failed ({e})")
        return {}, None
    m = re.search(r"Through Games ([A-Za-z]{3})\.? (\d{1,2}),? (\d{4})", page)
    as_of = None
    if m:
        as_of = dt.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
        if as_of < season_start:
            log(f"NET: page is still last season's final rankings (through {as_of}) - not used yet")
            return {}, None
    out, missed = {}, []
    for row in re.findall(r"<tr>(.*?)</tr>", page, re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) < 2 or not cells[0].isdigit():
            continue
        espn_id = matcher.find(cells[1])
        if espn_id:
            out[espn_id] = int(cells[0])
        else:
            missed.append(cells[1])
    log(f"NET: {len(out)} teams through {as_of}" + (f", unmatched: {missed}" if missed else ""))
    return out, as_of.isoformat() if as_of else None


TORVIK_CACHE = OUT / "torvik_cache.json"


def load_torvik(matcher: TeamMatcher, season_year: int, use_cache: bool = True) -> tuple[dict[str, dict], str | None]:
    """T-Rank, WAB and ratings keyed by ESPN id, from Torvik's published season file.

    Returns (teams, stale_date). Torvik's host (CloudFront) blocks GitHub's servers, so a nightly
    task elsewhere (scripts/fetch_torvik.py, run with Bart Torvik's OK) saves the file to
    docs/data/torvik_cache.json first. When the download here fails, that copy is used;
    stale_date is set only if the copy is older than today. Don't disguise requests to get
    around the block."""
    try:
        text = fetch(f"https://barttorvik.com/{season_year}_team_results.csv", as_json=False)
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows or "WAB" not in rows[0]:
            raise ValueError("unexpected file contents")
    except Exception as e:
        if use_cache and TORVIK_CACHE.exists():
            cache = json.loads(TORVIK_CACHE.read_text())
            today = dt.datetime.now(EASTERN).date().isoformat()
            log(f"Torvik: download failed ({e}) - using the saved copy from {cache['date']}")
            return cache["teams"], (cache["date"] if cache["date"] < today else None)
        log(f"Torvik: request failed ({e}) and no saved copy - skipping")
        return {}, None
    out, missed = {}, []
    for r in rows:
        espn_id = matcher.find(r["team"])
        if not espn_id:
            missed.append(r["team"])
            continue
        wab = r.get("WAB")
        def num(key):
            try:
                return round(float(r[key]), 2)
            except (KeyError, TypeError, ValueError):
                return None

        out[espn_id] = {
            "trank": to_int(r.get("rank")),
            "wab": round(float(wab), 1) if wab not in (None, "") else None,
            "wabRank": to_int(r.get("WAB Rk")),
            # Adjusted offense/defense (points per 100 possessions) and tempo, used to predict games.
            "adjO": num("adjoe"),
            "adjD": num("adjde"),
            "tempo": num("adjt"),
        }
    log(f"Torvik: {len(out)} teams" + (f", unmatched: {missed}" if missed else ""))
    if len(out) > 300:
        TORVIK_CACHE.write_text(json.dumps({"date": dt.datetime.now(EASTERN).date().isoformat(), "teams": out},
                                           separators=(",", ":")))
    return out, None


def load_espn_conferences() -> dict[str, str]:
    """Fallback conference lookup (ESPN team id -> conference name)."""
    try:
        data = fetch("https://site.api.espn.com/apis/v2/sports/basketball/mens-college-basketball/standings")
    except Exception:
        return {}
    out = {}
    for conf in data.get("children", []):
        for entry in conf.get("standings", {}).get("entries", []):
            out[entry["team"]["id"]] = conf.get("shortName") or conf.get("name")
    return out


def load_schedule(team_id: str) -> list[dict]:
    games = []
    for season_type in (2, 3):  # regular season (incl. conf tournaments), then postseason
        try:
            data = fetch(f"{ESPN}/teams/{team_id}/schedule?seasontype={season_type}")
        except Exception as e:
            if season_type == 2:
                log(f"  schedule failed for {team_id}: {e}")
            continue
        games.extend(data.get("events", []))
    return games


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #
def quad_for(loc: str, opp_rank: int | None, opp_is_d1: bool) -> int | None:
    if not opp_is_d1:
        return 0  # 0 = non-Division I opponent
    if opp_rank is None:
        return None
    for q, cutoff in enumerate(QUAD_CUTOFFS[loc], start=1):
        if opp_rank <= cutoff:
            return q
    return 4


def parse_game(event: dict, team_id: str) -> dict | None:
    comp = event["competitions"][0]
    me = next((c for c in comp["competitors"] if c["id"] == team_id), None)
    opp = next((c for c in comp["competitors"] if c["id"] != team_id), None)
    if not me or not opp:
        return None
    status = comp.get("status", {}).get("type", {})
    if status.get("name") in ("STATUS_CANCELED", "STATUS_POSTPONED"):
        return None
    when = dt.datetime.fromisoformat(event["date"].replace("Z", "+00:00")).astimezone(EASTERN)
    loc = "N" if comp.get("neutralSite") else ("H" if me["homeAway"] == "home" else "A")
    game = {
        "id": event["id"],
        "date": when.date().isoformat(),
        "time": when.strftime("%-I:%M %p") if comp.get("timeValid", True) else None,
        "loc": loc,
        "oppId": opp["id"],
        "oppName": opp["team"].get("location") or opp["team"].get("displayName"),
        "final": bool(status.get("completed")),
    }
    if game["final"]:
        def score(c):
            s = c.get("score")
            return to_int(s.get("value") if isinstance(s, dict) else s)
        my, their = score(me), score(opp)
        game["score"] = f"{my}-{their}"
        game["result"] = "W" if me.get("winner") or (my is not None and their is not None and my > their) else "L"
    return game


# Master Rank (from the owner's old Power BI report): the average of a team's rankings.
# KenPom and KPI were part of the original; they have no free daily feed, so they're left out.
MASTER_SYSTEMS = {"bpiRank": "BPI", "net": "NET", "sor": "SOR", "trank": "Torvik", "wabRank": "WAB"}


def add_master_rank(teams_out: list[dict]) -> None:
    """Adds masterAvg (average of available ranks) and masterRank (1 = best average)."""
    # Only use a system once it's out for (nearly) every team, e.g. NET from December.
    used = [k for k in MASTER_SYSTEMS if sum(1 for t in teams_out if t.get(k)) >= 300]
    for t in teams_out:
        ranks = [t[k] for k in used if t.get(k)]
        t["masterAvg"] = round(sum(ranks) / len(ranks), 1) if len(ranks) == len(used) else None
    ordered = sorted((t for t in teams_out if t["masterAvg"] is not None), key=lambda t: t["masterAvg"])
    for i, t in enumerate(ordered, 1):
        t["masterRank"] = i
    for t in teams_out:
        t.setdefault("masterRank", None)
    log(f"Master Rank: average of {', '.join(MASTER_SYSTEMS[k] for k in used)}")
    MASTER_USED[:] = [MASTER_SYSTEMS[k] for k in used]


MASTER_USED: list[str] = []


def build_bracket(teams_out: list[dict]) -> dict:
    """Projected seed list + bubble watch. Also adds projSeed/bidChance to each team."""
    import bracket_model as bm

    hist = bm.load_history()
    eligible = [t for t in teams_out if t.get("wabRank") and t.get("trank")]
    rows = [{"id": t["id"], "conf": t["conf"], "wab_rank": t["wabRank"], "trank": t["trank"],
             "net": t.get("net"), "sor": t.get("sor")} for t in eligible]
    # Use a seeding ranking only once it's out for (nearly) every team, e.g. NET from December.
    seed_feats = [f for f in bm.SEED_FEATURES if sum(1 for r in rows if r.get(f)) >= 300]
    model = bm.train(hist, bm.SELECT_FEATURES, seed_feats)

    # Projected automatic qualifier per conference: best conference record once league play
    # has started, otherwise the best Torvik team. Independents have no automatic bid.
    by_conf: dict[str, list[dict]] = {}
    for t in eligible:
        if t["conf"] not in ("Independent", "Independents"):
            by_conf.setdefault(t["conf"], []).append(t)

    def conf_key(t):
        games = t["confWins"] + t["confLosses"]
        return (-(t["confWins"] / games) if games else 0, t["trank"])

    auto_ids = {min(group, key=conf_key)["id"] for group in by_conf.values()}
    field, bubble = bm.project(rows, model, auto_ids)

    slim = lambda r: {k: r[k] for k in ("id", "seed", "overall", "bid", "firstFour")} | {"chance": round(r["chance"], 3)}  # noqa: E731
    by_id = {t["id"]: t for t in teams_out}
    for r in rows:
        by_id[r["id"]]["bidChance"] = round(r["chance"], 3)
    for r in field:
        by_id[r["id"]]["projSeed"] = r["seed"]
    labels = {"wab_rank": "WAB", "trank": "Torvik", "net": "NET", "sor": "SOR"}
    return {
        "fieldSize": bm.FIELD_SIZE,
        "field": [slim(r) for r in field],
        "bubble": {k: [{"id": r["id"], "chance": round(r["chance"], 3)} for r in v] for k, v in bubble.items()},
        "selectUses": [labels[f] for f in bm.SELECT_FEATURES],
        "seedUses": [labels[f] for f in seed_feats],
        "backtest": bm.backtest(hist, bm.SELECT_FEATURES, seed_feats),
        "guide": bm.guide(hist),
        "guideSeasons": bm.guide_seasons(hist),
        "seasons": sorted({r["year"] for r in hist}),
    }


def project_season(teams_out: list[dict], games_by_team: dict[str, list[dict]]) -> dict:
    """Simulate the rest of the season; adds team["proj"] and each upcoming game's winProb."""
    import bracket_model as bm
    import simulate as sm

    ready = [t for t in teams_out if t.get("adjO") and t.get("trank") and t.get("wab") is not None]
    if len(ready) < 300:
        log("Projection: Torvik ratings missing - skipping")
        return {}
    predictor = sm.Predictor(teams_out)
    # Future NET/SOR can't be projected (formulas aren't public), so the projection seeds on
    # projected WAB + Torvik, the rankings we can play forward.
    model = bm.train(bm.load_history(), bm.SELECT_FEATURES, ["wab_rank", "trank"])
    proj, field, bubble, games = sm.simulate(teams_out, games_by_team, predictor, bm, model)
    check = sm.calibrate(teams_out, games_by_team, sm.Predictor)

    for t in teams_out:
        p = proj.get(t["id"])
        if not p:
            continue
        # Expected final quad records: current record + win chance of each remaining game.
        q = {k: list(v) for k, v in t["quads"].items()}
        for g in games_by_team[t["id"]]:
            if not g["final"] and g.get("quad") is not None and g.get("winProb") is not None:
                q[str(g["quad"])][0] += g["winProb"]
                q[str(g["quad"])][1] += 1 - g["winProb"]
        p["quads"] = {k: [round(v[0], 1), round(v[1], 1)] for k, v in q.items()}
        t["proj"] = p

    slim = lambda r: {k: r[k] for k in ("id", "seed", "overall", "bid", "firstFour")} | {"chance": round(r["chance"], 3)}  # noqa: E731
    log(f"Projection: {sm.N_SIMS} simulated seasons, {len(games)} remaining games; "
        f"game model {check['accuracy']:.1%} right on {check['games']} finished games")
    return {
        "sims": sm.N_SIMS,
        "remainingGames": len(games),
        "gameAccuracy": check["accuracy"],
        "gamesChecked": check["games"],
        "seedUses": ["WAB", "Torvik"],
        "field": [slim(r) for r in field],
        "bubble": {k: [{"id": r["id"], "chance": round(r["chance"], 3)} for r in v] for k, v in bubble.items()},
    }


# --------------------------------------------------------------------------- #
# History: daily snapshots -> trend lines and movers
# --------------------------------------------------------------------------- #
HISTORY = OUT / "history"
SNAP_KEYS = ("wins", "losses", "ap", "net", "bpiRank", "sor", "trank", "wab", "wabRank", "sos", "ncsos", "quads",
             "masterAvg", "masterRank")
TREND_SERIES = {"master": "masterRank", "net": "net", "bpi": "bpiRank", "torvik": "trank", "sor": "sor",
                "wab": "wabRank", "odds": "inField"}


def save_snapshot(teams_out: list[dict], rank_source: str) -> None:
    """Today's rankings and tournament odds for every team (docs/data/history/<date>.json)."""
    HISTORY.mkdir(exist_ok=True)
    teams = {}
    for t in teams_out:
        row = {k: t.get(k) for k in SNAP_KEYS}
        row["inField"] = (t.get("proj") or {}).get("inField")
        row["projSeed"] = (t.get("proj") or {}).get("projSeed")
        teams[t["id"]] = row
    date = dt.datetime.now(EASTERN).date().isoformat()
    (HISTORY / f"{date}.json").write_text(json.dumps(
        {"date": date, "quadSource": rank_source, "teams": teams}, separators=(",", ":")))


def _snapshot_master(teams: dict) -> None:
    """Fill in Master Rank for older snapshots saved before it existed (same rule as today)."""
    if sum(1 for r in teams.values() if r.get("masterRank")) >= 300:
        return
    used = [k for k in MASTER_SYSTEMS if sum(1 for r in teams.values() if r.get(k)) >= 300]
    avgs = {}
    for tid, r in teams.items():
        ranks = [r[k] for k in used if r.get(k)]
        if used and len(ranks) == len(used):
            avgs[tid] = sum(ranks) / len(ranks)
    for i, tid in enumerate(sorted(avgs, key=avgs.get), 1):
        teams[tid]["masterRank"] = i


def build_trends() -> dict:
    """Per-team daily series for the trend charts: {"dates": [...], "teams": {id: {series: [...]}}}."""
    snaps = []
    for f in sorted(HISTORY.glob("*.json")):
        try:
            snap = json.loads(f.read_text())
        except ValueError:
            continue
        _snapshot_master(snap["teams"])
        snaps.append(snap)
    dates = [s["date"] for s in snaps]
    teams: dict[str, dict] = {}
    for i, snap in enumerate(snaps):
        for tid, r in snap["teams"].items():
            t = teams.setdefault(tid, {"dates": dates, **{k: [None] * len(snaps) for k in TREND_SERIES}})
            for name, key in TREND_SERIES.items():
                t[name][i] = r.get(key)
    return {"dates": dates, "teams": teams}


def build_movers(trends: dict, n: int = 8) -> dict | None:
    """Biggest risers/fallers over about the last week: bid odds when we have a week of them,
    otherwise Master Rank."""
    dates = trends["dates"]
    if len(dates) < 2:
        return None
    today = dt.date.fromisoformat(dates[-1])
    teams = trends["teams"]

    def coverage(series, i):
        return sum(1 for t in teams.values() if t[series][i] is not None)

    def base_index(series):
        options = [i for i in range(len(dates) - 1) if coverage(series, i) >= 300]
        if not options:
            return None
        target = today - dt.timedelta(days=7)
        return min(options, key=lambda i: abs((dt.date.fromisoformat(dates[i]) - target).days))

    b = base_index("odds") if coverage("odds", len(dates) - 1) >= 300 else None
    if b is not None:
        rows = []
        for tid, t in teams.items():
            a, z = t["odds"][b], t["odds"][-1]
            if a is not None and z is not None and abs(z - a) >= 0.005:
                rows.append({"id": tid, "from": round(a, 3), "to": round(z, 3), "change": round(z - a, 3)})
        metric = "odds"
    else:
        b = base_index("master")
        if b is None:
            return None
        rows = []
        for tid, t in teams.items():
            a, z = t["master"][b], t["master"][-1]
            if a and z and min(a, z) <= 100 and a != z:   # keep it to teams that matter
                rows.append({"id": tid, "from": a, "to": z, "change": a - z})  # positive = moved up
        metric = "master"
    rows.sort(key=lambda r: -r["change"])
    return {"metric": metric, "since": dates[b], "to": dates[-1],
            "up": [r for r in rows if r["change"] > 0][:n],
            "down": [r for r in rows if r["change"] < 0][::-1][:n]}


def add_brackets(bracket: dict, teams_out: list[dict], games_by_team: dict[str, list[dict]]) -> None:
    """Full 76-team bracket (regions, sites, Opening Round) for both the today and projected fields."""
    import bracketing

    by_id = {t["id"]: t for t in teams_out}
    h2h: dict[frozenset, int] = {}
    for tid, games in games_by_team.items():
        for g in games:
            if g["oppId"] in by_id and tid < g["oppId"]:   # count each game once
                key = frozenset((tid, g["oppId"]))
                h2h[key] = h2h.get(key, 0) + 1
    for view in (bracket, bracket.get("projected") or {}):
        if view.get("field"):
            try:
                view["bracket"] = bracketing.build(view["field"], by_id, h2h)
            except Exception as e:  # never let bracketing break the nightly update
                log(f"Bracket build failed: {e}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "team").mkdir(exist_ok=True)

    espn_teams = load_espn_teams()
    matcher = TeamMatcher(espn_teams)
    bpi = load_bpi()
    season_start = dt.date(dt.date.today().year if dt.date.today().month >= 7 else dt.date.today().year - 1, 11, 1)
    net, net_as_of = load_net(matcher, season_start)
    sdio = load_sportsdata(matcher)
    torvik, torvik_stale = load_torvik(matcher, season_start.year + 1)
    espn_conf = load_espn_conferences() if len(sdio) < 300 else {}

    d1_ids = {t["id"] for t in espn_teams}
    rank_source = "NET" if len(net) > 300 else "BPI"
    rank_of = (lambda i: net.get(i)) if rank_source == "NET" else (lambda i: bpi.get(i, {}).get("bpiRank"))
    log(f"Quads computed from: {rank_source}")

    log("Fetching schedules for every team...")
    ids = sorted(d1_ids)
    with ThreadPoolExecutor(max_workers=8) as pool:
        schedules = dict(zip(ids, pool.map(load_schedule, ids)))

    teams_out = []
    games_by_team: dict[str, list[dict]] = {}
    rosters: dict[str, list[dict]] = {}
    for t in sorted(espn_teams, key=lambda x: x["location"]):
        tid = t["id"]
        s = sdio.get(tid, {})
        b = bpi.get(tid, {})
        conf = s.get("conf") or espn_conf.get(tid) or "Independent"

        games, seen = [], set()
        for ev in schedules.get(tid, []):
            g = parse_game(ev, tid)
            if not g or g["id"] in seen:
                continue
            seen.add(g["id"])
            g["oppRank"] = rank_of(g["oppId"]) if g["oppId"] in d1_ids else None
            g["quad"] = quad_for(g["loc"], g["oppRank"], g["oppId"] in d1_ids)
            games.append(g)
        games.sort(key=lambda g: (g["date"], g["time"] or ""))

        quads = {str(q): [0, 0] for q in range(5)}
        wins = losses = 0
        lost_to = []
        for g in games:
            if not g["final"]:
                continue
            won = g["result"] == "W"
            wins += won
            losses += not won
            if g["quad"] is not None:
                quads[str(g["quad"])][0 if won else 1] += 1
            if not won and re.fullmatch(r"\d+-\d+", g["score"]):
                my, their = (int(x) for x in g["score"].split("-"))
                lost_to.append({"oppId": g["oppId"], "oppName": g["oppName"], "by": their - my,
                                "date": g["date"], "loc": g["loc"]})

        logo = next((l["href"] for l in t.get("logos", []) if "default" in l.get("rel", [])), None)
        team = {
            "id": tid,
            "name": t["location"],
            "short": t["shortDisplayName"],
            "mascot": t["name"],
            "abbr": t["abbreviation"],
            "conf": conf,
            "confShort": CONF_SHORT.get(conf, conf),
            "logo": logo,
            "color": (s.get("color") or t.get("color") or "1d3461").lower(),
            "altColor": (s.get("altColor") or t.get("alternateColor") or "ffffff").lower(),
            "wins": wins,
            "losses": losses,
            "confWins": s.get("confWins", 0) or 0,
            "confLosses": s.get("confLosses", 0) or 0,
            "ap": s.get("ap"),
            "net": net.get(tid),
            **b,
            **torvik.get(tid, {"trank": None, "wab": None, "wabRank": None}),
            "quads": quads,
            "lostTo": lost_to,
            "marginOfDefeat": sum(x["by"] for x in lost_to),
            "arena": s.get("arena"),
        }
        teams_out.append(team)
        games_by_team[tid] = games
        rosters[tid] = s.get("roster", [])

    add_master_rank(teams_out)
    bracket = build_bracket(teams_out)
    bracket["projected"] = project_season(teams_out, games_by_team)
    add_brackets(bracket, teams_out, games_by_team)
    save_snapshot(teams_out, rank_source)
    trends = build_trends()
    bracket["movers"] = build_movers(trends)
    for tid, games in games_by_team.items():
        (OUT / "team" / f"{tid}.json").write_text(json.dumps(
            {"id": tid, "games": games, "roster": rosters[tid], "trend": trends["teams"].get(tid)},
            separators=(",", ":")))
    (OUT / "bracket.json").write_text(json.dumps(bracket, separators=(",", ":")))

    meta = {
        "updated": dt.datetime.now(EASTERN).strftime("%Y-%m-%d %I:%M %p ET"),
        "season": f"{season_start.year}-{str(season_start.year + 1)[-2:]}",
        "quadSource": rank_source,
        "netAsOf": net_as_of,
        "sims": (bracket.get("projected") or {}).get("sims"),
        "torvikStale": torvik_stale,
        "masterUses": MASTER_USED,
        "teams": teams_out,
    }
    (OUT / "teams.json").write_text(json.dumps(meta, separators=(",", ":")))

    try:  # daily recap for the YouTube Short (docs/data/recap.json)
        import recap
        r = recap.build()
        log(f"Recap: {r['words']} words, {r['seconds']} s")
    except Exception as e:
        log(f"Recap failed: {e}")
    log(f"Wrote {len(teams_out)} teams to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
