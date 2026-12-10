"""Turns a projected seed list into a full 76-team bracket (Python standard library only).

Follows the NCAA's "Principles and Procedures for Establishing the Bracket" (2026-27 edition):
  * 1 seeds go in first, in true seed order; each picks its closest first/second-round site
    and closest region. The overall No. 1 and No. 4 regions meet in one national semifinal,
    No. 2 and No. 3 in the other.
  * If all four 1 seeds would play at Thursday/Saturday sites, the fourth moves to its closest
    Friday/Sunday site (its 16 seed comes from a Wednesday Opening Round game). Same for 2 seeds.
  * Lines 2-4 go in next in true seed order. The first four teams from a conference on lines
    1-4 go to different regions (unless it has five or more there), and the best 2 seed never
    shares a region with the overall No. 1 seed.
  * Region totals of the top-four lines' true seeds should be within 6 points; same-line swaps
    that shrink a bigger gap are tried without breaking any rule.
  * Seeds 5-16 go in line by line, each to the allowed region whose first/second-round site is
    closest to campus.
  * Same-conference teams (league with fewer than 9 bids) that met 3+ times can't meet before
    the regional final, twice before the regional semifinal, otherwise not in the first round.
  * Non-conference regular-season rematches are avoided in the first round when possible.
  * Opening Round: last at-large vs second-to-last, etc.; seed 65 vs 66 ... 75 vs 76. Pairs go to
    the closer of Dayton and Wichita (six games each).

Not modeled: the "more than three games in a building" rule and host-school restrictions (no
data on where teams play neutral-site games), and the two-year natural-region history.
"""

from __future__ import annotations

import math

# 2027 sites (NCAA.com). Days: first/second round on Thu/Sat or Fri/Sun.
SITES = {
    "Pittsburgh": {"venue": "PPG Paints Arena", "lat": 40.4396, "lon": -79.9893, "days": "Thu/Sat"},
    "Omaha": {"venue": "CHI Health Center", "lat": 41.2628, "lon": -95.9283, "days": "Thu/Sat"},
    "Fort Worth": {"venue": "Dickies Arena", "lat": 32.7475, "lon": -97.3683, "days": "Thu/Sat"},
    "Spokane": {"venue": "Numerica Veterans Arena", "lat": 47.6676, "lon": -117.4134, "days": "Thu/Sat"},
    "Charlotte": {"venue": "Spectrum Center", "lat": 35.2251, "lon": -80.8392, "days": "Fri/Sun"},
    "Minneapolis": {"venue": "Target Center", "lat": 44.9795, "lon": -93.2761, "days": "Fri/Sun"},
    "Louisville": {"venue": "KFC Yum! Center", "lat": 38.2575, "lon": -85.7535, "days": "Fri/Sun"},
    "Sacramento": {"venue": "Golden 1 Center", "lat": 38.5802, "lon": -121.4997, "days": "Fri/Sun"},
}
REGIONS = {
    "South": {"city": "San Antonio", "venue": "Frost Bank Center", "lat": 29.4270, "lon": -98.4375},
    "West": {"city": "Los Angeles", "venue": "Crypto.com Arena", "lat": 34.0430, "lon": -118.2673},
    "Midwest": {"city": "Kansas City", "venue": "T-Mobile Center", "lat": 39.0975, "lon": -94.5800},
    "East": {"city": "New York", "venue": "Madison Square Garden", "lat": 40.7505, "lon": -73.9934},
}
OPENING_SITES = {
    "Dayton": {"venue": "UD Arena", "lat": 39.7397, "lon": -84.1814},
    "Wichita": {"venue": "INTRUST Bank Arena", "lat": 37.6839, "lon": -97.3317},
}
# Bracket order within a region (top to bottom) and which top-four seed anchors each pod.
ORDER = [1, 16, 8, 9, 5, 12, 4, 13, 6, 11, 3, 14, 7, 10, 2, 15]
ANCHOR = {s: a for a, group in {1: (1, 16, 8, 9), 4: (4, 13, 5, 12), 3: (3, 14, 6, 11), 2: (2, 15, 7, 10)}.items()
          for s in group}
