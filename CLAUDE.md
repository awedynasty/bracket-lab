# Notes for Claude

The site is called **Nasta's Bracket Lab** (repo: awedynasty/bracket-lab, site: https://awedynasty.github.io/bracket-lab/). Palette "Hardwood Analytics":
midnight navy, slate, hardwood amber (bubble/highlights), warm white, green (wins/locks).

The owner isn't a programmer and asks for changes in plain English. Keep the
project simple: no build step, no frameworks, no npm dependencies, and only the
Python standard library.

- `scripts/update_data.py` writes `docs/data/teams.json` (all teams + meta) and
  `docs/data/team/<espnId>.json` (one team's games). ESPN team ids are the primary key.
- Sources: SportsDataIO `LeagueHierarchy`, `Stadiums` and `PlayersByActive` (team info,
  arenas, rosters; the key does not cover games or stats), ESPN team schedules and BPI powerindex, and the NCAA.com NET HTML table.
  Torvik T-Rank/WAB come from the published `barttorvik.com/<year>_team_results.csv`; its
  HTML pages sit behind a browser check, so don't scrape or work around those.
  Torvik's host (CloudFront) blocks GitHub Actions servers (403). Bart Torvik OK'd a nightly
  download, so a Claude scheduled task ("Bracket Lab: nightly Torvik pull + refresh", fires into the
  owner's main Claude session, which has push access) runs the full `update_data.py` at 3:31 AM ET
  and pushes; the 4:17 AM GitHub job then reuses that day's `docs/data/torvik_cache.json`.
  (The older fresh-session task couldn't push and is paused.) If the copy is
  older than today, the site shows a "Torvik data from <date>" notice. Never disguise requests. The cbbdata
  API (successor to toRvik) has no data after June 2025, so it isn't used.
- Name matching across sources: `norm()` + `TeamMatcher`, with overrides in
  `scripts/team_aliases.json`. Watch the updater's log for "unmatched".
- NET sources: NCAA.com's NET page, or `scripts/net_manual.tsv` (official nitty gritty the owner
  pasted from stats.ncaa.org, which blocks automated tools; header line has `date:`). Whichever is
  newer wins, so NCAA.com takes over once it updates. Warren Nolan's 2027 NET page showed last
  season's Selection Sunday NET with current records: don't use it.
- Quads use NET once the current season's NET is published; until then BPI rank.
  Cutoffs are in `QUAD_CUTOFFS`. `quad: 0` means a non-D1 opponent.
- Bracketology: `scripts/bracket_model.py` (stdlib logistic + linear regression on log ranks)
  trains nightly on `scripts/history/selection_sunday.csv` and writes `docs/data/bracket.json`.
  Selection uses WAB + Torvik; seeding uses WAB + Torvik + NET + SOR (NET drops out until
  it's released each December). Backtests showed BPI/KenPom/KPI don't help picks; KenPom/KPI
  help seeding slightly but have no free daily feed, so they're only in the guide table.
- Format: from 2027 the field is 76 (32 AQ + 44 at-large) with a 12-game Opening Round
  (12 lowest AQs -> 16 line + half the 15 line; 12 lowest at-large). `bracket_model.FORMAT_76`
  is CURRENT_FORMAT; backtests use FORMAT_68 since past seasons were 68. Selection odds are
  recalibrated so expected at-large bids = available slots.
- Full bracket: `scripts/bracketing.py` turns each seed list (today + projected) into four regions,
  pods/sites and Opening Round games per the NCAA's 2026-27 "Principles and Procedures" (PDF on
  ncaaorg.s3.amazonaws.com). 2027 sites/days and regionals are hard-coded at the top (update yearly).
  Uses arena lat/lon from SportsDataIO for distance and head-to-head counts from schedules.
  Not modeled: the >3-games-in-a-building rule and host restrictions. Output: `bracket.json` ->
  `bracket` and `projected.bracket`; shown via the Seed list / Bracket switch on Bracketology.
- Master Rank (owner's Power BI measure): average of BPI, NET, SOR, Torvik, WAB ranks (KenPom/KPI
  were in the original but have no daily feed); `masterAvg` / `masterRank` in teams.json.
- History file: `scripts/build_bracket_history.py --massey <MMasseyOrdinals.csv>`. Torvik
  rank/WAB from Torvik time-machine files; seeds from cbbdata (<=2025) and ESPN (2026+);
  NET/KenPom/BPI/SOR/KPI from Kaggle March Machine Learning Mania `MMasseyOrdinals.csv`
  (codes NET, POM, EBP, ESR, KPK). The owner's Kaggle token is saved as a network secret
  for www.kaggle.com: download with
  `curl -L https://www.kaggle.com/api/v1/competitions/data/download/march-machine-learning-mania-<year>/MMasseyOrdinals.csv`
  (also MTeams.csv, MTeamSpellings.csv). Rerun once a year after the tournament.
- Projection: `scripts/simulate.py` gives every remaining game a win chance from Torvik
  adjO/adjD/tempo (+3 pts home edge, margin SD 11) and plays the season out N_SIMS=5000 times,
  recomputing WAB (bubble team = Torvik #60 strength, which matches Torvik's published WAB),
  conference champions and the bracket model each run. Output: `team.proj` in teams.json
  (incl. `winsMin` + `winDist`, the share of seasons ending at each win total, for the histogram),
  `winProb` on upcoming games, and `bracket.json` -> `projected` (the "Projected Selection
  Sunday" toggle). Conference tournaments aren't simulated; auto bids = regular-season champ.
- `docs/data/history/<date>.json` is a daily snapshot (ranks, Master Rank, bid odds `inField`,
  `projSeed`). Don't delete it: it feeds trend lines (`trend` in each team file, built by
  `build_trends`), the Movers chart (`bracket.json` -> `movers`; bid odds once a week of odds
  exists, else Master Rank) and future model training.
- Charts: `docs/charts.js` draws hand-made SVG charts (résumé dots, ranking trends, Torvik-vs-WAB
  scatter, movers bars) with a shared tooltip; colors are `--s1..--s6` in style.css (reference
  dataviz palette, validated light + dark). Route `#/charts`; résumé + trends also on team pages.
- Daily Recap / YouTube Short: `scripts/recap.py` (called at the end of update_data) writes
  `docs/data/recap.json`: last night's results, one-day bid-odds movers, 1 seeds today and projected,
  bubble, a ~30 s script and a YouTube title. `docs/recap.js` draws a 1080x1920 animated stage
  (route `#/recap`; `#/recap/render` is the bare paused stage). `node scripts/render_short.js out.mp4`
  (Playwright + ffmpeg, only on the Claude machine) steps `window.recapSeek` frame by frame at 30 fps.
  MP4s are NOT committed (repo bloat); the nightly Claude job sends the file to the owner instead.
- Front end: `docs/index.html`, `docs/app.js` (hash routes `#/`, `#/team/<id>`, `#/margin`, `#/compare/<id>/<id>`, `#/bracket`, `#/charts`, `#/recap`),
  `docs/style.css` (colors are CSS variables at the top, with dark mode).
- After changing `docs/app.js`, `docs/charts.js`, `docs/recap.js` or `docs/style.css`, bump the `?v=` version on all in
  `docs/index.html` so phones don't keep serving the old cached files.
- Test: run the updater with `SPORTSDATA_KEY` set, serve `docs/` with
  `python3 -m http.server`, and check a team page at desktop and phone widths.
- Don't commit API keys. The key lives in the `SPORTSDATA_KEY` GitHub Actions secret.
