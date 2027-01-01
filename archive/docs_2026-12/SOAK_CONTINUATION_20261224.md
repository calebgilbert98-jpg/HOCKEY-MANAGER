# Soak continuation — 5×10y native (interim, running)

Checkpoints `qa_output/soak_native_seed{101,202,303,404,505}c.json`
(+ `.save.hm`), harness `qa_soak_native_longrun.py`, no GitHub.
All five resumed in parallel 2026-12-25 ~00:33 UTC after S1 fix;
monthly checkpoint flush. Engine: detail=quick = lightweight sim,
NOT GameSim event engine (ledger claim corrected — soak GPG/SV is
lightweight long-run evidence; event anchor needs qa_event_season).

## Actual seasons at resume (not 9/50)

15/50 champion seasons: 101:4 (stuck 2030-07-01), 202:3 (stuck
2029-07-01), 303:2 (2028-08-01, killed), 404:5 (stuck
2031-07-01), 505:1 (2028-04-01, killed). Champions all distinct
per seed so far (15 distinct winners, no repeats/back-to-back).

## S1 fixed: July-1 salary-floor softlock after load

`GameManager.free_agents` property returned
`database_manager.get_free_agents()` whenever the attribute existed;
`database_manager` is None after `load_game` (only new-game setup
sets it), so every loaded career crashed there. The floor blocker's
headless auto-action swallowed it into a news line
("Auto floor-compliance failed: 'NoneType' object has no attribute
'get_free_agents'") and the calendar parked forever — exactly the
101/202/404 stuck state (user club $13–25M under a floor that had
inflated to $95.1M at cap $126.8M by 2031; active roster 6 after
contract expiry, dress cascade signs 14 cheap FAs, still short).
Fix in `game_manager.py`: property returns canonical
`league.free_agents` list (same object; old derived copy also made
appends vanish), setter routes save/load assignment to canonical
holders (was silently failing), `get_all_players` None-guarded,
4 `self.free_agents()` call sites (buyout/release/MP find/MP
signing — all silently no-ops) fixed to property access.
Verified on seed404 save: auto-sign 1 FA, $81.72M→$97.10M vs
$95.10M floor, captains auto-picked, day advances 07-01→07-02.
Note: original stuck processes also ran pre-sprint-2 floor code;
current `_enforce_salary_floor` closes the gap in one signing.

## Harness additions

Per-season `season_leaders` (history GPG/SV/Art Ross/Rocket/pts
spread), incremental `season_agg` from game_results team_stats
(true GPG/SV/PP/OT/shots, reg/playoff split, watermark-preserved
on resume; pre-resume seasons partial where results were pruned —
games<1344 flags it), April Art Ross snapshot, census cap/floor/
SPC/prospects_med. September load-check dropped (rollover load
check remains). Save size after resume reload halved
(19.7MB→9.2MB, perf lane), growing ~0.5MB/season thereafter.

## Anchor evidence (lightweight, regular season, agg)

True GPG/tm is far below history-leaders GPG and falling:
2026: 2.02–2.29 (agg) vs 2.39–2.64 (leaders). By seed-year:
101: 2.42 (2027) → 2.28 → 2.10 (2029); 404: 2.12 (2028) →
1.93 → 1.85 (2030); 202 flat ~2.28–2.33 (2026–28); 303 low
2.02–2.06. SV% rising .922→.939 (404 2030), PP 18.3–20.9%,
OT 20.6–29.7% (rising with scoring collapse). Band GPG
2.35–2.85 / SV .885–.920: lightweight long-run FAILS low by
year 3–5 in 101/404, borderline-low in 202/303 from year 1.
Leaders Art Ross is playoff-inclusive (GP 74–106 in an 84-game
season, PTS 85–150) and avg_sv is an unweighted ≥10GP goalie
mean — do not use either as anchor; use season_agg + April
snapshot. Scoring collapse mechanism (goalie inflation vs
skater dilution as prospects/FA pool churn) not yet isolated.

## Census distributions (all seeds, by season)

AHL median stable 19–21/team, tails bad: min 4–7, max 36→58
(hard cap 34; ahl_over_hard 167 new invariant errors).
Prospects balloon: total median 159 (2026) → 369 → 571 → 718
→ 887 → 1014 (2031); max/team 5→60 (cap 40). FA pool median
1190→1548→~1000→885. Draft pool stable 336 after year 1
(450 initial), undrafted max 90. Total players ~3177→3723.
Duplicate ids max 2 at census (40 duplicate_player new errors).
Invariant new-error codes: dress_short_uncoverable 226,
ahl_over_hard 167, duplicate_player 40, cap_over 8,
under_floor 7. Census warnings dominated by
filler_off_nhl_roster, lineup_not_on_roster/unavailable.
RSS peak 0.97GB (2026) → 2.22GB (2031) per process; vmrss at
resume ~0.52–0.85GB. Save 4.9MB→22MB pre-perf-lane, ~9–12MB now.

## S2 open (not fixed this pass)

Prospects/AHL bloat (no expiry/trim enforcement), dress-short
user club recurrence, duplicate_player inflow, leaders
playoff-inclusive Art Ross + biased avg_sv, standings history
includes 62 teams (AHL pts 0 rows), cap/floor inflation
($126.8M cap / $95.1M floor by 2031) outpacing user-club
payroll retention.

## Status

Five processes running parallel (nohup, logs
`qa_output/logs/soak_{seed}c_resume.log`), monthly checkpoints,
no new stuck after resume. At last check (~35min post-resume):
16/50 champion seasons (505 completed 2027), positions
101:2030-12-01, 202:2029-12-01, 303:2029-02-01,
404:2031-12-01, 505:2028-11-01. In-season pace ~30
sim-days/430s wall at 5-parallel (~85min/season/seed);
remaining ~34 seasons, critical path seed505 ~8 seasons.
ETA hours. Resume any seed with:
`python3 qa_soak_native_longrun.py --seed N --years 10 --out
qa_output/soak_native_seedNc.json --resume`

## S2 fixed in tree (applies on next resume; running seeds unaffected)
Prospects cap40+expiry/age/signed-expired release in prune_long_run
(steady-state ~28/team=896 total is structural fill, cap bounds it);
global cross-pool dedupe in prune + dirty-scan trigger in
enforce_long_run_bounds (roster>AHL>draft>FA>undrafted>prospects);
cap_over added to end-of-day fixable compliance pass; history
leaders/awards reg-only (stats minus playoff_stats), weighted avg_sv,
standings NHL-only; salary asks now scale with cap (callers divided
by live cap then demand_for multiplied by live cap = frozen 2026
dollars vs cap +22% by 2031; base_ask_cap_pct divides by $104M band
cap, ELC exempt). Post-resume census already: ahl/dress/under_floor
new errors 0, duplicate 2 (Brock Lewis cross-pool), cap_over small
recurring. QA: qa_s2_longrun.py all pass; qa_sprint2_longrun 76/76,
qa_invariant_cleanup ALL PASS, qa_invariant_checker 27/27.