ROUND_NAMES = {1: "first round", 2: "second round", 3: "regional semifinal", 4: "regional final"}


def miles(a, b):
    if a.get("lat") is None or b.get("lat") is None:
        return 1500.0  # unknown campus location: treat as far from everywhere
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def meet_round(seed_a, seed_b):
    """Earliest round two seeds in the same region could meet."""
    i, j = ORDER.index(seed_a), ORDER.index(seed_b)
    for rnd, size in ((1, 2), (2, 4), (3, 8)):
        if i // size == j // size:
            return rnd
    return 4


def build(field, teams, h2h):
    """field: projected field rows {id, seed, overall, bid, firstFour}.
    teams: id -> team dict (conf, name, arena lat/lon).
    h2h: frozenset({a, b}) -> games scheduled/played between them this season.
    Returns a JSON-ready bracket."""
    loc = {tid: (t.get("arena") or {}) for tid, t in teams.items()}
    conf = {tid: t["conf"] for tid, t in teams.items()}
    field = sorted(field, key=lambda r: r["overall"])
    bids_by_conf = {}
    for r in field:
        bids_by_conf[conf[r["id"]]] = bids_by_conf.get(conf[r["id"]], 0) + 1
    notes = []

    # ---- units: single teams, or Opening Round pairs sharing one bracket spot ----
    ff_at_large = [r for r in field if r["firstFour"] and r["bid"] == "at-large"]
    ff_auto = [r for r in field if r["firstFour"] and r["bid"] == "auto"]
    def pair_up(group):
        """Last vs second-to-last, third-to-last vs fourth-to-last, ... skipping ahead to the next
        team when the natural opponent is from the same conference (principles first)."""
        def solve(rest):
            if len(rest) < 2:
                return []
            a = rest[0]
            for k in range(1, len(rest)):          # nearest legal opponent first
                if conf[rest[k]["id"]] != conf[a["id"]]:
                    tail = solve(rest[1:k] + rest[k + 1:])
                    if tail is not None:
                        return [[a, rest[k]]] + tail
            return None

        order = group[::-1]
        found = solve(order)
        if found is not None:
            return found
        return [order[i:i + 2] for i in range(0, len(order) - 1, 2)]  # no legal set exists

    pairs = pair_up(ff_at_large) + pair_up(ff_auto)
    paired = {r["id"] for p in pairs for r in p}
    units = [{"ids": [r["id"]], "overall": r["overall"]} for r in field if r["id"] not in paired]
    for p in pairs:
        units.append({"ids": [r["id"] for r in p], "overall": sum(r["overall"] for r in p) / len(p), "opening": True})
    # 64 bracket spots, four per seed line, in seed-list order (automatic-bid pairs stay at the bottom).
    units.sort(key=lambda u: (any(i in {r["id"] for r in ff_auto} for i in u["ids"]), u["overall"]))
    by_line = {}
    for k, u in enumerate(units[:64]):
        u["seed"] = k // 4 + 1
        by_line.setdefault(u["seed"], []).append(u)

    region_of = {}      # team id -> region
    seed_of = {}        # team id -> bracket seed
    placed = {r: {} for r in REGIONS}   # region -> seed -> unit
    pod_site = {}       # (region, anchor seed) -> site name

    def unit_loc(u):
        pts = [loc[i] for i in u["ids"] if loc[i].get("lat") is not None]
        if not pts:
            return {}
        return {"lat": sum(p["lat"] for p in pts) / len(pts), "lon": sum(p["lon"] for p in pts) / len(pts)}

    def required_round(a, b):
        if conf[a] != conf[b] or bids_by_conf.get(conf[a], 0) >= 9:
            return 1
        n = h2h.get(frozenset((a, b)), 0)
        return 4 if n >= 3 else 3 if n == 2 else 2

    def violations(u, region, seed):
        """Rule breaks if unit u sits at `seed` in `region` (list of strings; empty = allowed)."""
        out = []
        for other_seed, other in placed[region].items():
            rnd = meet_round(seed, other_seed)
            for a in u["ids"]:
                for b in other["ids"]:
                    need = required_round(a, b)
                    if rnd < need:
                        out.append(f"{teams[a]['name']} and {teams[b]['name']} could meet in the {ROUND_NAMES[rnd]}")
        if seed <= 4:
            c = conf[u["ids"][0]]
            top = sum(1 for line in range(1, 5) for v in by_line.get(line, []) if conf[v["ids"][0]] == c)
            if top < 5 and any(s <= 4 and conf[v["ids"][0]] == c for s, v in placed[region].items()):
                out.append(f"two {c} teams on the top four lines in one region")
        return out

    def rematch_penalty(u, region, seed):
        opp = 17 - seed  # first-round opponent seed
        other = placed[region].get(opp)
        if not other:
            return 0
        return sum(h2h.get(frozenset((a, b)), 0) for a in u["ids"] for b in other["ids"]
                   if conf[a] != conf[b])

    def put(u, region, seed):
        placed[region][seed] = u
        for i in u["ids"]:
            region_of[i], seed_of[i] = region, seed

    def swap_in(u, line, open_regions):
        """No open region works: swap with a same-line team in another region if both then fit."""
        for r0 in open_regions:
            for r1 in REGIONS:
                v = placed[r1].get(line)
                if not v or r1 == r0:
                    continue
                del placed[r1][line]
                fits = not violations(u, r1, line) and not violations(v, r0, line)
                placed[r1][line] = v
                if fits:
                    put(v, r0, line)
                    put(u, r1, line)
                    if line <= 4:
                        pod_site[(r0, line)] = v.get("site")
                        pod_site[(r1, line)] = u.get("site")
                    return True
        return False

    # ---- 1. lines 1-4: first/second-round site, then region ----
    site_load = {s: 0 for s in SITES}
    one_seed_regions = []
    for line in range(1, 5):
        for u in by_line.get(line, []):
            here = unit_loc(u)
            site = min((s for s in SITES if site_load[s] < 2), key=lambda s: miles(here, SITES[s]))
            u["site"] = site
            site_load[site] += 1
        # Friday/Sunday rule for the 1 and 2 lines
        if line in (1, 2) and by_line.get(line) and all(SITES[u["site"]]["days"] == "Thu/Sat" for u in by_line[line]):
            last = by_line[line][-1]
            site_load[last["site"]] -= 1
            options = [s for s in SITES if SITES[s]["days"] == "Fri/Sun" and site_load[s] < 2]
            if options:
                last["site"] = min(options, key=lambda s: miles(unit_loc(last), SITES[s]))
                site_load[last["site"]] += 1
                notes.append(f"{teams[last['ids'][0]]['name']} moved to a Friday/Sunday site so its Opening Round opponent can travel")
        for u in by_line.get(line, []):
            open_regions = [r for r in REGIONS if line not in placed[r]]
            allowed = [r for r in open_regions if not violations(u, r, line)]
            if line == 2 and u is by_line[2][0] and one_seed_regions:
                allowed = [r for r in allowed if r != one_seed_regions[0]] or allowed
            if not allowed and swap_in(u, line, open_regions):
                if line == 1:
                    one_seed_regions.append(region_of[u["ids"][0]])
                continue
            pool = allowed or open_regions
            if not allowed:
                notes.append(f"{teams[u['ids'][0]]['name']}: no region met every rule ({violations(u, pool[0], line)[0]})")
            region = min(pool, key=lambda r: miles(unit_loc(u), REGIONS[r]))
            put(u, region, line)
            pod_site[(region, line)] = u["site"]
            if line == 1:
                one_seed_regions.append(region)

    # ---- 2. balance check on the top four lines (true seed totals) ----
    def totals():
        return {r: sum(placed[r][s]["overall"] for s in range(1, 5) if s in placed[r]) for r in REGIONS}

    for _ in range(12):
        tot = totals()
        spread = max(tot.values()) - min(tot.values())
        if spread <= 6:
            break
        best = None
        for line in (4, 3, 2):
            for r1 in REGIONS:
                for r2 in REGIONS:
                    if r1 >= r2 or line not in placed[r1] or line not in placed[r2]:
                        continue
                    u1, u2 = placed[r1][line], placed[r2][line]
                    del placed[r1][line], placed[r2][line]
                    ok = not violations(u2, r1, line) and not violations(u1, r2, line)
                    placed[r1][line], placed[r2][line] = u2, u1
                    t = totals()
                    new = max(t.values()) - min(t.values())
                    placed[r1][line], placed[r2][line] = u1, u2
                    if ok and new < spread and (best is None or new < best[0]):
                        best = (new, line, r1, r2)
        if not best:
            break
        _, line, r1, r2 = best
        u1, u2 = placed[r1][line], placed[r2][line]
        put(u2, r1, line)
        put(u1, r2, line)
        pod_site[(r1, line)], pod_site[(r2, line)] = u2["site"], u1["site"]

    # ---- 3. lines 5-16, each to the allowed region with the closest pod site ----
    for line in range(5, 17):
        for u in by_line.get(line, []):
            open_regions = [r for r in REGIONS if line not in placed[r]]
            if not open_regions:
                continue
            here = unit_loc(u)
            allowed = [r for r in open_regions if not violations(u, r, line)]
            if not allowed and swap_in(u, line, open_regions):
                continue
            pool = allowed or open_regions
            if not allowed:
                notes.append(f"{teams[u['ids'][0]]['name']}: no region met every rule ({violations(u, pool[0], line)[0]})")
            region = min(pool, key=lambda r: (rematch_penalty(u, r, line),
                                              miles(here, SITES[pod_site.get((r, ANCHOR[line]), 'Louisville')])))
            put(u, region, line)

    # ---- 4. Opening Round sites (closest, six games per site) ----
    load = {s: 0 for s in OPENING_SITES}
    opening = []
    for p in sorted(pairs, key=lambda p: -max(r["overall"] for r in p)):
        ids = [r["id"] for r in p]
        here = unit_loc({"ids": ids})
        site = min((s for s in OPENING_SITES if load[s] < 6), key=lambda s: miles(here, OPENING_SITES[s]))
        load[site] += 1
        opening.append({"teams": ids, "site": site, "seed": seed_of.get(ids[0]), "region": region_of.get(ids[0]),
                        "bid": p[0]["bid"]})
    opening.sort(key=lambda g: (g["seed"] or 99, g["region"] or ""))

    # ---- output ----
    ones = {placed[r][1]["ids"][0]: r for r in REGIONS if 1 in placed[r]}
    ones_order = sorted(ones, key=lambda i: next(u["overall"] for u in by_line[1] if u["ids"][0] == i))
    rr = [ones[i] for i in ones_order]
    final_four = [[rr[0], rr[3]], [rr[1], rr[2]]] if len(rr) == 4 else []
    regions_out = []
    for r, info in REGIONS.items():
        slots = []
        for s in ORDER:
            u = placed[r].get(s)
            site = pod_site.get((r, ANCHOR[s]))
            slots.append({"seed": s, "teams": u["ids"] if u else [], "site": site,
                          "days": SITES[site]["days"] if site else None})
        regions_out.append({"name": r, "city": info["city"], "venue": info["venue"],
                            "topSeedTotal": totals()[r], "slots": slots})
    tot = totals()
    return {
        "regions": regions_out,
        "finalFour": final_four,
        "opening": opening,
        "balanceSpread": max(tot.values()) - min(tot.values()),
        "notes": notes,
        "sites": {k: {"venue": v["venue"], "days": v["days"]} for k, v in SITES.items()},
        "openingSites": {k: v["venue"] for k, v in OPENING_SITES.items()},
    }
