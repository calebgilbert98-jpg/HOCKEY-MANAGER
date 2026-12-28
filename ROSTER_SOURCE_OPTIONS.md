# Roster source options — decision doc for Caleb (beta10 lane D)

Question: Puck Dynasty ships fictional players on real club names.
How do we get "real-feeling" rosters without copying licensed data?
Nothing here was scraped or copied; this is options + caveats only.
**This is not legal advice** — bundling real rosters publicly needs
a proper license/permission check before release.

## What exists today (pipeline, beta10)

Game > Player Editor & CSV Import, backed by headless
`csv_roster_importer.py`:

1. **Write starter templates** — format example (fictional rows).
2. **Write playable fictional league** — full invented 32-club
   league, 23-man roster + 12 AHL + 5 prospects per club and a
   64-man free-agent pool, tiered ratings/salaries, NHL-shaped
   ages/handedness/contract years. Validate →
   Import → start career as-is, or edit first.
3. **Export current league to CSV** — roster/AHL/prospects buckets
   + free agents, attributes halved to the CSV ~50 scale.
4. **Validate** — plain-language errors (block import) and warnings
   (thin rosters, payroll over $104M cap / under $78M floor, unknown
   team → free agent, duplicate jerseys, off-scale attributes…),
   every message with file + row number.
5. **Import league** — preview counts by bucket; running career
   untouched. Files with validation errors are refused headless too.
6. **Start career with imported league** — new-game setup on the
   import; if setup fails, the previous career is restored whole
   (full state snapshot, not just league/team pointers).

CSV format: `teams.csv` (team_name, city, division, conference,
league) + `players.csv` (first/last name required; team, position
C/LW/RW/LD/RD/D/G + aliases, age, nationality, height, weight,
handedness, jersey_number, salary, contract_years, potential 1–20,
roster_bucket roster/ahl/prospects/free_agent, then ~44 attributes
on the ~50 scale, doubled on import). Full spec in the
`csv_roster_importer.py` docstring.

Known pipeline limits: imported leagues carry no draft pool or AHL
shell clubs beyond the file (setup builds staff/schedule/FA systems
around it; AHL bucket players ride their NHL club). No logos,
photos, or staff in CSV. EHM `database.db` import exists headless
(`ehm_roster_importer.py`, legacy wizard) but is **not wired into
the native UI** — CSV is the native path.

## Options

### A. Ship fictional (current default) — recommended baseline
Procedural players, real club names/divisions, cap-shaped payrolls.
- ✅ Zero licensing exposure on players; every career differs;
  ratings tuned to the sim's own scale (see census in
  `qa_beta10_laneD/REPORT.md`).
- ⚠️ No real stars to recognize. Age/contract/handedness texture
  was tuned to NHL-shaped bands in beta11 lane C (option E, done:
  35+ veterans, ~26% expiring contracts, ~60% left-shot skaters,
  varied roster shapes — see `qa_beta11_laneC/REPORT.md`).
- ⚠️ Club names are still NHL trademarks — same exposure every
  unlicensed hockey sim carries; fictional club names are one
  template away if that ever matters (playable template already
  uses invented clubs).

### B. Manual CSV (you or a tester hand-builds it)
Playable template → spreadsheet → rename/re-rate → import.
- ✅ Full control, works today, shareable as a file between testers
  if the author is fine with it.
- ⚠️ Hand-rating 736 players is hours of work; quality varies.
- ⚠️ If you type real names/salaries from memory or a stats site,
  you have created the licensing question in C/D yourself —
  fine for a private career, not automatically fine to bundle.

### C. Community roster file you supply (CSV or EHM database)
e.g. an EHM workshop roster converted to our CSV columns, or a
community spreadsheet someone maintains.
- ✅ Best realism-per-effort; ratings already hockey-shaped
  (convert scales: EHM 1–20 attributes ≈ ×2.5 to our ~50 scale,
  potential is already 1–20; then Validate and eyeball payrolls).
- ⚠️ **Personal use vs redistribution are different things.**
  Workshop/community files are their creators' work, usually shared
  for use in that game. Bundling one in Puck Dynasty, or posting
  it as a Puck Dynasty download, needs the creator's explicit
  permission — "free on the workshop" is not a license to re-ship.
- ⚠️ Ratings/salaries in those files may themselves derive from
  licensed sources; permission from the file author may not cover
  everything in it.
- Practical route: you supply the file, we convert/import it for
  your career, we do not ship it. If a creator later agrees in
  writing, it can become an optional community download with credit.

### D. Public data / APIs (NHL stats API, salary sites, etc.)
- ⚠️ The NHL's stats API is unofficial/undocumented for third-party
  products; its terms don't grant a roster-data license. Salary
  sites (CapFriendly successors etc.) prohibit scraping/reuse in
  their terms. We did not scrape anything and shouldn't build the
  pipeline on it.
- Facts (a player's name, age, team) are generally not copyrightable
  by themselves, but a compiled database, ratings, photos, logos,
  and player likeness/marketing use are separate rights, and
  database rights/terms-of-service still bite in some jurisdictions.
- ✅ Legit version exists: licensed data feeds (Sportradar, Stats
  Perform, etc.) — real money, real contracts, overkill for beta.
- Verdict: not a beta path. Revisit only with a license or counsel.

### E. Tune fictional generation to NHL-shaped bands
Fix the census gaps (age tail, expiring contracts, left-shot share,
bottom-of-roster OVR floor, position variance) so fictional
rosters *feel* real without any real data.
- ✅ Safest realism win; compounds with A/B/C.
- ⚠️ Generation changes invalidate soak comparability — schedule
  it as its own lane with fresh soaks, not a drive-by.

## Recommendation

1. **Ship A + B** (done: fictional default + full CSV pipeline).
2. **You supply a file under C** if you want real names in your own
   career — conversion checklist below; we import, never bundle.
3. **E done** (beta11 lane C) — fictional generation now ships
   NHL-shaped texture; fresh soaks should confirm sim knock-ons.
4. **Skip D** unless Puck Dynasty goes commercial/licensed.

## Conversion checklist (community file → our CSV)

- Map columns to the spec above; unknown columns are warned+ignored,
  so a first Validate pass tells you what didn't map.
- Convert attribute scale to ~50 (EHM 1–20 → ×2.5; 0–100 → ÷2).
  Goalies: fill goaltending/reflexes/positioning/rebound/glove/
  stick/breakaway or they default generic.
- Potential stays 1–20 (17+ A, 14+ B, 11+ C, 8+ D).
- Salaries in dollars/yr (cap $104M, floor $78M — validator flags
  payrolls outside); contract_years = years remaining incl. current.
- roster_bucket: NHL roster / ahl / prospects / free_agent.
- Validate → fix errors by row → check warnings (thin clubs,
  payroll, unknown team names must match teams.csv exactly).
- Import → start career; your old career restores itself if setup
  fails. Save the new career under a new name.
