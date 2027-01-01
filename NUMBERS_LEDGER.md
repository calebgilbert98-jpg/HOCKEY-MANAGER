# NUMBERS LEDGER — native beta closure (2026-12-24)

Rule (Chris audit): no lane "PASS" is proof. Every number below
states metric / path / tree / n / distribution / date, and whether it
was measured in THIS native tree or carried from another tree.
Carried numbers are labelled CARRIED and are not closure evidence.

Tree: `~/workspace/HOCKEY-MANAGER-native-ui` (PySide6, VERSION
0.26.43), Python 3.12.3, PySide6 6.12.1, offscreen Qt, VM headless.
Caleb-PC numbers: none — owed, named in BETA_CHECKLIST.md.

## Measured in native, 2026-12-24

| Metric | Path | n | Distribution / result |
|---|---|---|---|
| Integration smoke (new/advance/save/load/all screens/slider/shop/presser/xG/staff/physics/labels/banner/menus) | `qa_beta_closure/qa_beta_closure.py` | 22 checks, 69 screens | 22/22 PASS, 24.0 s wall |
| Screen refresh failures | `qa_beta_closure/qa_error_hunt.py` | 69 screens | 0 after fixes (was: standings UnboundLocalError) |
| Route targets unregistered | error hunt, literal `show_screen/navigate_to` grep | 69 targets | 0 missing, 0 registered-untargeted |
| Dead buttons (no clicked/toggled receiver) | error hunt | all screens | 7 labels, all morale pills — FALSE POSITIVE: wired via QButtonGroup.buttonClicked, verified in code |
| Menu actions | error hunt | 68 actions | 0 disabled with career; pre-career grayed with status-tip reason (closure QA) |
| safe_call failure contexts | error hunt log | 69 screens | 0 after fixes (was manager/_board_data ×6, history/champions_list ×3, lines _auto_btn/_clear_btn) |
| Shop offers, best player on user club | closure QA, `trade_engine.shop_player` | 1 player, 31 clubs | 30 offers both runs; best 2,709 pts / $5.65M cap in (run 1), 3,810 pts / $7.80M (run 2) — generated-DB variance, not a calibration claim |
| Physics visualizer, real GameSim stream | closure QA | 2 games | 6,452 events / 3 goals (2–0… recorded 0–3 away-home) and 6,053 events / 2 goals; snapshot ≥10 on-ice, all positions inside 200×85 boards; frame_at(600) deterministic (identical to_dict) |
| Presser Auto | closure QA, synthetic bundle | 2 pre + 1 post questions | Auto answers all, picks measured answer, postmatch sets action_done; skip marks skipped |
| xG box score | closure QA, `_xg/_xg_share` | synthetic 3.25 vs 1.75 | "3.25", share "65%", absent data "—" (never fabricated) |
| Settings scoring_rate persistence | closure QA | 1 write/read | 1.30 round-trips (was: loader dropped key, read back 1.0) |
| Save/load roundtrip | closure QA | 1 save | teams + scoring_rate preserved; save self-repair applied 63 repairs (logged, not silent); career-data save warning: SimpleNamespace.to_dict missing — OPEN, see below |
| Tree size | `du` | — | 61 MB excl. archive/__pycache__/.git; archive 7.2 MB (exclude from package); 472 .py excl. archive |
| Lane C sim-wiring regression (pipeline tick proof, salary property, +/-/PIM, waiver/email, history, schedule-cache JSON + planted-pickle rejection, PP aggregate) | `qa_lane_c_sim_wiring.py` | 34 checks | 34/34 PASS, native, 2026-12-24 |
| Hunter sim (standings PP/PK/GAA/SV derived, email loud, pipeline/rev/history/invariant) | `qa_beta_closure/qa_hunter_sim.py` (PYTHONPATH=qtstub) | 7 checks | 7/7 PASS re-run Lane C |
| Visualizer engine QA | `qa_visualizer_engine.py` | 51 checks | 51/51 PASS in native (was deferred) |
| Visualizer net barrier | `qa_visualizer_net_barrier.py` | 600 shots, 32 checks | 0 violations, PASS in native |
| Visualizer physics formations | `qa_visualizer_physics_formations.py` | 176 checks | 165 pass / 11 fail -- ALL 11 are screenshot checks failing on missing `rink_renderer` module (not ported; Qt adapter supersedes it); physics/formation checks pass |
| Rink geometry QA | `qa_rink_geometry.py` | — | DOES NOT RUN in native: imports missing `rink_renderer` at top (visual lane: port renderer or drop renderer checks from QA) |
| Lightweight (bulk) distribution, BEFORE Lane C re-anchor | `_simulate_game_lightweight(preseason=True)`, real generated rosters, seed 20261224 | 240 games / 480 team-games | GPG/tm 1.346 sd 1.077, dist 0/1/2/3/4/5+ = 121/155/138/51/14/1, PP% 13.9 (212/1520), PPO/tm 3.17, SV% .9553, OT 39.6% -- native overall scale (top-15 avg 70.3) vs calibration anchors (82.6) broke bulk scoring |
| Lightweight distribution, AFTER re-anchor (BASE 1.63->2.78, TALENT_CENTER 82.6->70.3, slopes unchanged) | same harness/seed | 240 games / 480 team-games | GPG/tm 2.650 sd 1.627, dist 33/93/115/105/74/60, PP% 19.0 (291/1532), PPO/tm 3.19, SV% .9121 (13191/14463), shots/tm 30.1 sd 3.2, OT 20.0% (48/240) |
| GameSim distribution (small-n smoke, NOT a calibration gate) | `simulation.GameSim`, real rosters | 8 games / 16 team-games | GPG/tm 2.750 sd 1.521, PP% 18.2 (8/44), SV% .8240 (398/483, small-n/shots sd 10.2 -- do not quote as SV% level), OT/SO 25% (2/8) |
| Trade shop/salary | `qa_trade_shop_salary.py` | 13 checks | 13/13 after shop dress-minimum preflight (top offer was unexecutable: buyer would dress 17 skaters) |

## Human task battery (clicks by construction, not timed on PC)

| Task | Clicks | Path |
|---|---|---|
| Shop player → accepted trade | 2 (Shop to All Clubs → Accept Best) | trade_block dialog |
| Presser (pre or post) | 1 (Auto-answer all) or per-question | inbox |
| Advance day | 1 (+ blocker card if any; dress_minimum routes to recall picker) | hub/main_window |
| Watch next game | 2 (Watch screen → Watch Next Game) | watch |
| Change scoring environment, new career | slider drag / 1 preset click | setup |
| Edit staff attributes | 3 (Edit → spin → Save) | staff_detail |

Timed human battery on Caleb PC: DEFERRED (headless clicks ≠ human
friction; Dec-24 playtest friction numbers are CARRIED, Tk tree).

## Carried numbers (NOT native proof — SUPERSEDED by Lane 3/P0/sprint-2 below; gates in this table are historical)

| Metric | Source tree | n | Value | Gate |
|---|---|---|---|---|
| OT parity gap | fix | AdvGS 900 / GameSim 600 | 2.3 pp | paired native rerun DEFERRED (fast sample not yet run in native) |
| Factor parity | fix | n=384 | 10/14 green | n=384 native rerun DEFERRED; n=64 native (Lane B) 8/14, noisy |
| Scoring slider calibration | fix | 384 g/path | 70%→2.188 … 140%→3.367 GPG/tm | native sweep DEFERRED |
| GPG / SV% / hits full soak | fix | seed-707 season | 2.715 / .9134 / 23.25; spread 140/38, Art Ross 108 FAIL | 5×10y DEFERRED |
| Visualizer physics QA | fix | geometry 273, engine 51, formations 176, net-barrier 600 shots/0 violations | NOW RUN in native (Lane C, see measured table): engine 51/51, net-barrier 0 viol, formations 165/176 (11 screenshot fails = missing rink_renderer), geometry QA blocked on same missing module |
| Scout/salary leakage | fix | — | salary residual −.015, scout r .547–.947 by JPA | native leakage sample DEFERRED |
| Dress-minimum modal | native code read | — | blocker map dress_minimum→recall_picker exists; unknown action_id renders no dead button (code) | native click repro DEFERRED (not yet executed) |
| Bloat/slope/save size+time | — | — | only tree size above | save bytes, save/load seconds, advance-day slope, RSS: DEFERRED measurement |

## Open / deferred with reason (superseded)

The deferred list originally here (5×10y/factor/OT/slider/leakage,
career-data save warning, save/MP hunter sweep not applied, package
not done) is superseded by the Lane 3 balance proof, P0 balance
fix, and sprint-2 sections below. Current remaining gates are only
those in the sprint-2 section at the end of this ledger.

## Lane 3 balance proof (2026-12-24, qa_balance_proof.py, seed 20261224)

Path for all rows: `qa_balance_proof.py <mode>` (new), raw JSON in
`qa_balance_output/{factor,ot,slider,season,season2,season3,season4,leakage}.json`,
generated "Small" league, 4 workers, native tree. Bands:
balance_validate.BANDS (s3 season GPG 2.58, band 2.35-2.85; SV
.885-.920; Art Ross 90-160/NHL 110-135; 1st 95-135; last 42-85;
cutoff 80-108; OT .12-.35/NHL .22-.26) + qa_factor_parity tols +
qa_ot_parity OT 22%+-4pp, gap <=3pp. Carried rows above for
factor/OT/slider/leakage/spread/Art Ross are SUPERSEDED by below.

### Tuning changes (clear-miss, scoring_balance.py only)
1. LIGHTWEIGHT_BASE_GOALS 2.78->1.42->1.64, TALENT_CENTER
   70.3->81.8. At 2.78/70.3 fresh GPG/tm 4.654 (n=384, sd 2.078):
   overall scale had moved (top-15 avg 81.8 sd 0.93, strength
   ~0.78, not Lane-C 70.3/0.53). 1.42: fresh 2.610, season 2.358.
   1.64: season 2.587 (below).
2. star_scoring_weight exp divisor /34->/16: Art Ross 70.9
   (63-79, zero 100-pt, 8 seasons) -> 113.8 (101-126).
No event-engine anchor change: fresh GameSim/AdvGS GPG high vs
season target, but no event-engine season proof (gap below).

### P0 finding (owning lane, not fixed here -- outside ownership)
Injury recovery never ticks in production form: day loop passes
Team objects in teams_played, game_manager._process_injury_recovery
checks `team.team_name not in teams_played`. Measured effect
(8x1312 lightweight seasons, base 1.42): object form GPG 2.047
(sd .026), SV .931, OT 26.9%, Art Ross 167 (142-241, dressed pool
collapses as injuries accumulate); name form GPG 2.358, SV .921,
OT 25.2%, Art Ross 70.9. Playtest quick SV .9383/.9435 + Art Ross
73/70 (pre-re-anchor snapshot) is consistent with this bug plus
flat star weight. Lane-C "2.650 GPG SV .9121" was fresh-roster
n=240, not a season: DENIED as season evidence.

### Factor parity n=384/cell, paired CRN (light base 1.42)
Baseline GPG/tm light 2.610 (home 2.719 sd1.656 / away 2.500
sd1.575, edge +0.219) vs AdvGS 3.455 (3.435/3.474, edge -0.039).
Deltas d_home/d_away: talent+8 light +0.826/-0.318 adv
+0.945/-0.328 PASS (tol .25); weak goalie light +1.591/-0.146 adv
+1.393/-0.052 FAIL gap_h 0.198 tol .10 (SE_gap ~0.16, not
decisive); elite goalie +0.005/-0.219 vs -0.005/-0.266 PASS;
toxic -0.133/+0.076 vs -0.201/+0.065 PASS; trap -0.404/-0.336 vs
-0.315/-0.484 PASS; rush +0.370/+0.518 vs +0.474/+0.471 PASS.
5/6 cells pass. Delta sds: light 0.71-1.41, adv 1.51-2.84
(distributions in factor.json).

### OT paired n=600/engine, same matchups
AdvGS OT 22.83% (137/600, SE 1.71pp) GPG/tm 3.390 sd2.18;
GameSim OT 21.17% (127/600, SE 1.67pp) GPG/tm 3.141 sd1.75;
gap 1.66pp PASS (<=3, both within 22+-4). Margin/total dists in
ot.json (Adv margin 0/1/2/3+ =137/134/125/204; GS 127/154/150/169).
Home reg win Adv 42.0% / GS 40.8%; shutout/tm 5.08%/4.58%.

### Scoring slider GameSim n=128/rate, paired seeds/pairs
70/85/100/115/130/140% GPG/tm 2.477/2.898/3.320/3.730/4.125/
4.344 (sd 1.55-2.00), monotonic PASS, ratio 140/70=1.754.
100% FAIL vs season band (fresh-roster level; see gap). PP%
16.5/20.5/21.5/23.4/27.9/30.9, PPO/tm ~2.96-3.11, SOG/tm
32.7-33.9 (NHL ~29-30, high), OT 21.9/25.0/24.2/21.9/15.6/20.3%.

### Season distributions, lightweight, 8 seasons x 1312 games
Final constants (base 1.64, weight /16, recovery name-form):
GPG/tm 2.587 (season means sd .043, range 2.523-2.646) PASS;
SV .9140 (range .9122-.9159) PASS; OT 23.9% (21.8-25.8) PASS;
PP 19.45% (19.0-20.2) LOW vs NHL ~21; Art Ross 113.8 sd9.8
(101-126) PASS NHL band; 100-pt players 2.5/season (2-3) low vs
NHL 5-12, band PASS; leader goals 43.1 (31-51); 50-goal 0.25;
standings 1st 110.9 (107-115) PASS, last 66.6 (60-72) PASS,
spread 44.3 (39-50), cutoff16 92.9 (91-94) PASS, pts sd 10.92.
Intermediate season runs (season.json object-form bug, season2
base1.95 bug-compensation REVERTED, season3 base1.42//34) kept
as labelled evidence, not current-tree claims.

### Scout/salary leakage, n=713 others (pool 736), seed 20261224
Real head-scout JPA mean 12.66 sd2.46 (6-18). Displayed-vs-true
r by JPA band 1-5/6-10/11-15/16-20: .635/.803/.897/.969,
MAE 7.74/5.26/3.87/2.19 -- PASS monotonic, low-JPA noisy.
AI value partial r(true|displayed): -.057/-.071/-.109/-.071
(small negative, no positive leakage) PASS-ish. Salary partial
r(true|displayed,age): .658/.558/.509/.275 -- salary is a strong
true-talent channel beyond scout display (public-info design
question, labelled FAIL if salary must not leak). Value partial
r(true|displayed,salary,age): -.310/-.354/-.413/-.293 (AI
undervalues true talent once salary controlled; carried
"salary residual -.015" NOT reproduced under this definition).

### Remaining proof gaps
- Injury-recovery object-form bug: FIXED in P0 lane below, with
  production-form season rerun (supersedes this gap).
- Event-engine (GameSim/AdvGS) full-season GPG/SV/Art Ross:
  fresh levels 3.14-3.45 suggest season ~2.9-3.2 if degradation
  matches lightweight; unproven, anchors untouched.
- Factor weak-goalie cell at final base 1.64 + larger n
  (gap 0.198 vs SE_gap 0.16 at base 1.42).
- Slider sweep is fresh-roster GameSim; season-level slider
  response unproven. PP% low (19.5 light / 21.5 GS fresh),
  SOG high, 100-pt count low: named, not tuned (no clear
  single-constant miss isolated).
- 5x10y soaks still deferred; 8 single seasons only.

## P0 balance fix lane (2026-12-24, production form)

### Injury-recovery P0 FIXED (game_manager.py, minimal diff)
Root: day loops pass Team OBJECTS in teams_played;
_process_injury_recovery/_process_suspension_service compared
team_name against the raw set -> never ticked in production.
Fix: GameManager._played_team_names() normalizes objects/names/
mixed/garbage to a name set at entry of both methods (also fixes
the IR second pass, which re-ran ai_manage_ir for played teams).
Semantics preserved: {teams}=only those tick; set()=nobody;
None=everybody (league off-day / offseason healing, day loop
passes `teams_played or None`).
Class sweep: every `team_name in/not in <set>` in game_manager/
simulation/quick_sim + draft_day_trades/game_classes/goalie_pull/
season_review/atmospheric_dashboard checked -- all other sets are
name-keyed at insertion (goalie_pulled, pp/pk_team, standings,
mp_claim_teams, attempted, under, timeouts). One more same-class
find FIXED: _simulate_playoff_day never called recovery/suspension
at all (playoff injuries froze all tournament); now ticks with the
teams that actually played (try_play_scheduled_game True), off-day
None. Bracket-control path (playoff_system direct sim) still does
not tick -- owning lane note.
Regression: tests/test_injury_recovery_teams_played.py 10/10
(object/name/mixed/empty/None/heal-at-zero, suspension same,
salary-perturbation value invariance). No pytest on box; run via
direct import.

### Production-form lightweight seasons, 8x1312 (qa_balance_proof season)
Harness now production form: {h,a} Team objects per game +
None league off-day every 82 games (~16/season); raw
qa_balance_output/season_prod.json (pre-tune) / season_prod2.json.
Pre-tune (star /16): GPG 2.613 (2.552-2.658) PASS, SV .9130 PASS,
OT 23.9% PASS, PP 19.66 LOW, Art Ross 115.1 (105-134) PASS,
100-pt 2.9 (2-4) LOW vs NHL 5-12, 1st 113.4 / last 69.4 /
cutoff16 92.1 PASS, injured/team mean ~2.17 (samples q64 games)
sane -- no dressed collapse.
Tunes (scoring_balance.py labelled, clear misses only):
star_scoring_weight /16->/14 (distribution only) +
LIGHTWEIGHT_PP_OPP_WEIGHTS (mean 3.17->2.85 opp/tm) and
LIGHTWEIGHT_PP_BASE_P 0.23->0.25 wired in
_lightweight_team_stats (PPG capped at team goals was truncating
conversion). Post-tune 8 seasons: GPG 2.623 (2.573-2.666) PASS,
SV .9130 (.9112-.9142) PASS, OT 23.5% (21.8-25.2) PASS,
PP 21.55% (20.9-22.4) PASS NHL ~21, Art Ross 129.9 (123-140)
PASS band/NHL 110-135 mean, high end; 100-pt 5.6 (3-8) PASS;
leader goals 50.1 (38-57), 50-goal 0.63/season still low;
1st 113.9 (109-122), last 70.1 (61-75), spread 43.8,
cutoff16 92.1 (91-94), pts sd 10.32 -- all PASS;
injured/team ~2.11. NOTE production NHL bulk is full-detail
GameSim by default (_league_sim_detail); lightweight = quick/AHL
+ fallback, so these are quick-mode season numbers.

### Weak-goalie factor, final base
Lightweight n=1024 paired CRN (factor_weak_light1024.json):
baseline 2.829/2.728, weak-goalie d_home +1.590 (sd1.396,
SE .044), d_away -0.187 (SE .053) -- identical to base-1.42
+1.591, so base change did not move it. Gap vs AdvGS n=384
+1.393/-0.052 = .197/.135 vs tol .10 FAIL; light side now
precise, remaining uncertainty is AdvGS SE (~.14). AdvGS is
legacy (unified GameSim replaced it in production); do not tune
quick-mode goalie sensitivity to a legacy engine. GameSim
weak-goalie cell running (n=192) -- see factor_weak_gamesim192.
AdvGS n=1024 rerun killed: CPU saturated by soak/playtest lanes.

### Event-engine season / anchors
Not duplicated here: soak lane's 5x10y production runs
(qa_soak_native_longrun) ARE the event-engine season proof and
were saturating the box (1.5 CPU shared); a parallel GameSim
season (qa_event_season.py, written, production form) was
killed at <100 games/4min wall. Fresh GameSim 3.14-3.32 vs
lightweight fresh->season degradation -0.22 suggests season
~2.9-3.1, above 2.85 band top -- anchor tune (GAMESIM_LEVEL_
ANCHOR 1.03) deliberately NOT made blind against the running
soak; decide from soak GPG/SV/Art Ross, with watched-game
(high-fidelity user games, same engine) check. AdvGS fresh
3.45 is legacy-engine level, not production.

### Salary leakage: market pricing, AI does not read it
partial r(salary,true|displayed,age) .51-.66 is contracts priced
off true overall at signing (public info, as in real NHL) --
design question, not an AI leak. Proof: trade_engine
player_trade_value is salary-free by construction (salary-
leakage separation block; perceived_salary derives from scout
belief only; exact salary survives only as cap cost --
contract_cap_cost_points banded/quantized $2M steps, cap/floor
gates in ai_consider_trade); AI value partial r(true|displayed)
already -.06..-.11 (no positive leakage). Sweep of
trade_brain/trade_market/ai_team_management/scout_perception/
analytics_scouting: salary reads are cap/budget/offer or writes,
none talent-signal. Regression test: salary $0.8M/$4M/$12M on
same player -> player_trade_value identical, cap-cost readout
moves. Cap logic untouched. FAIL only if design requires salary
itself to carry no talent information (would need contract
generation repriced off perceived overall -- design call).

### Remaining
- Event-engine season verdict from soak lane; anchor decision
  after, watched-game check included.
- GameSim weak-goalie n=192 cell (pending at write time).
- 50-goal scorers 0.63/season low; Art Ross high-end 129.9.
- Bracket-control playoff path recovery tick (playoff_system).
- Slider season-level response, SOG high: unchanged.

### Weak-goalie update (same lane, after GameSim cell)
GameSim weak-goalie n=192 paired (factor_weak_gamesim192.json):
baseline 3.240/3.042, d_home +0.807 (sd2.646, SE .191),
d_away +0.224 (SE .170). Lightweight +1.590 was ~2x production
engine -- clear miss in _calculate_star_player_effects sub-79
goalie bleed (starter 85.1 -> weak 29 ovr, reduction swing 1.61).
Tune: slope 0.029->0.017, floor -1.40->-0.85 (tiers >=79
untouched). Rerun light n=1024: baseline 2.823/2.725 unchanged,
d_home +0.986 (sd1.159, SE .036), d_away -0.138 (SE .045).
Gap vs GameSim .179 (SE_gap ~.19, PASS-ish), vs legacy AdvGS
.407 FAIL (accepted: AdvGS not production). Season GPG impact
~-0.01 (only sub-79 goalies affected).

## Sprint-2 integration battery (2026-12-24 late, re-measured)

Tree as above, VERSION 0.26.43, venv PySide6 6.12.0, offscreen Qt.
Path / result: compileall PASS; `qa_beta_closure/qa_beta_closure.py`
22/22; `qa_lane_c/qa_lane_c.py` 36/36 (70 screens);
`qa_beta_closure/shots_density/qa_density.py` 31/31;
`qa_lane4_spectator_wizard_a11y.py` 53/53 full (wizard included,
53.7 s); `qa_wiring_lane_spectator_wizard_roster.py` 12/12;
`qa_invariant_checker.py` 27/27; `qa_invariant_cleanup.py` ALL PASS
×3 (was 1 FAIL: tiny-shortfall floor trap, 77.58M vs 78M floor —
fixed, see BETA_CLOSURE sprint-2 addendum);
`qa_beta_closure/qa_lane_b_save_mp_trust.py` 45/45;
`qa_mp_snapshot_trust.py` 52/52; `qa_lane_c_sim_wiring.py` 34/34;
`tests/test_injury_recovery_teams_played.py` 10/10 (direct import,
no pytest in venv); `qa_perf_regression.py` ALL PASS;
`tests/test_r18_bundle_hygiene.py` 6/6 after adding
`multiplayer.snapshot` to the spec allowlist (drift from new lane
imports) and guarding GAME_VIEWER's module-level PIL import.

Lane-reported sprint-2 numbers (not re-measured this pass, labelled):
perf CPU/day 2.833→1.924 (−32%), save 8,020,277→5,113,362 bytes
(−36%) 60-day profile, season-2029 save −53% (PERF_LANE_20261224.md);
invariant 90-day census 0 errors; 3-year playtest complete;
5×10y soaks 9/50 seasons.

Package: `~/workspace/puck-dynasty-native-beta2-20261224.zip` —
SHA256/file count/size recorded in the delivery report and
BETA_CLOSURE sprint-2 addendum (zip cannot contain its own hash).
Excludes archive/, qa_output/ bulk, saves/, __pycache__, .git,
logs, telemetry. Legacy Tk CI deleted: build.yml, smoke.yml,
puck_dynasty.spec; build-native.yml intact (446 lines).

### Remaining gates (superseded by anchor + bracket lane below)

- 5×10y soaks 9/50 seasons; long-career health unproven.
- Event-engine season anchor: measured + tuned below (partial-season
  sample; full-season event proof still owed to soak).
- Caleb-PC install/DPI/smoothness/human battery: none measured.
- Salary-info design call (salary partial r .51–.66 as public
  talent channel; AI proven not to read it).
- Bracket-control playoff recovery tick: FIXED below.

## Event-engine anchor + bracket recovery lane (2026-12-24 late)

### Bracket-control playoff recovery FIXED
Root: Sim Round / Sim All / headless call
`PlayoffBracket.simulate_playoff_game` directly, never passing the
scheduled-day loop, so injury recovery + suspension service froze
for the whole tournament on that path. Fix: `simulate_playoff_game`
now ticks the two teams that played, once per game
(`tick_recovery_for_game`, manager resolved league._game_manager ->
app.game_manager -> app; no manager = no-op, game still sims), and
`_simulate_playoff_day` no longer ticks played teams (keeps only the
true off-day all-teams tick; entries dated today already played via
bracket controls do not re-tick). Regression
`tests/test_playoff_bracket_recovery.py` 6/6 (direct sim ticks
playing teams only, scheduled path exactly once, league-resolved
manager, no-manager safe, playoff-day no-retick, off-day ticks all);
`tests/test_injury_recovery_teams_played.py` re-run 10/10.

### GameSim season anchor: clear miss, tuned 1.03 -> 0.87 -> 0.76
Path: `qa_event_season.py` (rewritten: production form
`_simulate_game_full_batch`, generated Small league, paired
leagues/seeds across anchor values, parallel season chunks,
checkpoint JSON every 82 games; injury/suspension tick production
form as lightweight proof). CPU contention (workers ~17% of a core)
forced checkpoint stops; n/distribution stated per row, partial
season labelled -- this is a season SAMPLE, not a full-season proof.
Bands: GPG/tm 2.35-2.85, SV .885-.920, OT .12-.35, Art Ross 90-160.

| Anchor | n | GPG/tm | SV | PP% | OT | SOG/tm | Leader pts |
|---|---|---|---|---|---|---|---|
| 1.03 | 2x246g (15.4 g/tm), ckpt stop | 3.273 (3.435/3.112) FAIL | .903 | 22.1 | 18.1% | 32.9 | 32/34 |
| 0.87 | 2x246g complete | 2.964 (3.004/2.923, sd 1.56/1.74) FAIL | .915 | 20.6 | 21.3% | 33.5 | 27/31 |
| 0.76 | 2x164g (10.3 g/tm) complete | 2.708 (2.747/2.668, sd 1.67/1.74) PASS | .926 FAIL high | 17.7 low | 22.9% PASS | 33.7 | 19/20 |

Findings: (1) No event-engine season degradation by 15 g/tm
(pooled 82g 3.171 -> 246g 3.273 at 1.03; second-half GPG rose at
0.87; injured/team 1.0-1.5 vs lightweight 2.11) -- do not project
lightweight fresh->season -0.20 onto GameSim; season level approx
partial level, full-season soak still owed. (2) Anchor response
sub-proportional (1.03->0.87: anchor -15.5%, goals -9.5%,
elasticity ~0.6; tied/late push, SOG +1.8%, OT up). (3) At
GPG-correct 0.76, SV .926 exceeds band top and PP 17.7% is low:
driver is shot volume SOG/tm ~33.7 vs NHL ~29-30, not conversion;
fixing SV/PP needs the cadence/volume + PP-lift constants, not the
level anchor (named remaining, not tuned here). (4) Art Ross pace
stays high at every anchor (leader pace ~152-165 full-season equiv
at 0.76/0.87, before regression): concentration, not level.
Watched-game check (high_fidelity=True, same anchor 0.76, 2x64g):
GPG/tm 2.438 (2.547/2.328) PASS low side, SV .926, PP 16.4%,
OT 20.3%, SOG 32.0 -- watched games score ~0.27 below coarse bulk;
no separate HF anchor, gap named. Raw:
qa_balance_output/season_event_{pre_ckpt_s0,s1,post,post76,hf76}.json.

### Remaining gates (current, complete)

- 5×10y soaks 9/50 seasons; long-career health unproven.
- Event-engine FULL-season proof at anchor 0.76 (sample above is
  10-15 g/tm; degradation/Art Ross over 82 g/tm unproven) + SV/PP
  volume fix (SOG ~33.7) if SV/PP bands must pass with GPG.
- Caleb-PC install/DPI/smoothness/human battery: none measured.
- Salary-info design call (salary partial r .51–.66 as public
  talent channel; AI proven not to read it).

## Lightweight long-run decline lane (2026-12-24, native)

Root (measured from soak saves, not inferred): dressed NHL pool
dilutes ~8-9 ovr over 3-6 years while goalies are retained.
Fresh leagues (seeds 101/202/303/404, generated 2026-09-01):
top15 avail 80.36-81.00, strength .764-.785, offensive_boost
.394-.399, defensive_reduction .322-.380, starter goalie
84.0-86.1, fatigue factor 1.048-1.050, NHL skater mean
76.4-77.2; replacement pools AHL skater mean 47.4-47.8 /
FA 48.6-48.9. Soak states: seed505 2029-03 top15 74.95 /
strength .642 / off .381 / dfn .292; seed303 2029-07 72.86 /
.592 / .345 / .258; seed202 2030-04 72.30 / .587 / .363 / .214;
seed101 2031-04 72.00 / .576 / .339 / .203; seed404 2032-04
71.94 / .586 / .324 / .206 (2031-12 detail: dressed18 70.1,
roster skater mean 69.7, starter 81.8, AHL skater mean 65.5
p90 82 -- talent hoarded below NHL; promotion/retention failure
is the owning-lane pool bug, NOT fixed here). Absolute anchors
penalised league-wide dilution twice (strength .0625/ovr +
talent K .055/ovr) with goalie term offsetting ~1/8: soak
GPG/tm fell to 1.85-1.95 by year 3-5, SV .932-.939.

Fix (lightweight only; GameSim anchor untouched):
scoring_balance.LIGHTWEIGHT_LEAGUE_RECENTER -- expectation
recentred on current league means vs fresh references
(strength .776, top15 80.75, off .396, dfn .339), fatigue
league-mean restored to 1.049; team-vs-league spreads and
factor cells preserved (one club moves mean 1/32); correction
clamped [-0.35, +1.10], ~0 fresh, +0.64..+1.01 in year 3-6
states above. Context cached per sim day
(GameManager._lightweight_league_context); no league -> legacy.
Regression: tests/test_lightweight_league_recenter.py 5/5.

Proof (qa_lightweight_recenter.py, paired seeds, 384 games/state,
recenter off vs on, same rosters; injuries accumulate in-sample
with no recovery ticks, so level is not a season estimate):
fresh505 GPG/tm 2.453 -> 2.444, SV .9183 -> .9187, PP 20.4 ->
20.8, OT 24.7 -> 27.1 (correction -0.045, fresh unchanged);
seed505-2029 1.914 -> 2.471, SV .9358 -> .9175, PP 18.6 -> 21.1;
seed303-2029 1.668 -> 2.457, .9437 -> .9183, PP 17.5 -> 20.9;
seed202-2030 1.612 -> 2.358, .9462 -> .9208, PP 16.4 -> 20.6;
seed101-2031 1.624 -> 2.357, .9460 -> .9208, PP 17.5 -> 21.3;
seed404-2032 1.596 -> 2.350, .9462 -> .9212, PP 16.6 -> 19.9.
Pooled year 3-6 on: GPG/tm 2.399 (range 2.350-2.471, band
2.35-2.85 PASS), SV .9197 (band .885-.920 PASS pooled; two
states .9208/.9212 marginal), PP 20.8, OT 25.0, shots/tm ~29.8.
Stability vs fresh same-form 2.444: residual -0.045 over 3-6
years (was -0.53..-0.86 off). BASE_GOALS unchanged (fresh
season 2.623 PASS calibration preserved). Remaining: pool
promotion/retention bug above; full-season lightweight soak
with recentering still owed (running soaks predate the fix --
loaded code, unaffected); Art Ross under recentering unmeasured.

## Pool promotion/retention lane (2026-12-24 late)

Root (measured seed404 2032-04-01 snapshot: dressed18 70.04, AHL mean
66.6 p90 83, avail swap pairs >2 = 89; seed101 2031-07-01 dressed
69.6, AHL 65.5 p90 79): (1) No daily merit promotion -- recalls only
on dress shortfall; weekly pipeline swap gated readiness>=65 (~81
ovr), candidates[0] only, weakest waiver-exempt age<=26, +4, 1/wk;
callup merit bar ~78. (2) Stranded injuries: NHL countdown ticks
team.roster only, pipeline heal required injury_days>0, so NHL-hurt
demotees never healed -- AHL injured 320/597 (312 injury_days=0),
58/90 AHL 80+ ovr injured, FA injured 197/833 with no heal path;
ai_manage_ir roster-only parked healed farm IR/LTIR. (3) Anti-merit
demotion: compliance paper-down two-way/cheapest first; cap demote
two-way then max salary-excess (exiled buried stars, relief only
burial exemption); buried buyout max-excess. (4) SPC=50 hard-blocked
BPA/depth FA signings; depth signed FAs before own farm; emergency
FA cheapest-first. (5) Waiver claims required roster<23 + random.

Fix: roster_limits.promote_best_available (daily in
ai_team_management.daily_compliance; best avail AHL vs worst active
NHL by group, margin 3, worst-first demote, waiver-eligible worst
to wire, cap delta = salary-buried charge both ways, SPC-neutral)
+ perceived_overall (own exact, external scout-belief) for FA/waiver/
emergency sorts + make_spc_room (release worst farm contract for a
clear upgrade). Compliance demote worst-first; cap demote
worst-first relief-aware; buried buyout worst-first. Depth recalls
farm best before FA signing when he beats FA best perceived; BPA/
depth/emergency-FA make SPC room instead of bailing. Pipeline:
stranded-injury seeding (injury_days=games_remaining*3), healed
farm IR/LTIR cleared, FA injury tick, merit callup bar 68, weekly
swap relative +3 up to 3. Waiver AI merit claim (perceived >= worst
group +3, cap with demotion relief, full roster OK, worst demoted/
waived post-claim).

Proof (short sim from soak saves, simulate_day, invariants 0):
seed101 2031-07-01 14d: dressed18 69.60->72.91, AHL mean
65.54->63.24, AHL p90 79->77 (avail p90 72->67), gap
dressed-AHLp90 -9.40->-4.09, swap pairs 32->9, AHL injured
285->143, FA injured 114->62, over-cap teams 1 (July).
seed404 2032-09-01 14d: dressed 76.68->78.10, AHL p90 76->75
(avail 70->67), gap +0.68->+3.10, pairs 40->14, AHL injured
205->94, FA injured 164->74, over-cap 0. Healing tail continues
past 14d (long injuries seeded at games*3 days). Regression
tests/test_pool_promotion.py 10/10; qa_pipeline_live 60/61 (1
pre-existing main.py hook string check); injury-recovery tests
10/10. Running soaks predate fix (loaded code). Remaining: fresh
multi-year soak to prove dressed18 holds ~76+ and AHL p90 settles
below NHL; user-club merit stays human (daily_compliance skips
human, bulk club included).

## GameSim shot-volume/PP lane (2026-12-24 late, anchor 0.76 untouched)

Harness fix first: qa_event_season SV% aggregated only goalies
>=500 SA (2 goalies at 164g -- biased subset); now all goalies,
plus PP SOG/opp recorded and --tag checkpoints. Baseline SV .926
was real, not the subset artefact (all-goalie iter1 .923).

Constants (cadence/quality/PP, NOT level anchor): OZ shot gate
0.600->0.45, cycle follow-up 0.85->0.78, xG base 1.90->2.15
(measured clamp-absorbed, kept), new _GAMESIM_CONTEST_MULT 0.62
(distance contest overstates vs grade priors), location mix
point .17->.12 / wings .08->.07 / low-slot .16->.21 / crease
.08->.09, PP umbrella flank shape (point x0.7, circles x1.5,
low-slot x1.6), PP keep-in +0.18 cap .96, shared PP_CONTEST_MULT
0.35->0.09 / 5v3 0.25->0.08 (AdvGS applies sqrt). Diagnosis:
gate SOG elasticity only ~0.35 (follow-ups refill), pre-clamp xG
lift fully absorbed by personal grade clamp (conv flat 8.0%
iter1) -- conversion had to come via grade quality (contest/
location), which moves personal ceilings. PP volume was already
~2.0 SOG/opp (NHL ~1.8); PP conv/SOG 9.1% vs NHL ~11.7% was
the PP% driver.

Paired 2x164g per iteration (same leagues/seeds as anchor lane),
bands GPG 2.5-2.75 / SOG 29-31 / SV .900-.920 / PP 19-22 / OT pass:

| Iter | GPG/tm | SOG/tm | SV | PP% | OT | Ross |
|---|---|---|---|---|---|---|
| baseline 0.76 | 2.708 | 33.7 | .926 | 17.7 | 22.9% | 19/20 |
| 1 gate.525 xG2.15 PPcon.18 | 2.584 | 32.2 | .923 | 18.4 | 23.5% | 21/17 |
| 2 gate.47 fol.78 con.72 loc | 2.525 | 31.1 | .922 | 18.5 | 18.6% | 20/19 |
| 3 gate.45 con.62 PPshape/con.09 | 2.712 | 31.1 | .916 | 20.4 | 19.8% | 20/21 |
| 3 confirm (fresh seeds) | 2.576 | 30.2 | .919 | 20.1 | 24.7% | 20/20 |
| 4 gate.43 fol.74 (reverted) | 2.494 | 30.3 | .921 | 18.0 | 24.1% | 20/18 |

Final = iter3 constants. Pooled 4x164g (656g): GPG 2.644,
SOG 30.7, SV .917, PP 20.3, OT 22.3% -- ALL PASS. Watched
(high_fidelity, 2x64g): GPG 2.520, SOG 31.2, SV .923, PP 19.8,
OT 19.5% (baseline watched 2.438/32.0/.926/16.4/20.3) -- PP/GPG
fixed, SV marginally high, no separate HF anchor. Seed noise is
large (iter3->4 swing GPG -0.22 on a small constant step; RNG
streams diverge), hence the fresh-seed confirm before shipping.
Art Ross leader pace ~160-168 at every iteration: concentration
unchanged; shooter-choice weight is shared with AdvGS and gated
on finishing by design, so flattening deployment is not a cheap
local knob -- named remaining, not tuned. PP SOG/opp ~2.0 still
above NHL ~1.8 (PP% in band via quality, not volume).
qa_slice_c_systems: PP-knob checks PASS; 2 pre-existing failures
unrelated (AdvGS score-state string check, checkpoint pickle
format). Raw: qa_balance_output/season_event_volpp{1,2,3,4,
3_confirm,3_hf}.json.
AdvGS side-effect check (qa_advgs_parity --calibrate 128, synthetic
pop, not season-comparable): GPG 2.648 SOG 28.0 PP 17.5 OT 19.5 --
shared PP contest deepening lifts AdvGS PP toward band, no blowup.

## Beta3 integration battery (2026-12-24 late, re-measured)

Tree as above, venv PySide6 6.12.0, offscreen Qt, 5 soak
processes saturating 1.5 shared CPU during the run (wall times
inflated; closure 151.1s vs 24.0s uncontended sprint-2).
compileall PASS; closure 22/22; UI 36/36 (70 screens);
density 31/31; lane4 53/53; wiring 12/12; invariants 27/27 +
cleanup ALL PASS; save 45/45; snapshot 52/52; sim wiring
34/34; injury 10/10; playoff recovery 6/6; pool promotion
10/10 (monkeypatch-stub direct import; no pytest in venv);
recenter 5/5; s2 longrun 14/14; perf ALL PASS; r18 6/6, no
allowlist drift. No regressions, no code fixes this pass.
Since-beta2 numbers are in the sections above (anchor 0.76 +
volume/PP pooled 656g all bands PASS; recenter year3-6 PASS;
pool promotion soak-save proof; July-1/S2 in
SOAK_CONTINUATION_20261224.md) — not duplicated here.

Package: `~/workspace/puck-dynasty-native-beta3-20261224.zip`,
testzip-clean; SHA256/count/size in delivery report.
Excludes archive/, qa_output/, saves/, __pycache__, .git,
logs, telemetry, screenshot bulk.

### Remaining gates (reconciled, complete)

- 5x10y soak: 16/50 at restart-kill snapshot (resume owed
  then); resumed ~2026-12-25 02:25 UTC, 20/50 champion
  seasons at beta3 packaging (101:4, 202:4, 303:3, 404:6,
  505:3), 5 processes running. Completion + fresh-code
  multi-year soak (running seeds predate S2/pool/recenter
  fixes) still owed.
- Art Ross concentration ~160-168 pace (GameSim, all
  anchors/iterations) vs band top 160 / NHL 110-135:
  concentration, not level; design/tuning call.
- Salary-info design call (partial r .51-.66 public channel;
  AI proven not to read it).
- Caleb-PC install/DPI/smoothness/human battery: none
  measured.

## Generation-inflation audit/fix (2026-12-24, Caleb: not too many high-rated)

Path: `qa_generation_distribution.py` (new; distributions + percentiles,
goalies separate, `--check` regression gate) + `tests/test_generation_distribution.py`.
Baseline: NHL 90+ a handful, 85+ 30-60 league-wide, draft-class 80+
potential limited. Running 5x10y soaks untouched (pre-fix code in memory;
fixes apply to future generation only).

### Before (FAIL)
| Pool | n | Distribution |
|---|---|---|
| Fresh NHL rosters, Small, seeds 101/202/303 | 3x736 | 95+ 7-8, 90+ 34-41 (ALL forwards; D 0, G 0), 85+ 216-223 (F138-149/D55-66/G15-19), 80+ 330-336, median 77-78, p75 86, p90 89, max 98 |
| Soak saves day-one (seed*b, 2026-09-01) | 5x736 | 95+ 8 ea, 90+ 36-40 (F only), 85+ 206-228, median 78 |
| Soak saves yr3-6 (seed*c snapshots 2029-12..2032-12) | 5x738-752 | 95+ 7-8, 90+ 31-39 (D 90+ = 0 every save), 85+ 185-221, median 72-75, p90 88-89 -- inflation persists, draft inflow refills it |
| Draft class Normal 336, seeds 1-10 | 10 classes | true-cap 90+ mean 1.7 (0-4), cap85+ 28.9 (18-39), cap80+ 74.4 (67-89); current ovr median 44, max ~60 |
| Initial draft pool 450 / FA 1200 (fresh) | 3 seeds | pool cap85+ 37-45, cap80+ 111-136; FA 85+ 0, max 74-78 (PASS, if anything thin) |
| Euro FA batches, seeds 1-40 | 40 batches/210 pl | 85+ 1, 80+ 6, max 88 (PASS) |

### Tuning (labelled GEN-INFLATION TUNE in code)
Draft/potential tables deflated (Normal displayed cap80+ 20%->6.2%,
cap85+ 10%->1.7%; presets scaled; player_generator mirror); initial-DB
young grades cap80+ 27.5%->10%; quality dial base 56-88->50-82 (goalie
boost +9/+14, net G ~-3 vs skater ~-5); salary gates -5 (PREMIUM 85+,
SUPERSTAR 90+) so money follows talent rank; cap-slot tier caps
89/94->84/89, premium window 90-94->85-89, franchise draw 95+->90+;
salary-slot positions shuffled per team (D/G can hold star slots);
rarity normalization quotas 95+<=2, 90+<=F7/D2/G1, 85+<=F34/D16/G8
(backstop, excess compressed below threshold, salaries untouched);
A+ cap 99->90 (aligns potential_bands); band seeded at generation +
grade bump restrained to within 2 of overall (was: cap85+ dealt to
118-143 fresh NHL veterans); Euro tiers -4 (impact 80-85);
player_generator league tiers deflated. test_r3 thresholds updated to
new scale (90+ elite), labelled.

### After (PASS, same harness)
| Pool | n | Distribution |
|---|---|---|
| Fresh NHL rosters, seeds 101-505 | 5x736 | 95+ 0-1, 90+ 7-9 (F4-6/D2/G0-1), 85+ 35-40 (F17-21/D9-16/G2-8), 80+ 208-224, median 73-74, p75 80-81, p90 83-84, max 93-97; cap85+ 35-44, cap90+ 8-12; payroll $81-103M med $99M (seed101, shape kept) |
| Draft class Normal 336, seeds 1-20 | 20 classes | true-cap 90+ mean 1.0 sd0.8 (0-2), cap85+ 7.5 sd2.2 (3-12), cap80+ 25.6 sd4.4 (18-36) |
| Initial draft pool 450 / FA 1200 | 3-5 seeds | pool cap85+ 10-19, cap80+ 39-54; FA 85+ 0-1, 80+ 0-4 |
| Euro FA, seeds 1-40 | 40/210 | 85+ 0, 80+ 2, max 84 |
| Regression | --check fresh/draft/euro + 4 new tests + test_r3 6/6 (direct import, no pytest in env) | PASS; qa_potential_bands 0 FAIL before 100s timeout under soak CPU contention (partial) |

### Art Ross concentration link
Soak April leaders (n=7 snapshots): pace mean 123/82, range 99-140;
leader-5th gap mean 30.5 pace pts. Season Ross pace (incl. playoff GP,
n=21): mean 114.9, max 141. The ~160 pace is the event-engine path
(ledger above), not these quick soaks. Star generation fed it (38x 90+
forwards), but relative concentration barely moves with deflation:
star_scoring_weight exp/14 top1 share illustrative 13.5% (92-ovr top)
vs 12.0% (88-ovr top). Concentration is deployment/shooter-weight,
not generation level -- not retuned here (scoring lane; would also
invalidate running soaks' calibration).

### Knock-ons owed (not hidden)
Sim/trade/AI thresholds calibrated to the old curve (talent centre
~81.8, star tiers at 90/92 in ai_team_management/trade_engine) now sit
~5 pts high relative to generated ratings; scoring anchors and star
deployment need a re-anchor pass on fresh-code leagues before beta
numbers are quoted. Fresh-code multi-year soak still owed (above).

## Archetype differentiation gate (2026-12-24)

Audit found archetype partly cosmetic: `shoot_bias` had zero callers,
shot-location mix identical for every archetype (paired baseline:
same distribution to the count), quick-sim event mix saturated
(shot+pass > 1.0, so DEKE/PUCK_BATTLE/SCREEN unreachable), quick-sim
hits stat never incremented, goalie archetypes all neutral 1.0,
visualizer_engine had zero archetype references (role+distance slot
assignment, uniform speeds/depth), PP1 unit overall-only, lightweight
goal/assist/shot/hit/block distribution attribute-only. Already live:
shooter/hit/block choice, carry entry (GameSim only), chemistry,
matchups, finish tilt, one-timer factor.

Fix: one tendency table in player_archetypes (pass/deke/dump/cycle/
net_front/pinch/gap/breakout/forecheck + SHOT_LOCATION_TILT +
GOALIE_STYLE + style_profile) read by GameSim (OZ shoot gate + setup
touches, shot map, entry mix, cycle, breakout/clear choice, pass
receiver feed, keep-in pinch incl. real D positions, hit frequency
level-normalized, assist selection, gap/F1, authoritative style spots
in _shape_positions/_offense_tick, PP/PK unit identity), quick-sim
(event mix + non-shot renormalization preserving P(shot), archetype
ice positioning = shot map, entry-style conversion, hit recording),
lightweight (goal/shot vs assist share, hit/block roll normalized),
goalie_personality (rebound/traffic/soft/puckplay), deployment trust
term, and visualizer (register archetype/style, slot-fit assignment,
net-front/slot/half-boards/safety/pinch/gap/F1/carrier-lane/speed
offsets, goalie depth + puck-handler roam).

Paired proof (qa_archetype_differentiation.py, identical attrs =
equal overall, archetype label swapped; raw qa_output/
archetype_diff.json): decision n=4000/arch -- shooter share Sniper
.25 vs Playmaker .18; quick SHOT/PASS Sniper 52/34% vs Playmaker
35/52%, deke alive 7.6% playmaker vs 5.5% grinder; crease share PF
17.9% vs Sniper 6.2%, mean shot dist PF 22.5 vs Playmaker 27.1 ft,
xG-proxy/shot .488 vs .407; dump-in Grinder 38.2% vs Playmaker
19.7%, controlled carry PMD 28.2% vs DFD 13.1%; hit-choice share PF
.32/Enforcer .35/PhysicalD .33 vs Sniper .15/OFD .15; block share
DFD .25 vs OFD .13; point share OFD 43.9%/DFD 56.4% vs PF 6.1%;
goalie rebound shift Athletic +.132 vs Butterfly +.054, puck-handler
turnovers .029/g vs Butterfly .062/g. Visualizer snapshots: OZ mean
x PF/Grinder/Enforcer 79.3 |y| 9.8 net-front presence 1.0 vs Sniper
79.3 |y| 16.5 NF 0, Playmaker 68.1 |y| 26.9, Two-Way 61.7 safety;
PP 1-3-1 net-front slot -> PF/Grinder/Enforcer, flank -> Sniper/
Playmaker; rush gap DFD 14.7 ft vs OFD 15.5 ft; pinch depth OFD
x45.1 vs DFD 26.3; goalie depth Athletic 4.07 ft vs Butterfly 2.81.
Paired games (same team/seed, focal wing swapped): GameSim n=6/arch
attempts Sniper 6.0 vs Playmaker 4.8 vs Enforcer 3.3, pass/shot 3.08
vs 3.90, hits PF 2.0/Enforcer 2.5 vs Sniper 1.33, mean shot dist PF
10.5 vs Playmaker 20.2 ft, TOI Grinder 22.7/Two-Way 21.4 vs Sniper
19.3/Playmaker 19.1 min; quick n=12/arch shots Sniper 2.25 vs
Playmaker 1.50, hits PF 1.83/Enforcer 1.92 vs Sniper 0.83. All gate
checks PASS; qa_visualizer_engine 51/51; new
tests/test_archetype_differentiation.py 9/9 (run directly, no pytest
in env). Small-n game cells are directional only (decision/viz n is
the proof); league-level scoring re-anchor still owed on fresh-code
soak (running soak predates this and was not touched).

## Gate D ECONOMY/AI question gate (2026-12-25, qa_gate_d_economy_ai.py)

Fresh Small league seed 20261225 + soak census (5 seeds, invariant_new_errors)
+ seed202 save census 2031-10-01. Probe JSON qa_output/gate_d_economy_ai.json.
Soaks not touched (4 running predates fixes below).

- Q1 salary=talent: AI PASS (partial r(value,true|disp) -0.0005, n=713;
  salary-swap $0.8/4/12M value invariant 25/25). User-visible FAIL-by-design:
  partial r(salary,true|disp,age) .460; within 3-pt displayed bands the top
  salary quartile is +6.9..+13.0 true OVR over bottom quartile. FA ask same
  channel: partial r .461 (n=1200), priciest-30-vs-displayed true resid
  +8.04, cheapest-30 -3.38. Sorting by salary/ask beats scouts; fixing =
  reprice contracts/asks off perceived overall (design call, not done).
- Q2 AI cap 10y: FAIL/OPEN. Soak invariants: cap_over 92 (55 in-season
  Oct-Mar, mostly $50k-$1.4M over), under_floor 7, across 5 seeds ~4-7y each.
  Cap lane actively fixing (salary_cap/ai_team/game_manager edits 03:54-04:03);
  verdict owed on fresh-code soak. Seed202 2031 payroll $85.3-120.8M med 110.7.
- Q3 trade fleece: was FAIL, FIXED. 5x(69-75) for 84-91 star accepted 9/36;
  junk1/junk3/late-picks 0/36. trade_engine ai_consider_trade: diminishing
  weights (1/.70/.45/.25/.12/.06) on incoming players + 0.45 best-piece gap
  tax (out>=84, in best <=out-8, no 1st). Rerun quantity accepts 1/36
  (belief-inflated fringe perceived 84.3 -- fog, perceiver-selection OPEN).
  Shop winner's curse: 73 OVR/1024pt drew 2466pt best offer (2.4x); capped
  shop offers at 1.75x seller valuation, rerun best 1646 (1.6x).
  qa_trade_shop_salary 13/13.
- Q4 waiver/FA price: waiver was FAIL, FIXED. Non-merit claim chance was
  min(.9,true_ovr/100) with no salary gate (70 OVR bad contract ~70% claimed
  = free dump, true-rating read). Now perceived overall, (perc-62)/40 capped
  .85, salary_band tax anchor x0.15/pricey x0.45/bargain x1.25
  (game_manager process_waivers). FA ask vs value monotonic by true band
  (65-69: $3.33M/590pt; 75-79: $4.92M/1132pt) PASS-ish; ask leak see Q1.
- Q5 contract asks: age cliffs FAIL, FIXED. 75 OVR C ask $3.4M@25->$7.0M@27,
  $7.0M@32->$2.68M@34. base_ask_dollars bands now blended (youth thru 24 ->
  prime by 28; prime thru 31 -> vet by 34): 75 OVR $4.3/5.2/6.1/7.0M at
  25/26/27/28, $5.56/4.12/2.68M at 32/33/34. ELC-exit cliff 22->23 remains
  ($0.93M->$3.4M at 75 OVR, CBA-shaped). Prime level still high vs generated
  salaries (75 OVR $7.0M, 82-88 flat $9.45M C) -- cap-pressure suspect, OPEN
  design/cap-lane. Performance: contract_demand trend +-1 moves ask
  $7.55M/$7.86M/$8.18M (85 OVR) PASS.
- Q6 offer sheet/buyout/LTIR: PASS. Comp $2M=3rd, $6M=1st+3rd, $9M=1st+2nd+3rd,
  $14M=4x1st; AI matches unless AAV>1.2x market or budget-blocked, so cheap
  band-top comp needs a real overpay. Buyout NHL math (1/3 under 26, 2/3
  else, 2x term) + 1y re-sign ban wired. LTIR needs injured 10+ games,
  relief=max(0,hit-space_at_placement), activation compliance-checked;
  healthy star ineligible. Playoff-cap LTIR activation not modelled (OPEN,
  no playoff cap found in salary_cap_system).
- Q7 AI roster construction: fresh PASS (all 32: 23 roster 4C/4LW/4RW/4LD/
  4RD/3G, AHL 19, payroll $81.2-103.0M). Long-run FAIL/OPEN: seed202 2031
  roster 20-29, AHL 3-23, G counts 2x21/3x9/4x1/5x1, D 3-12, C 1-10
  (Buffalo 12D/1C, Detroit+Islanders 3D, Calgary 5G); soak dress_short 226,
  ahl_over_hard 167, duplicate_player 55. Position-depth repair owed
  (roster_limits/ai_team lanes active).
- Q8 lines/PP deployment: PASS after fix. F shares F1 .315/F4 .193, D1 .384,
  PP1 share .53 (low vs real ~.65, design). best_lines sorted tier-only:
  within-tier roster order could cut best forward; own-overall tiebreak added
  (quick_sim), best D on pair1 29->31/32, best F line1 30/32 (2 injured).
  Top-3 forwards all on PP1 only 9/32 (PP by offensive attrs, not overall).

## Lane B differentiation question gate (2026-12-24/25)

Harness `qa_differentiation_gate.py` (paired trials/distributions, one
Small league, 32 NHL teams; lightweight paired cells n=128/cell CRN,
home-edge n=1024). Baseline `qa_output/differentiation_gate_baseline.json`
(14 FAILs), final `qa_output/differentiation_gate.json` (failures: none).
Regression `tests/test_differentiation_gate.py` 7/7 + archetype gate 9/9.

Baseline FAILs were real unwired/cosmetic systems, fixed:
- Q6 legacy ES/PP/PK sliders: `resolve_team_tactics` cache key omitted
  the sliders (UI setattr, no bust) and roster identity (system fit) ->
  stale multipliers forever. Key now covers both. ES attack sweep
  0.916->1.052 live; PP slider 0.947->1.085; PK 1.098->0.958.
- Q6 PP whiteboard system never reached PP shot mix (read unwritten
  `tactic_pp`, obsolete funnel/diamond). Now reads `tactics["pp"]` with
  distinct maps: net_crash crease 6.6%, shoot_first point 56.7%,
  one_three_one circles 33.3% combined, umbrella point 27.6%.
- Q9 PP2/PK2 never dressed in GameSim (`pp_unit` never advanced; PP1
  100%) and TOI credit alternated by clock to a unit not on the ice.
  One decision now: `shift_engine.special_unit_for` (unit 1 holds its
  deployment share of each 120s cycle, fresh manpower state starts
  unit 1); dressing + TOI credit both read it. Dressing sweep PP1
  share 0.62. Quick-sim likewise dressed EV lines on the PP; now
  dresses PP/PK units (5/5 from PP units, PP1/PP1/PP2 per minor).
- Q9/Q2 PP1 deployment share was ~0.53 for every coach
  (score^exponent over unit sums). Style base + talent tilt now:
  Drill 0.75, Motivator 0.73, Tactician 0.69, Player's/Developer 0.63.
- Q7 chemistry ignored archetype label (attribute-derived get_role):
  complementary == redundant 1.046 at identical attrs. Now reads
  archetype: 1.066 vs 1.046.
- Q7 rest moved condition but condition never touched play (energy
  reset to 100 always); no travel model; lightweight rest hardcoded.
  Condition seeds starting energy downside-only (worn 55 -> 89.5,
  fresh/equilibrium unchanged), lightweight downside condition factor
  (max -3%), travel burden by arena distance x rest (BOS->LA b2b
  1.60 condition, BOS->NY 0, 3 rest days 0.16) applied in GameSim and
  lightweight postgame wear from the real schedule.
- Q3 GM personality collapsed in generated leagues: Staff.ambition was
  constant "climb" (26/32 Developer, 30/32 MODERATE). Ambition now
  rolled per staffer; archetype/trade-pref thresholds recalibrated to
  generated axis distributions. League now 6 archetypes (Patient
  Builder 13, Pragmatist 11, Developer 3, Stabilizer 3, Aggressive
  Trader 1, Win-Now 1), trade prefs 2/8/13/9 across 4 bands.

Q-by-Q (final):
- Q1 archetype PASS (spot-verify; full gate earlier): shooter share
  Sniper .251 vs Playmaker .183, PF crease 17.7% dist 22.6ft.
- Q2 coach PASS: 5 styles install 5 distinct system sets, attack mult
  0.955-1.106, pace 0.886-1.044, F1 share Drill .354 vs Player's .283;
  paired LW Motivator vs Drill home delta +0.914 goals (n=128/cell).
  Note: coach-system goal swing is large; magnitude is a design call.
- Q3 GM PASS: league spread above; paired same-team swap Win-Now vs
  Patient: boldness 1.027 vs 0.977, budget 94.4% vs 86.3%, trade pref
  AGGRESSIVE vs INACTIVE, youth pref flips; hot seat risk +0.212
  aggressor vs +0.025 builder.
- Q4 personality/morale PASS: deploy score 0.899 (morale15) -> 0.936
  (70+); contract appeal spread 0.280 across ambition/loyalty;
  wants_out fires unhappy+disloyal; paired LW happy vs toxic +0.179
  goals (n=128/cell).
- Q5 identity PASS: 26/32 distinct system sets; attack sd .035, pace
  sd .104 (0.85-1.18); persists 82 familiarity ticks + save roundtrip;
  offseason copycat drift 0 adoptions this seed (bounded <=3 by code).
- Q6 sliders PASS: sweeps above; chaos vs stranglehold pace
  1.044/0.886, home goals 1.082/0.943 (physical inverted by design:
  heavy-cycle 0.928 > rush 0.882); offense slider reshapes shot mix;
  paired LW Very Offensive vs Very Defensive total +1.031/-0.797
  (n=128/cell).
- Q7 chemistry/matchups/home/rest/travel PASS: chemistry 1.066 vs
  1.046 identical attrs; matching answers F3/D2 vs away F1; crowd
  1.031/0.979; condition rest 0/1/3 days 80.2/82.1/85.9 after 20min;
  worn start energy 89.5, deploy 0.819 vs 0.898; travel above; home
  edge +0.117 goals (n=1024, sd 2.43).
- Q8 goalie styles PASS (spot-verify): athletic rebound shift -0.138
  vs butterfly -0.216; puck-handler turnovers 0.029 vs 0.062/game.
- Q9 special teams PASS: PP1 ovr 84.4 eff 1.118 share 0.627 vs PP2
  77.6/1.063; GameSim dressing PP1 0.62; quick dresses PP units 5/5.
  Lightweight has no PP1/PP2 identity (statistical PP, system mult
  only) -- accepted fidelity gap, noted.

Calibration knock-ons owed: PP2 now dresses ~38% of PP time in GameSim
(was 0%) and PP units dress in quick-sim (was EV lines) -- PP% will
move both engines, direction down in GameSim / up in quick; re-anchor
PP% before quoting. Condition/travel effects are downside-only and
small; season condition equilibrium should be re-read in soak output.

## Lane F long-run question gate (2026-12-24/25, qa_lane_f_longrun.py)

Evidence: copied soak checkpoints seed101/202/303/404/505c (26 champion
seasons, finals 2031-01..2033-08 at copy; running soaks untouched, later
runtime restart stopped them -- resume from qa_output checkpoints) +
seed404 copied save decode + synthetic QA. Running-soak code predates
S2/perf fixes in part; slopes split pre/post resume.

Q1 memory/perf slope PASS-with-slope: pre-fix vmrss median 350MB (2026)
->1,250-1,290MB (2030/31), save 10.7->20-21MB, rss_peak 2.22GB. Post
perf-fix resume vmrss median 680-895MB, flat-to-+~60MB/yr (101:
736->746MB 2031->32; 404: 847->812MB 2032->33), save 9.2-11.8MB ->
10.7-13.1MB (~+0.6-0.9MB/yr, results cap 4.0-4.5k + news 500 bounded),
rss_peak 1.4-1.76GB incl save spike. Day wall median 3.8-6.7s, p90
16-20s under 4-5 parallel soaks + other lanes (contention, not CPU);
profiled single-process 1.92 CPU s/day (perf lane). Save-time RSS spike
+~170MB transient remains OPEN.
Q2 pool bloat OPEN (bounded in tree, unproven in fresh soak): Sept
prospects 160 (2026) ->~370->~580->~710->~880->920-1,087 (2031/32,
max 57/team pre-S2); AHL total 580-800, max/team <=33 post-resume,
min 0-13 thin farms OPEN; FA 850-1,200 after Sep-2027 spike
1,550-1,660; draft 336 stable, undrafted 87-90->0; total players
3,154->3,513-3,901. Tree bounds: prospects cap40+expiry (synthetic
10y steady 896/28 per team), AHL 28, FA 1,200, undrafted 160, dup
0-1 at census. Lane F added free-agent staff cap 1,600 in
prune_long_run (initial ~1,736, 2,125 by yr3 unbounded before).
Q3 history/records PASS after fixes: seed404 champions 7/7 match soak
json, runner-up/Presidents present; pre-fix leaders GP 92-104
(playoff-inclusive), 2032 post-S2 GP 83 reg-only. Found+fixed:
franchise record book folded playoff-inclusive .stats (season pts
164 = leader playoff total) -> reg-only; history_engine
observe_player read never-written flat fields (book zeros) -> reg
season + season_history career; season_history stints snapshot
playoff-inclusive -> reg-only; career_leaders/HOF read nonexistent
career_stats (all zero) -> career_totals(). Legacy inflated
season_history rows in existing saves not reconstructed (bounded).
Q4 expansion/relocation PASS: qa_expansion_live 83/83 (32->33->34,
two-at-once, protection, schedule 84/team integrity, queue
mid-season, relocation+division, save roundtrip 34). Was engine-only:
Tk expansion_wizard deleted, QA crashed, no native entry. Added GM
Options -> League Office (expansion/relocation dialogs); QA section 9
now checks native wiring. Cheap-body swap accounting identity fixed
in QA (23+0+10 trades-1 acquired=32).
Q5 era/rules PASS after fixes: scoring slider monotonic (ledger
GameSim 70-140% GPG 2.477->4.344). Era presets were unreachable
(apply_commissioner zero production callers) and compounded
(dead-puck 0.80 then modern stayed 0.80) -> preset is the rate,
League Office scoring-era picker (0.80/0.90/1.00/1.12/1.25). Cap era
was shadow-only (cap_ecosystem ceiling nothing read; live cap =
announced 113.5M 2027 + 2-4%/10% flat) -> SalaryCapSystem.era
flat 0% / growth 2-4% / inflation 6% (104M -> 104/111.7/123.8M by
2030 in QA), persisted, old saves default growth, announced cap
still honoured; League Office cap-era picker. Also fixed
settings_window default missing scoring_rate and wizard make_config
rejecting scoring_rate (qa_scoring_slider crashed).
Q6 save migration PASS: new saves PDSS data-only (no pickle), legacy
gzip/raw pickle restricted-unpickler only, crafted os.system pickle
rejected; schema 1->3 migrate idempotent, future schema/version
rejected, 50->100 only pre-2.0 unstamped; seed404 save version 2.0
schema 3 validate clean. Legacy Tk main.py still has unrestricted
pickle.load x2 but is excluded from native bundle + launchers run
puck_dynasty_native.py (OPEN only if main.py ships standalone).
qa_save_audit atomic-write test updated: PDSS sweep sanitizes
callables by design, atomicity now via injected encode failure
(51/51). Regression: qa_lane_f_longrun all pass, qa_expansion_live
83/83, qa_commissioner_era 96/96, qa_scoring_slider 26/26,
qa_ehm_history 88/88, qa_s2_longrun pass, qa_perf_regression pass.

## Gate lane A GENERATION/WORLD (2026-12-25, question-by-question)

Method: fresh DBs (Small, seeds 101/202/303), 40 draft classes
(seeds 1-40), development cohort (16 classes, picks sampled by
band, n=208, neutral org morale 65, real pipeline to age 39),
qa_bust_cohort n=60/cell, copies of 5 running soak saves
(yr4-7, pre-deflation/pre-fix code -- labelled soak below) +
26 soak seasons of leaders/champions. Running soaks untouched.

1. Ratings/potential inflation -- PASS (generation), FAIL was in
   development (see 3). Fresh NHL n=736x3: 90+ 6-9, 85+ 36-38,
   80+ 213-218, median 72-73, p90 84, max 93-97, cap85+ 38-41.
   Draft class true-cap 90+ mean 0.82 sd0.74 (0-2), cap85+ 7.3
   sd2.6 (1-12), cap80+ 24.8 sd5.0 (13-36). Caveat: cap75+ is
   202/336 (60%) -- mid-potential is generous; realised peaks
   (item 3) keep it from inflating the NHL stock.
2. Draft class variance year-year -- PASS with note. Binomial
   only (quality preset is a user setting, no auto weak/strong
   year roll): top-1 cap 88.8 sd1.6 (85-90), top-10 cap mean
   85.5 sd0.8, top-32 82.6 sd0.8, cap85+ range 1-12. Goalies
   exactly 25/class (hard cap, zero variance); D are ~42% of
   class. Auto year-temperament = design call, not fixed.
3. Bust/boom by pick/band -- FAIL, FIXED. Before: #1 peak 78.9
   (12% >=85), picks 2-5 75.8 (0% >=85), 6-15 70.9 (47% <70);
   A good-org peak 81.1 vs cap 87, B 74.4 vs 82. Inflow ~4/yr
   peak-80+, ~0.3/yr peak-85+ vs fresh stock 214/36 -- talent
   collapse as initial DB retired. Causes: farm pars on old
   scale (OHL 64/AHL 72 vs deflated centre) + gap-closure too
   slow. Fix: pars -5/-6 (OHL 58, AHL 67, KHL 69...), yearly
   frac .25/.18/.10/.05 -> .34/.26/.16/.08, goalie damp x0.85.
   After (same cohort): #1 82.4 (38% >=85, 75% >=80), 2-5 80.5
   (12/69%), 6-15 74.0, 16-32 73.6, 33-64 72.2, 65-128 69.3,
   129-224 67.1; bust (peak <=cap-10) 31-69% -> 6-22%; boom
   (peak >=cap+5) 0% all bands (no cap-breaking gems; late
   rounds >=75: 34/12/9% for 33-64/65-128/129-224). Bust
   cohort after: A+ good 86.3 (80% >=85) / bad 84.2 (55%),
   A good 83.8 / bad 81.4, B good 77.9 (25% >=80) / bad 75.0;
   goalie A+ good 88.4, A 85.5, B 79.6 (57% >=80). Expected
   inflow now ~3.5/yr peak-85+, ~13/yr peak-80+ (steady stock
   ~33/~130 vs fresh 36/214 -- 80+ stock drifts down, 85+
   holds). Fresh-code soak still owed to confirm.
4. Aging by position -- FAIL, FIXED. Before: peak age F26.8/
   D26.6/G27.6 but peak->35 decline only 0.5/1.0/1.4 ovr
   (decline branch: age>32, 40% x 1 attribute point). Fix:
   expected loss/yr from age 30 (32 G): 0.3/0.6/1.0/1.5 by
   age band, D x0.85, G x0.7, gauss variance. After: peak age
   F26.4/D26.1/G27.1, mean curve F 72.4@27-29 -> 68.6@35 ->
   62.8@39; D 73.5@28 -> 69.8@35; G 75.5@27 -> 73.3@35;
   peak->35 decline 4.2/4.1/2.8. D peak only ~0.3y later than
   F (real gap larger) -- OPEN minor.
5. Goalie development -- PASS after damp. First >=75 at 22.8,
   >=80 at 23.0 (n=15 cohort, selected picks); B goalie good
   peak 79.6 (57% >=80) vs B skater 77.9 (25%); A+ goalie
   near-bust-proof (92-100% >=85 even bad org, sd ~1) --
   goalie outcome variance still low vs skaters. OPEN minor.
6. FA pool drift -- OPEN (soak, old code): fresh FA n=1200
   mean 53.5, 80+ 1-4, max 81-86; soak yr4-7 FA mean
   57.6-61.6, 80+ 8-41, 85+ 0-14, top-32 mean 77.6-84.5.
   Pool strengthens (unsigned NHL-calibre accumulate) rather
   than thinning; on deflated scale expect lower absolute
   numbers. No 10y fresh-code evidence yet.
7. AHL/junior vs NHL gap -- FAIL day-one, FIXED. Fresh AHL
   was mean 45/p90 52/max 68 vs NHL 73 (callups hopeless);
   soak AHL org mean 60.8-64.0/p90 72-73 (demotions fill it).
   Fix: AHL regulars generate q~1.02, prospects q~0.81, pool
   trimmed to 19+5/club. After: AHL mean 60.0/p50 60/p90
   68-69/max 81-83, prospects mean ~50. Junior: draft pool
   current mean 43.7/max ~76, cohort 18yo mean 44.5 -> 54.7
   @20 -> 63.8 @22 (F) -- junior-to-NHL gap is a 4-5y ramp,
   no instant NHL-ready teens except rare top picks. AHL
   league-shell teams (30, mean ~47 fresh/55 soak) remain a
   duplicate low-quality pool -- OPEN.
8. Talent centre drift 10y -- OPEN. Soak (old inflated code)
   yr4-7 NHL mean 72.7-75.4, 85+ 185-204, 90+ 35-38, age
   mean 28.5-30.0: centre held high because no decline +
   inflated caps. Post-deflation fresh centre 71.8-72.9 mean,
   85+ 36-38; item-3 inflow math says 85+ holds, 80+ settles
   ~130. No fresh-code multi-year soak exists -- this is the
   owed proof, do not quote 10y stability until it runs.
9. Star concentration -- PASS fresh / OPEN soak. Fresh 85+
   per team mean 1.15, max 2 (quota-normalised, very even);
   soak 85+/team mean 5.8-6.4 max 9-10 (old code). Ross pace
   /82 over 26 soak seasons: median ~116, range 73-162,
   4 seasons >=140 (old code, playoff-inclusive GP).
10. Spread/repeat/tanking -- PASS (AI), harness caveat.
    AI-only standings (seeds 101+404, 13 seasons): first
    127, last-AI 64-67, median 98-99, sd 15.7-16.5. The
    pts_last 1-26 in soak JSON is the idle user club
    (Toronto 2-45 pts), not AI spread. Champions 26 seasons:
    17 unique, Ottawa x4 (incl. 3 straight seed101), no other
    repeat >3. Top-5-pick teams' points +1/+2/+3y: seed101
    85.6/87.9/90.4, seed404 94.3/95.9/96.6 vs median ~98 --
    high picks do not buy a dynasty; payoff confounded by
    pick trades/lottery, OPEN for a cleaner paired test.

Fixes: prospect_development pars, game_classes development
frac + goalie damp + aging decline, database_generator AHL/
prospect quality split. Regression: tests/
test_gate_lane_a_world.py 4/4 (pars, decline distribution,
elite peak, AHL viability); test_generation_distribution
4/4; qa_generation_distribution fresh --check PASS.

## Post-deflation re-anchor (2026-12-24, knock-on lane above)

Fresh-code re-measure (bands GPG 2.5-2.75 / SOG 29-31 / SV
.900-.920 / PP 19-22 / OT ~19-26). Running soaks untouched.
Probe: `qa_reanchor_probe.py` (threshold populations + ctx +
franchise tiers), factor spot `qa_reanchor_factor.py`.

### Before (old constants, deflated generation)
| Path | Sample | GPG | SOG | SV | PP | OT | Ross |
|---|---|---|---|---|---|---|---|
| Lightweight fresh101 | 384g | 2.264 | 30.0 | .924 | 19.5 | 26.3 | - |
| GameSim pooled | 328g | 2.569 | 32.6 | .925 | 16.7 | 20.1 | pace 160-224 |
| Tiers fresh 101/202/303 | 3x736 | Gen 5-7, Elite+ 15-23, VG+ 79-92, Good+ 203-234, Decent 514-523 (70%) |||||
| Franchise fresh | 3x736 | UNTOUCHABLE 0, CORE 5-7, VALUED 10-16 |||||

Lightweight ctx fresh: strength .638-.655 (ref .776), top15
75.7-76.3 (centre 81.8, ref 80.75), off .218-.252 (ref .396),
def .149-.189 (ref .339), fatigue 1.031 (ref 1.049); correction
+0.76..+0.88 already firing on a FRESH league and still short.

### Re-anchored constants (labelled RE-ANCHOR in code; rank-preserving)
- Talent tiers -4: Gen 88+ / Elite 84+ / VG 80+ / Good 76+;
  representatives 91/86/82/78/66. Fresh tier populations now
  Gen 17-23, Elite+ 81-89, VG+ 202-222, Good+ 308-313 -- old-curve
  populations (~20/~90/~258/330) restored. Mirrors/fallbacks:
  trade_engine tier_label, ai_team_management star 90->84 (x2),
  NTC/contend/extend 85->81, trade_market VG fallback 84->80,
  deployment direction proxy 80/79->76/75, avg_overall 75/80->71/76.
- Franchise: star_part centre 75->71 (per-tier points unchanged),
  gut grade 66->62, fallback 86->82. Fresh CORE 5-7 -> 23,
  VALUED -> 65 (seed101); UNTOUCHABLE still 0 fresh with no
  identity/homegrown in probe (needs future+pedigree+homegrown).
- Trade value centre 62->58 (engine+breakdown+brain; pick parity
  by rank), expected/perceived salary centre 60->56, goalie
  premium 80->77, trade_brain quality 85/80/70/72->81/76/66/68,
  star_give 88->84. Salary ASK curve deliberately NOT shifted:
  money is absolute, generation kept payroll shape (med ~$99M);
  shifting asks down-curve would inflate 76-84 asks into the cap.
- Lightweight star effects F/D -4, G -3 (game_manager + main.py
  mirror); talent centre 81.8->75.9; refs strength .645 / top15
  75.88 / off .330 / def .290 / fatigue 1.032; correction clamp
  symmetric [-1.10,1.10] so pre-deflation saves recentre DOWN;
  star_scoring_weight centre 72->68; base goals 1.64->2.12
  (2.45 by 384g harness, corrected by season form: 2.926 GPG at
  2.45 -- reused-roster harness never ticks injury recovery);
  PP base p restored 0.22->0.25 (SIM TRUTH lane's flagged
  re-check: season GPG moved 3.07 bulk -> 2.60, PP 18.5).
- GameSim: anchor 0.76 UNCHANGED (GPG level was in band);
  OZ gate .45->.40, contest .62->.52, PP contest .09->.05/.045.
  Iter2 (gate .38/contest .48/PP .02) pooled GPG 2.474/PP 17.0,
  reverted. AdvGS anchor 1.10 unchanged (healthy-copy baseline
  3.055 n=64 vs lightweight 3.008 same form; season-equivalent
  ~2.64 by lightweight healthy/season ratio).

### After (PASS except named)
| Path | Sample | GPG | SOG | SV | PP | OT | Ross |
|---|---|---|---|---|---|---|---|
| Lightweight season | 4 seasons | 2.589 PASS | - | .917 PASS | 20.7 PASS | 23.2 PASS | 133 PASS (100pt 4.5) |
| GameSim pooled iter1 | 328g | 2.576 PASS | 31.3 ~ | .921 ~ | 17.2 FAIL | 20.4 PASS | pace 160-368 FAIL conc. |
| Factor spot light | n=192/64 | baseline healthy-copy 3.01-3.11 | talent+8 d_home +0.91..+1.01 (AdvGS ref +1.15) | weak goalie +0.77..+0.87 (GameSim ref +0.81) | elite goalie d_away -0.36..-0.39 |||

GameSim PP/SV marginal miss is personal-ceiling-bound
(finishers deflated ~5, goalies ~3; PP conv/SOG ~9.8% vs NHL
~11.7 at NHL-like PP SOG/opp 1.76): further lift is a protected-
envelope design call (PP scenario lift already at 1.5 cap), not
another contest knob -- named, not hidden. Art Ross concentration
unchanged/worse in 82g samples (leader 10-23 pts per 5.1 g/team);
lightweight season Ross 133 in band. Concentration remains the
deployment/shooter-share design call from above.

Regression: tests/test_reanchor_thresholds.py 4/4 (new),
test_lightweight_league_recenter 5/5 (refs/clamp updated),
qa_scoring_balance 15/15, qa_generation_distribution fresh
--check PASS, py_compile edited files PASS. Pre-existing:
test_r4_trade_economy 5 fails from scout-belief noise on stubbed
fixtures (perceived ovr 74-91 for one 88 fixture; centre shift is
additive and cannot break term monotonicity) -- not this lane.
Raw: qa_balance_output/season_event_reanchor{1..6}.json,
season_light_reanchor{,2,3}.json, factor_reanchor_spot{,2}.json.
Fresh-code multi-year soak still owed (running seeds predate
deflation + this re-anchor).

## Gate C SIM TRUTH question gate (2026-12-25, qa_sim_truth.py)

Harness `qa_sim_truth.py`: paired same-seed/matchups bulk (lightweight)
256 / quick (AdvancedGameSim) 128 / watched (GameSim HF) 64 baseline,
plus discipline arms (roster discipline forced 20 vs 95) and a
sequential 1,312-game bulk season (32 teams x 82). Regress after fixes:
bulk 128 / quick 64 / watched 32 + arms (424 jobs,
qa_output/sim_truth_regress3.jsonl) + season rerun. Raw:
qa_output/sim_truth_{paired,discipline,season}.jsonl/json (baseline),
sim_truth_analysis_baseline.json, sim_truth_regress3.jsonl,
sim_truth_season_regress3.json, sim_truth_analysis_regress3.json.
Regression `tests/test_sim_truth_coherence.py` 0 failures. Soaks not
touched. Caveat: scoring anchors were being re-anchored by the balance
lane during measurement (LIGHTWEIGHT_BASE_GOALS 2.45->2.12,
GAMESIM_LEVEL_ANCHOR 0.76, LIGHTWEIGHT_PP_BASE_P 0.22->0.25 restored);
paired cells are fresh-roster, season form differs. Parity levels are
therefore a snapshot, not a settled calibration.

Baseline FAILs fixed in this lane (all measured, not code-read):
watched team GA double-counted (ts GA = 2x score 111/128 tg), team
xG/FO% sync dead (xG read 0), player PPG never flushed (53/128),
player penalties never counted, logged xG was pre-goalie index
(5.89/tg vs 2.59 goals, buckets overstated up to 5x) now final goal
prob, watched injuries hit-only (6 types, mean 2.6 games) now general
roll + hit path scaled to mechanism share, fight tension denominator
assumed 0.175 vs measured 0.062, OT finishing lift (67% of OT games
went SO); quick team hits 0, GF/GA missed OT/SO goals (124/256),
player PPG never recorded (122/256), attempts labelled SOG
(42.7/tg vs ~26 on goal), OT shot mult 2.5x (SO 3.1% of games);
bulk player shots summed SOG+goals (+3.07/tg), SOG uniform 25-35
(sd 3.2, truncated) now Gaussian sd 5.5, SH/EN/SO allocation
structurally 0, no faceoff ledger, discipline-blind PPO (2.79 vs 2.80
arms) and uniform PIM culprit (corr -0.003); injury_data hit scale
never applied. Second wave (regress): quick rebound/deflection goals
bypassed team ledger/PPG/plus-minus/PP-end/goalie GA/SOG (gbp summed
to score 124/256), blocker never credited (blocks 0), no faceoffs at
all (box score 0-0; shared roll_faceoff_game_stats existed unwired),
went_to_overtime absent (period ends 4 in regulation wins, so
period>3 was always true and parity went_ot always True), sudden-death
second OT goal in a shift booked then truncated from score, EN-on-PP
goal player PPG != team PPG, goalie SA read 0, culprit uniform
(disc/PIM corr +0.06 wrong sign); watched goals_for/by_period created
lazily (scoreless team read None), SO winner goal unbooked, season
hits/blocks were a separate re-roll (player hits = team hits 4/128,
blocks 17.9 vs actual 10.7/tg) now flush actuals incl. mid-game
lineup changes; bulk PIM culprit weight softened (season PIM/GP vs
discipline r -0.85 -> -0.76, still strong); production SOG flush
fallback attempts-as-SOG when key absent (game_manager/main mirrors).

Q-by-Q (regress3 unless baseline named):
- Q1 quick/watched/bulk parity: FAIL/OPEN (calibration, balance-lane
  anchors). GPG/team bulk 2.855 (sd 1.71) / quick 3.273 (2.01) /
  watched 2.047 (1.46); baseline 3.066/3.043/2.594. SV .908/.901/.930.
  PP% 24.4/27.4/19.0 at PPO 2.88/2.99/2.55. OT 22.7/29.7/12.5%, SO
  9.4/14.1/9.4%. SOG 29.2 (sd 5.4) / 32.3 (12.9, attempts 45.8) /
  27.6 (8.5). Hits 24.3/19.8/24.4. Home-away GPG +0.37/-0.02/-0.34
  (watched n=32, noisy). Same matchup is a different sport by engine
  until anchors settle; do not quote a single league GPG/PP/SV.
- Q2 stats coherent: PASS. Every coherence check 100% at regress3
  (bulk 256 tg, quick 128, watched 64): PPG = opp PKGA, PPO = opp
  PKO, GF/GA = score, goals_by_period sums to score, goals_by_strength
  sums to counted goals (SO excluded), player goals/PPG/shots/hits/
  blocks = team, faceoffs mirror, goalie saves+GA = SA, opp goalie
  SA = SOG - EN (watched 57/64, +-1 in 7). Blocks/tg bulk 18.2 vs
  quick 10.0 / watched 10.5 (bulk roll high, OPEN). Watched FO volume
  34.2/game total vs bulk 62.0 / quick 60.9 (NHL ~62): stoppage
  frequency, OPEN.
- Q3 TOI: PASS with OPEN outliers. Line TOI F1-F4 bulk 18/15/12/9
  exact template (no variance, lightweight by design), quick
  19.7/15.3/11.7/8.8, watched 21.4/16.6/13.4/10.0; D1-D3 bulk
  24/20/16, quick 22.6/18.0/14.6, watched 23.6/19.6/16.1. Goalie TOI
  quick 55.9, watched 60.0. Max skater TOI quick F 32.3/D 33.0,
  watched F 46.6 (single-game outlier, OPEN). Season goalie starts:
  top-goalie share mean .684, max 63 starts, 30 goalies 50+ starts,
  2.56 goalies used/team -- PASS.
- Q4 injuries: PASS. Rate/tg bulk .289 / quick .227 / watched .250
  (baseline .305/.285/.312; NHL ~.31). Types 32/20/15 distinct in
  regress cells (baseline watched only 6). Mean games missed
  8.6/9.6/6.3 (n=73/25/17; NHL ~8). Season: 797 episodes, 24.9/team,
  mean 8.4 games p50 5, 41 types, goalies 45/797 episodes. Recurrence:
  217/478 players 2+ episodes, same-type repeat 18, mean gap
  return->next 17.3 team-games -- no recurrence spiral.
- Q5 penalties/discipline: PASS direction, magnitude OPEN. Arms
  PPO/team disc20 vs disc95: bulk 5.29 vs 1.78 (n=64/arm), quick
  4.15 vs 2.65 (24), watched 3.92 vs 2.13 (12); baseline bulk/watched
  were flat. Extreme-roster perturbation; at league team-mean spread
  the rate scale is ~+-5%. Player disc/PIM corr bulk -.14, quick -.17,
  watched -.01 (per-game); bulk season PIM/GP corr -.76 still
  near-deterministic (OPEN). PIM/tg 7.4/6.0/8.7, penalties/tg
  2.88/2.99/2.95.
- Q6 fight/momentum/form: PASS no phantom momentum. Next-goal same
  team quick 172/346=.497, watched 49/97=.505. Season lag-1 r GF
  -.038, GA +.008, pts +.011 (2,592 pairs), player pts -.022
  (42,261) -- form does not autocorrelate beyond team quality.
  Win-streak dist 1:330 2:160 3:71 4:35 5:20 6:14 7:8 8:5 9:2 11:1.
  Fights watched 0.406/game (baseline .062); quick/bulk record no
  fights (OPEN fidelity gap).
- Q7 xG honest: watched PASS, quick PARTIAL, bulk OPEN (no xG).
  Watched buckets mean_xg vs goal_rate: 0-.02 .0028/.0011 (n=882),
  .02-.05 .032/.038 (476), .05-.10 .075/.058 (696), .10-.20 .126/.156
  (276); xG/tg 1.64 vs GPG 2.05 (blocked attempts carry ~0 xG).
  Quick grade xG A .14 vs .117 (896), B .08 vs .072 (2,038), C .05 vs
  .020 (2,395) -- C overstated 2.5x; aggregate xG/tg 3.19 vs GPG 3.27.
- Q8 comeback/EN/OT/SO: PARTIAL/OPEN. Trail-1 after 2 periods
  win/pts: bulk 10/16 of 41, quick 8/13 of 19, watched 1/2 of 13
  (n small); trail-2 bulk 0/1 of 38, quick 2/5 of 16, watched 0/0
  of 7. EN goals/tg bulk .152, quick .000, watched .078 (NHL ~.18:
  quick EN effectively absent FAIL/OPEN). SH/tg bulk .078, quick
  .031, watched .000. OT/SO rates in Q1 (quick SO share of OT 47%,
  watched OT rate low at current anchor).

## Lane E USER EXPERIENCE question gate (2026-12-24)

Path: `qa_lane_e_ux_gate.py` (new; offscreen Qt 1280x800, fresh Toronto
career, `LD_LIBRARY_PATH=/tmp/egl` stub libEGL -- VM lost libEGL.so.1,
offscreen never calls it; PySide6-Essentials 6.12.0 user-site) +
`qa_scout_ai_measure.py --out qa_output/lane_e_scout.json`. Raw:
`qa_output/lane_e_ux.json`, shots `qa_output/lane_e_shots/` (23).
Running 5x10y soaks untouched (nice 5; wall times contention-inflated,
viz judged on CPU time). Final run: all checks PASS, exit 0.

### Q-by-Q
- Density PASS: worst-20 re-verify vs metrics_after; awards .890
  (staged reveal, by design), deadline .838 (dense content, dark-bg
  metric artifact), development .812, FA .800. Fixed season_meeting
  .854->.642 (6 labels/1 btn -> club panels) and contract_negotiation
  .835->.592 (idle dead controls -> context panels).
- Task clicks PASS (by construction, buttons verified rendered; EHM =
  judgement estimate, no human timing): advance 1, roster->profile 2,
  lines auto-best 2, shop->accept 3, sign FA 3, standings 2 (key 6),
  presser auto 2, save 1 (Ctrl+S), watch 3 (EHM ~2, only loss),
  scouting 1, tactics 2, any of 69 screens 2 (6 menus, 69 items,
  15 hub tiles, keys 1-9/Space/Ctrl+S/Esc/?).
- Blockers PASS after fix: all 13 production shapes clicked; 11 routed
  to screens/callbacks, season_integrity + compliance_check_failed_*
  were buttonless dead ends -> now "Save Career (for Report)" -> save
  screen. Day-1 blockers now captaincy_choice + season_meeting only.
- Inbox PASS / presser OPEN: 24d advance Sep15->Oct9, 26 msgs
  (1.08/day), actionable 18/26 (69%; 14 trade offers = 0.58/day,
  watch spam), categories Trade14/Scouting5/Media3/General3/
  Contracts1. Pressers 0 in headless advance (prompts off) -- presser
  value not measured here; closure QA Auto-answer PASS stands.
- Scouting belief PASS after fix: JPA bands r .56/.76/.89/.96, MAE
  7.7/5.6/3.6/2.2, top50 overlap 14/18/20/31, AI value partial corr
  given displayed .10/.04/-.03/.03 (no off-card leakage), real head
  scouts JPA 9-19. Display was broken: PlayerTable OVR = stale
  p.overall (MAE 10.1 vs truth, 1.2% exact, neither truth nor belief);
  scouting picker/band filter + compare + context menu read true
  overall; profile attributes/composites raw truth. All now
  displayed_overall/displayed_attribute (own exact, others belief;
  table shown = belief 100%, MAE vs truth 6.5 = fog working).
- Analytics PASS: analytics/team_analytics read no true-rating fields
  (xG from recorded shots only, puzzle not answer); profile belief
  shift above closes the attribute leak.
- Save/load PASS: 7 phase boundaries (preseason/regular/deadline/
  playoffs/draft/FA/offseason) save+load, date/team kept, 1.78MB,
  save 1.4-1.7s load 1.1-1.4s (contention wall). Size up from 0.60MB:
  seeded FA pool now persisted (566 players).
- MP PASS: qa_lane4_spectator_wizard_a11y 53/53 (host/client/
  spectator parity, spectator never blocks advance, replay/gap,
  forged rejected, MP route gates, wizard FF).
- A11y PASS: roster controls 73/73 named-or-text + focusable, menu
  69 items, 150% scale applies, inbox h-scroll 0 at 150%, lane4
  contrast/focus-ring/NoFocus checks in the 53.
- Visualizer PASS: 600 playback ticks CPU median 0.45ms p95 0.68ms
  max 2.76ms (<16.7ms budget); warm scrub 0.11-8.71ms, cold scrub
  121ms first touch (checkpoint build; prebuild exists). Watch blank
  .399, team-chip scorebug + side panels legible in shot. Caleb-PC
  smoothness/DPI still OPEN (headless only).

### Fresh-career softlock found + fixed (blocker substance)
Fresh Toronto payroll $35.1M vs $78M floor (all 32 clubs $23.6-36.1M
under floor) and league.free_agents empty (pool only in
database_manager; FA screen 0 players) -- first Continue blocked by
an unreachable floor routing to an empty market. Fixes:
setup_new_game seeds league.free_agents (566); database_manager
scales non-ELC deals up to each club's designed target_payroll
(mirror of existing scale-down net; ELC untouched, 20.5M indiv cap).
After: payrolls $81.7-103.4M med $99.6M, 0 under floor / 0 over cap,
FA screen 226 labels/132 buttons. Knock-on for salary lane: FA asks/
expiry market still on old bands; future fresh careers only (running
soaks/saves unchanged).

### Regression
qa_density 31/31 PASS. qa_friction_fixes FAILS pre-existing/other-lane
(manager_career.pick_balanced_answers missing in current tree, not
touched here). Human battery + Caleb-PC DPI/smoothness OPEN.

## Parity rerun post-deflation/re-anchor/archetype/PP-unit (2026-12-25)

Harness `qa_sim_truth.py paired` same seed/matchups bulk 256 / quick
128 / watched 64 (fresh-copy form) + bulk season-form 1,312g
(32x82 sequential) + GameSim coarse season-form 2x164g
(`qa_event_season.py`). Bands GPG 2.5-2.75 / SOG 29-31 / SV
.900-.920 / PP 19-22 / OT 19-26 / hits ~20-27. Raw:
qa_output/parity_rerun{,2,3}_20261225.jsonl + analyses,
parity_rerun{,3}_season_20261225.json,
parity_rerun_event_coarse_20261225.json. Running soaks untouched;
no GitHub.

### Before (anchors GameSim 0.76 / AdvGS 1.10 / bulk PP base 0.25)
| Path | n | GPG | SOG (sd/med) | SV | PP (PPO) | OT/SO | Hits | Verdict |
|---|---|---|---|---|---|---|---|---|
| Bulk fresh | 256 | 2.711 | 29.1 (5.4/29) | .913 | 23.9 (2.91) | 23.4/10.2 | 24.2 | PP FAIL, rest PASS |
| Quick | 128 | 3.203 | 31.8 (12.9/28) | .902 | 28.4 (3.14) | 23.4/13.3 | 19.5 | GPG/PP/SOG-mean FAIL |
| Watched HF | 64 | 2.297 | 29.1 (11.3/28) | .926 | 20.2 (2.59) | 15.6/12.5 | 25.0 | GPG/SV/OT FAIL |
| Bulk season-form | 1312 | 2.647 | shots 29.4 | .915 | PPG/tg .610 | 24.0/- | 23.0 | PASS (Ross 154, 100pt 6) |
| GameSim coarse season-form | 328 | 2.456 | 30.5 | .924 | 14.0 (2.80) | 26.5/- | - | GPG/PP/SV FAIL |

Paired GPG diffs before: quick-bulk +0.340 (se .172, n128),
watched-bulk -0.562 (se .179, n64), watched-quick -0.977
(se .207) -- same matchup, different sport, confirming the
SIM TRUTH Q1 FAIL was still live after the four fix waves.
Quick rose with PP-unit dressing, watched/coarse fell with
PP2 dressing + deflated finishers; bulk level was already right.

### Anchor fixes (clear level gaps only)
- `GAMESIM_LEVEL_ANCHOR` 0.76 -> 0.86 -> 0.89 (both HF and coarse
  forms low, so shared anchor, not HF-only factor; measured
  elasticity ~0.5).
- `ADVGS_LEVEL_ANCHOR` 1.10 -> 0.89; `ADVGS_PP_VOLUME_MULT`
  0.90 -> 0.80 (quick PP composition after PP units dress).
- `LIGHTWEIGHT_PP_BASE_P` 0.25 -> 0.235 -> 0.225 (fresh PP high,
  season PPG/tg had headroom); lightweight base goals unchanged.
- Shared `PP_CONTEST_MULT` unchanged: quick/watched/coarse PP
  needs point opposite ways, it cannot arbitrate them.

### After iter2 (same paired seeds; bulk season rerun)
| Path | n | GPG | SOG (sd/med) | SV | PP (PPO) | OT/SO | Hits | Verdict |
|---|---|---|---|---|---|---|---|---|
| Bulk fresh | 256 | 2.701 | 29.1 (5.4/29) | .913 | 22.1 (2.92) | 23.0/9.4 | 24.2 | PASS (PP at band top) |
| Quick | 128 | 2.660 | 30.5 (12.1/29) | .915 | 22.6 (3.09) | 24.2/10.2 | 19.8 | GPG/SV/OT PASS; PP +0.6, hits -0.2 marginal FAIL |
| Watched HF | 64 | 2.531 | 28.7 (10.5/28) | .914 | 22.1 (2.62) | 18.8/6.2 | 24.0 | PASS except OT -0.2 / SOG-mean -0.3 marginal |
| Bulk season-form | 1312 | 2.686 | shots 29.4 | .914 | PPG/tg .562 (~19.3 at PPO 2.92) | 23.4/- | 23.2 | PASS (Ross 153 band 90-160, 100pt 10, 780 inj eps) |

Paired diffs after: quick-bulk -0.184 (se .155), watched-bulk
-0.289 (se .202), watched-quick -0.156 (se .196) -- all within
~1.4 se of zero; bulk fresh form runs hot vs its own season form
(2.701 vs 2.686 now close). GPG spread across engines
0.906 -> 0.170. Coherence: all checks 100% except opp-goalie
SA = SOG-EN quick 254/256, watched 120/128 (known +-1 EN
bookkeeping, SIM TRUTH lane).

OPEN, not hidden: (1) SOG distribution shape quick/watched sd
12.1/10.5, med 29/28, range to ~72/64 vs bulk sd 5.4 -- mean
parity only, shape is an event-volume design issue, no anchor
fixes variance. (2) Coarse season-form PP 14.0 pre-fix vs
watched 20.2: anchor lift projects coarse PP ~16-17, still
FAIL; coarse form not rerun post-fix (328g, ~11 min wall under
soak contention) -- owed before quoting full-detail league PP.
(3) Quick hits 19.8 vs bulk/watched 24.2/24.0; bulk blocks
season 17.1/tg vs quick/watched ~10.3 (pre-existing OPEN).
(4) Art Ross 153 season-form: in wide band, above NHL 110-135
-- concentration, unchanged by level anchors.

Regression: tests/test_sim_truth_coherence.py 0 failures,
test_reanchor_thresholds.py PASS, test_lightweight_league_
recenter.py 5/5, py_compile scoring_balance/quick_sim PASS.

## Beta4 integration (2026-12-25, VERSION 0.26.44)

Question gates A-F + blind/exploit + perf/data/onboarding +
ops/feel/a11y landed (sections above + BLIND_EXPLOIT_20261225.md
+ PERF_DATA_ONBOARDING_20261224.md). Closure:
BETA_CLOSURE_20261225.md. Q-gate verdicts: A PASS/OPEN (fresh
soak), B PASS, C coherence PASS / parity FAIL-OPEN, D PASS with
salary-signal + cap/roster long-run FAIL-OPEN, E PASS headless /
human OPEN, F PASS/OPEN (fresh soak), blind/exploit PASS except
save-scum design-accepted, perf/data/onboarding mixed with fixes
shipped, ops/feel/a11y PASS 38/38.

Integration battery re-measured this pass: run_regression core
11/13 first run (ops FAIL = CHANGELOG/version-bump race, rerun
38/38; visualizer-engine FAIL = wall-clock 35.5s checkpoint
build under shared-CPU contention, CPU 6.35s -- harness now
process_time, rerun 51/51 build 5.88 CPU-s; other 11 PASS).
Gate harnesses: blind exit 0, exploit 24/25 -> P15a RNG mate-
expiry test brittleness pinned -> 25/25, generation fresh+draft
--check PASS, differentiation failures none, gate-D exit 0,
lane-F FAILURES none, lane-E 23 PASS/0 FAIL then OOM-killed
inbox day 23/24 (full PASS earlier 2026-12-25), save-audit
51/51, audit harness compiled 2026-12-25 (soak 28/50 champion
seasons, full reg seasons n=24, GPG/tm mean 2.276 sd 0.305
in-band 8/24 mixed code; areas FAIL/OPEN as listed there).
Gate units direct: sim-truth coherence, gate-A 4/4, generation,
re-anchor, archetype 9/9, differentiation 7/7 all PASS.
No S1 product regressions; 2 S2 harness fixes; no tuning.
Package SHA stamped below post-package (zip cannot contain
its own hash); in-zip ledger copy predates the stamp.
Beta4 package stamp: puck-dynasty-native-beta4-20261225.zip,
839 files, 41580402 bytes, SHA-256
1e3d4a98cfe8716c901c4c67e87c1bbb93d32b6a96db47e47c9fe4c34bf7c994
(testzip None; excludes archive/qa_output/saves/__pycache__/
.git/logs + telemetry/screenshot bulk).

## Soak final + beta5 integration (2026-12-25, VERSION 0.26.45)

Soak 50/50 complete: 5 seeds (101/202/303/404/505) x 10y,
detail=quick lightweight, all final 2036-07-01, detail in
SOAK_50_50_20261225.md. Mixed code across resumes -- completion
+ late-run health evidence, not fresh single-version proof.
No new softlocks in final resumes, no code fix needed.
October invariant errors 0/seed from Oct 2032; dup ids 0 every
October; AHL max/team <=34 from Oct 2033 (was 45-48 in
2027-30); prospects max/team <=40 from Oct 2032 (was 53-57),
total 631-781 by Oct 2035; FA 885-1,136 Oct 2035. Final July-1
census: invariant errors 0, warnings 121-160, AHL total
529-555, prospects 622-773, FA 1,202-1,349, dup 0, players
3,496-3,592, save 13.5-13.9MB, RSS peak 1.64-2.03GB.
Historical pooled invariant new errors 553 (dress_short 226,
ahl_over_hard 167, cap_over 98, duplicate 55, under_floor 7),
concentrated pre-fix. Champions 24 distinct/50 (Toronto 8 =
user club every seed), distinct/seed 7/7/8/8/9, repeats 5/45.
Scoring pooled GPG/team 2.16-2.35 early -> 2.76-2.79
(2032-35), SV% .929 -> .911, PP 18.9-20.5%, OT 26% -> ~20%;
2035/seed GPG 2.65-2.92, SV .907-.915, PP 18.5-20.0%, OT
18.7-21.4%, shots ~29.7. Caveats: seed101 seasons list 9
entries (2030 missing, champions carry all 10);
days_simulated inflated by resume double-count, do not use;
2036-07-02 advance past July-1 trough untested.
Beta5 core regression: run_regression.py 13/13 PASS first run.
No tuning in integration. Package SHA stamped below
post-package (zip cannot contain its own hash); in-zip ledger
copy predates the stamp.
Beta5 package stamp: puck-dynasty-native-beta5-20261225.zip,
865 files, 44096835 bytes, SHA-256
a39690cb52fd08be4c50c5aacfd8832c7b9b0562fc58899000d451b62520e7d3
(testzip None, VERSION 0.26.45; excludes archive/qa_output/
saves/__pycache__/.git/logs + telemetry/screenshot bulk).

## Pre-PC audit beta6 (2026-12-25, v0.26.46)
Fresh single-version soak lane A: 4 seeds x 2 seasons, 8 champion
seasons, invariant new errors 0, GPG/team 2.765±0.096, SV .9110,
PP 19.66%, OT 21.3%, shots 29.38, Art Ross mean 138.6 (115-156),
champions 7 distinct/8. Evidence qa_prepc_laneA/REPORT.md.
Exploit/UI/docs fixes: tests 21/21 + 17/17 + UI 23/23, 70/70
screens, regression quick 6/6. See PREPC_AUDIT_20261225.md.

## Beta7 five-lane + integration (2026-12-26, VERSION 0.26.47)

Lane evidence: qa_beta7_ui/logic/depth/depth_logic/soak/
integration REPORT.md; summary BETA7_AUDIT_20261226.md.
Audit pack held, NOT sent to Chris.

UI (lane1): real career Boston 2026-09-15, 70 screens x3 sizes,
0 construct errors; refresh leaks staff_detail +124/contracts
+98/schedule +50/inbox +22 widgets per refresh -> delta 0 after
3 refreshes (39/39 regression); 448 modal sites/46 files routed
through modal.* (player_editor last 2 at integration; grep 0 raw
QMessageBox.question/warning/information/critical outside
modal.py); schedule/contracts/calendar/draft-central clipping,
numeric-vs-text sorting (6 sites), AHL shells 64/63 -> 31 rows.

Logic round 3 (lane2): 17/17 new + exploit 25/25, invariant
27/27, save-audit 51/51, cap-over 26/26. Direct-call probes:
trade [star,star] 1621->3242 double-count root-fixed; stale
$12Mx7 pending extension after buyout+min signing fixed;
buyout/offer-sheet/waiver/emergency-signing caller-trust holes
closed. Lived seed1101 2028-07-01: dup 0/3503, save/load
fingerprint identical (3568 rows), 10d July advance no softlock.
Sim parity re-measure (seed base 20261224, paired): bulk n=32
GPG 2.688 PP 28.98% SV .9154 OT 15.6%; quick n=32 GPG 2.672
PP 23.6% OT 15.6%; watched n=16 GPG 1.969 PP 10.47% SV .9317
OT 6.2% -- watched ~0.7 GPG/team below bulk/quick, known gap,
no tuning. Small-n PP/OT noisy.

Depth (lane3): 39/39 harness, real controls; almanac/
onboarding/player-editor+CSV/async-MP new screens; save/load
roundtrip for history/editor/async state. Async has no live
two-machine test; draft picks in async trades reported, not
moved. CSV league has no AHL/FA/draft pool beyond the file.

Depth logic (lane4): 9/9; league-memory 61/61. Board gate
paired: conf90 3/3 signings OK, conf30/10 only $0.85M OK
($3M/$8M blocked), conf55 $17M blocked/$14M OK (charge $80M/
ceiling $104M). Staff morale target paired n=200: conf10 50.5,
30 54.5, 55 58.5, 90 61.5 (spread 11.0); morale_factor 0.925@30
vs 1.075@90. Scouting belief MAE n=300: JPA30/60/90 5.71/4.08/
1.86 at 0 viewings -> 2.98/2.17/0.97 at 10; 8 identical JPA60
scouts SD 4.23; interval coverage F73.6 D77.1 C83.6 B91.6
A100; A/B exact-truth leak 7320/7320 -> 0 exact every grade.
Memory: pregame inbox 0->1 deduped, blowout/revenge recorded,
event log cap 600.

Soak/perf (lane5): 4 seeds (1101 Toronto/2202 Edmonton/3303
Boston/4404 Florida), Small DB quick, resumed lane-A 2y
checkpoints, frozen 0.26.46 snapshot extension, mixed-version.
Harvest: final 2029-11-01..2030-01-01, 3 champion seasons +
yr4 partial each, NO 5y claim (target 2031 not reached).
Census 38-40/seed invariant errors 0 all, dup max 0, AHL
max/team <=34, RSS peak 1418-1444MB, final vmrss 853-871MB,
saves ~10.0-10.4MB all ok, stuck 3/seed recovered, errors [].
Daily hook new errors: 0/0/1/0 (3303 2029-10-31 Ottawa
dress_short_uncoverable, transient). Final warnings 31-56.
Champions 10 distinct/12. Scoring 12 full reg seasons pooled:
GPG/team 2.754 (2.635-2.926), SV .9114, PP 19.53%, OT 21.43%,
shots/team 29.43; Art Ross mean 138.1 sd 13.9 range 115-156
n=12; Rocket mean 68.3 range 56-84. Perf: _seeded_gauss/
_belief_params lru_cache + roster_limits single-pass, exact-
value tests 6/6, Jul 1-3 CPU 16.70->14.78s (-11.5%, Jul1 -13%)
same checkpoint; advance nondeterministic across processes
(fingerprints differ identical code+checkpoint).

Integration: leftovers fixed (game-date buyout ban, extension
fail-closed, waiver all-org-lists+guards, season-phase pure
display Sep=Pre-Season/May-Jun=Playoffs, player_editor modal,
board media_heat/patience_memory real half-wired bug fixed
production-side qa_people_systems 55/59->59/59, prematch
presser memory ctx). Regression: core 12/13 -> bundle
allowlist +9 depth modules -> 13/13 (bundle rerun 1/1, other
12 unchanged); UI 39/39, depth 39/39, logic 17/17,
depth-logic 9/9, perf 6/6, integration 19/19, people 59/59,
league-memory 61/61, exploit 25/25, invariant 27/27,
save-audit 51/51. Package stamp post-package below; in-zip
ledger predates stamp.
Beta7 package stamp: puck-dynasty-native-beta7-20261226.zip,
729 files, 41548405 bytes, SHA-256
41760f2a5d934952cff68bd1ba76e45941492acdbc3164b58b17e7561aa23f62
(testzip None, VERSION 0.26.47; excludes archive/qa_*/ bulk
screenshots/saves/logs/__pycache__/telemetry/saves/.git --
qa_beta7_*/REPORT.md kept; beta6 had included qa_balance_output/
qa_shots_draft/telemetry bulk, dropped per beta7 packaging spec).

## Beta8 four lanes + integration (2026-12-26, VERSION 0.26.48)

Sim parity (lane1, qa_beta8_sim/REPORT.md): paired n=256/path,
league seed 20261224. Before bulk 2.717 / quick 2.709 / coarse
2.537 / watched 2.547 / playoff 2.580 GPG/team (beta7 "~0.7
watched gap" was small-n noise; real GameSim-wide gap ~0.17).
Fixes: GameSim one-timers generated (PP flank/slot/point 30%, EV
talent-gated, 3v3 OT 18%; AdvGS shorthanded PP-rate bug fixed),
possession _battle_roll compression (sum damp 0.40, avg 0.45, FO
0.55), chip-in per-attribute averages, lane-read average,
home volume (GameSim OZ gate home x1.025/away x0.992, AdvGS puck
edge 0.02->0.05, bulk home +0.05->+0.035), background penalty
0.0091->0.0096, OT 3v3 tilt passed. After bulk 2.703 / quick
2.740 / coarse 2.715 / watched 2.568 / playoff 2.723; watched
0.135 below bulk (target ~0.10, not inside); SV .9125-.9140;
PP bulk 22.44 / quick 22.63 / coarse 18.12 / watched 19.35 /
playoff 17.93; OT 23.05-24.61%; home edge bulk +0.234 / quick
-0.035 / coarse +0.289 / watched +0.020 / playoff +0.234.
Factor residual: talent8 coarse +2.125 vs bulk +0.836;
injured-home away lift coarse +1.031 / watched +1.125 vs bulk
-0.047. Lightweight season harness Art Ross after 125.5+-8.8
(range 116-137, n=4), leader goals 61.25, 100-pt players
4.5/season -- vs soak Art Ross below; discrepancy OPEN, no
star-weight change.

Determinism/perf (lane2, qa_beta8_perf/REPORT.md): same
save+seed now reproduces trajectory across processes/hashseeds
and save/load == continuous (2028-07-01 + 2029-11-01 checkpoints,
fingerprints identical); rng_state.py career seed + stream
position in saves, MP snapshots omit rng_state. Scout-tips
dispatch cum 17.38s/20.5% -> 4.31s/7.7% (profile shares,
contention-inflated). Save RSS transient 944.9 -> 490.3MB on
2028 checkpoint (+496 -> +41MB over load), process peak
1028 -> 712MB, save CPU 8.89 -> 10.94s; projected soak peak
~0.9-0.95GB vs 1.42-1.44GB, NOT re-soaked. RSS slope ~64MB/yr
census (449MB 2028-07 -> 534MB 2029-11 after load).

UI (lane3, qa_beta8_ui/REPORT.md): inline setStyleSheet
905 -> 81, hex 1,285 -> 15, distinct hex 184 -> 12 (native_ui
excl. theme/palette/team_colors); tactics h-scroll 1024
33px -> 0; staff labels unclipped; UI regression 39/39,
74/74 screens construct.

Soak/measurement (lane4, qa_beta8_soak/REPORT.md, beta7
0.26.47 frozen snapshot): fresh seeds 5505 Toronto / 6606
Edmonton / 7707 Boston / 8808 Florida. Harvest 5505+7707
3 champion seasons + S4 partial, 6606 stuck 2027-02-09,
8808 S1-month partial. NO 5y claim. Daily-hook new invariant
errors 39/12/1, all cap_over AI clubs $0.18-5.48M over
cap+LTIR; census errors 4+4. Scoring pooled 6 reg seasons
(8,062 games): GPG/team 2.797, SV .9097, PP 19.81%, OT
20.95%, shots/team 29.37, hits/team 22.48. Art Ross
147.0+-7.6 range 135-157 n=6; Rocket 72.2+-7.7; standings
1st 130.0+-10.0, last 65.5+-2.8. Salary partial r(true|
displayed, age) JPA13 .516 generation -> .456 2029 rollover;
quartile spread 7.3 ovr. Ironman full-84 61.7/season
(1.93/team), >=80 4.04/team, regulars GP mean 70.5,
P(full|full) 20.5%. RSS peak 1560/1403MB, final vmrss
994/901MB, ~+250MB/yr. Salary/ironman = taste proposals,
no retune.

Integration fixes: (1) AI cap_over = real gate breaches
(invariant math == day-gate math). _enforce_cap buyout
candidates ignored NTC refusals + single-pick failure ended
pass as residue; no demote+backfill at 18+2. Fixed clause
filter + candidate iteration + progress-verified
demote+backfill. Repro seed5505 save +90d: before 3 cap_over
by 2029-12-06 (MTL +$4.96M dead $24.87M buried $16.94M,
NYR +$0.63M, DAL +$1.18M), after 0 invariant errors to
2030-03-01. (2) Seed6606 LTIR dead-end: escalation
trade-value gates <=50/<=150 predated 2026-12-24 re-anchor
(64-ovr depth ~300, Edmonton min 207) = dead code;
recalibrated 500/ovr<=67, demote 750/ovr<=70, last-resort
waive ovr<=79 lowest-value-first; locked 82+ fails closed.
Feb-1 checkpoint advances through Feb 9, gate $103.55M.
(3) native_ui/VERSION + installer.nsi resynced 0.26.46 ->
0.26.48. Tests tests/test_beta8_cap_ltir.py 6/6.
Battery: core 13/13, sim parity 10/10, determinism 23/23,
UI 39/39, save-audit 51/51, exploit 25/25, invariant 27/27,
cap/LTIR direct 23/23, qa_cap_over_fix 26/26.
Audit pack held, not sent to Chris; no GitHub push.
Package stamp post-package below; in-zip ledger predates stamp.
Beta8 package stamp: puck-dynasty-native-beta8-20261226.zip,
737 files, 41596515 bytes, SHA-256
8ff45bf4de117afb018f50cd58866cad40864ae9b9ca2c4ce183a9608ee2f2f7
(testzip None, VERSION 0.26.48; beta7 allowlist + rng_state.py,
tests/test_beta8_*.py, qa_beta8_*/REPORT.md, BETA8 audit;
excludes archive/qa_*/ bulk/screenshots/saves/logs/__pycache__/
telemetry/.git dir).

## Beta9 optimize 2026-12-26 (0.26.49)
Sim quick/coarse/watched/playoff -30/-20/-30/-21% ms/game, 640/640 fingerprints identical; advance Jul -11.7% Nov -8.0% CPU 3d; UI watch frame p95 294->9ms, refresh median 220->73ms; save CPU -56%, load -30%, bytes identical. Nothing cut, census 760py/78 screens unchanged. Detail BETA9_OPTIMIZE_20261226.md. Package stamp post-package; in-zip ledger predates stamp.
Beta9 package stamp: puck-dynasty-native-beta9-20261226.zip, 742 files, 41636756 bytes, SHA-256 2940c24e056360c2fce1e21270656f12680726593511c0af44cf909351078c9f (testzip None, VERSION 0.26.49; beta8 allowlist + BETA9 audit + qa_beta9_*/REPORT.md).

## Beta11 2026-12-26 (0.26.51)
12 lanes A-L (qa_beta11_lane*/REPORT.md), closure BETA11_CLOSURE_20261226.md.
Salary perceived pricing: partial r .713->.394, spread 8.81->4.56 ovr,
R2 .52; bounded prior <=15% decaying. Ironman full-84 1.89->2.13/team
model (NHL 4-7 NOT reached). Sim parity n=512/path: bulk 2.689 quick
2.648 coarse 2.662 watched 2.844 (+0.154, 1.5SE) playoff 2.758 GPG/t;
OT 19-27%, PP 19.8-21.8, SOG 29.6-30.8, SV .907-.915; monopoly NOT
fixed (talent SOG +16/-9 event). Roster census: 35+ 0->34-42, skater
L% 32.7-36.6->59.8-60.6, shapes 1->9-12, payroll med ~99->~95M.
Soak 4x5 mixed-version (2026-28 beta9 snap, ~1.7-2.0 seasons/seed
beta11 snap): GPG 2.710 SV .9128 PP 19.21 OT 21.66 (26,796 games),
no softlock, 7 cap_over error-days yrs4-5 self-clearing root OPEN,
RSS +30-37MB/month no plateau. Watch footage unique rink frames
200/600->457/600, freeze target NOT met under VM load. EHM measured
baseline FAIL/OPEN, pilot ready. Integration battery: tests 44/49
modules (r16b timeout 900s x2 VM, r4/r8c/r21/trade-parity pre-existing
triaged in closure), part2 19/20, det_check x2 byte-identical,
74-screen sweep clean, career smoke+advance+save/load PASS.
Beta10 stamp lives in AUDIT_EVIDENCE_PACK.md (ledger gap noted).
Package stamp post-package below; in-zip ledger predates stamp.
Beta11 package stamp: puck-dynasty-native-beta11-20261226.zip,
1025 files, 61976713 bytes, SHA-256
5334170ab6a4a95c3cf25c477fbd730b4e8a3b686615acfdda3d2c320038b14a
(testzip None, VERSION 0.26.51).

## Scoring retarget 2026-12-29 (modern NHL anchor)
Trigger: full-year playtest 2.58 GPG/tm, Art Ross 91, Rocket 41,
standings 136-47, OT 21.1%. 2024-25 NHL: 3.01 GPG, 28.1 SOG,
SV .900, PP 21.6%, OT 20.7%, 116-52, Ross 121, Rocket 52.
SCORING_TARGET_GPG 2.60 -> 3.02 on every path. Bulk root causes:
possession share = full exp ratio double-counted conversion
(exp 3.4/2.2 realized 4.52/1.93, 87% wins) -> damped 0.18 tilt;
bulk/spatial lacked parity_engine and bulk lacked shared
score-state volume -> wired (bulk ^0.38, spatial conversion);
expectation slope 2.5 -> 2.2, base goals 2.12 -> 2.77; touch
chain lengthened (A/G 1.49 -> ~1.62), star divisor /14 -> /16.
Bulk 6 seasons (qa_balance_proof, 1312g ea): GPG 2.977, OT 22.5%,
PP 21.7%, SV .902, first 119.8 / last 58.0 / spread 61.8,
pts_sd 14.8, Ross 117.7, Rocket 50.0, 100-pt 3.2/season
(baseline 4 seasons: 2.476, OT 20.2, PP 18.9, SV .914,
124/40.3/83.8, pts_sd 20.2, Ross 89.5, Rocket 39).
GameSim season-form 2x384g: anchor 0.85 final (0.97 -> 3.78 GPG/
OT 31.8/PP 33; SS exp 1.25 -> 0.35, OZ gate 0.32 -> 0.27,
PP contest 0.05 -> 0.26): at 0.83 measured GPG 2.845, OT 22.1%,
PP 29.1% (structural residual), SOG 31.2, SV .912.
AdvGS anchor sweep n=128/cell: 1.29 interpolates ~3.0 GPG.
Spatial sweep n=48/cell: XG_BASE 0.25 -> GPG 3.06, OT 16.7%,
SOG 33.1 (SOG structural residual, all event paths).

## OT 26.8% early sample (2026-12-30): noise, no tune
Flagged early sample: first-384-games OT 26.8% after the scoring
retarget. Census: 8 bulk lightweight seasons (qa_balance_proof
season form, 10,496g) sliced by game index. Pooled OT 22.3%,
GPG 2.991. Buckets 0-159 / 160-327 / 328-655 / 656-1311:
OT 22.3 / 23.7 / 22.3 / 21.9% -- no early spike. First-384 OT
across seasons: mean 23.1%, sd 2.2pp (binomial SE alone is
2.1pp), min 20.8, max 26.8 (1/8 seasons, the flagged sample);
rest-of-season 21.9%. First-384 vs rest +1.2pp at SE ~0.9pp --
not significant, and the 26.8 is the max of the samples, i.e.
selection on noise. Verdict: do NOT tune score-state volume /
bulk ^0.38 exponent on this sample; cutting tie manufacture to
chase it would drop pooled OT below the held ~22% and lift GPG
off the 3.02 anchor. One real early effect in the same census:
GPG ramps 2.90 (games 0-159) -> 3.03 (656+), season mean 2.991;
OT barely moves with it. Revisit only if a pooled early slice
(n>=3,000) clears ~25%.

## GameSim PP/SOG structural lane (2026-12-30)
Residual: GameSim PP ~29% / SOG 31-33 vs bulk PP 21.7% / SV .902 /
GPG 2.977, NHL PP 20-22 / SOG 29-31 / SV .900-.905. Harness:
season-form (generated Small league, sequential games reusing team
objects = _simulate_game_full_batch form), seeds 101/202 x 384g.
Before: GPG 2.868, SOG 31.43 (sd 13.1), ATT 49.0, PP 26.5%
(PPO 2.43, PPG 0.643), EVG 2.105, SHG 0.023, ENG 0.063,
SV .912, OT 21.9%, hits 18.6. Decomposition: PP% = 2.54 PP
SOG/opp x 10.4% conv/SOG vs NHL ~1.75 x ~12.3% -- PP VOLUME
multi-priced (1.75x PP_VOLUME_MODIFIER + setup-attrition cut +
keep-in + possession share), conversion low; PP_CONTEST_MULT
sweeps plateaued because grading never bound. Fix (GameSim-only
consumers; bulk/spatial/AdvGS untouched, PP_VOLUME_MODIFIER and
BACKGROUND_PENALTY_MULT structural pins kept): PP_SHOT_GATE_MULT
0.90->0.60, _GAMESIM_OZ_SHOT_GATE 0.270->0.285,
GAMESIM_LEVEL_ANCHOR 0.85->0.925. Arms measured (768g ea):
gate .65/anchor .93 shallow PP 20.9 but GPG 2.70/SOG 27.7;
OZ .30/gate .58/anchor .96 deep GPG 3.21/SOG 32.0/PP 21.6;
OZ .29/gate .59/anchor .92 deep 3.07/31.7/21.9/SV .906;
OZ .28/gate .61/anchor .93 deep 2.84/29.8/19.9/SV .908.
After (shipped constants, same deep protocol): GPG 2.943,
SOG 30.54 (sd 12.5), ATT 47.6, PP 20.5% (PPO 2.57, PPG 0.525,
1.76 PP SOG/opp, 11.6% conv/SOG), EVG 2.296, SHG 0.020,
ENG 0.059, SV .907, OT 21.5%, hits 18.9. Guard:
tests/test_gamesim_pp_sog_guard.py. OPEN residuals: SV .907
just above .900-.905 band; PPO 2.57 vs NHL/bulk ~2.85 so
PPG/tg 0.525 < NHL ~0.60 at NHL PP% (penalty-rate pin, other
lane); SOG sd 12.5 shape (mean parity only); season depth
24 team-games -- full 82-game ramp unmeasured on this path.

## Top-end / PPO / SV 2026-12-30 (local, unpushed)
Real-year Ross 93 vs harness 121 same seed/GPG: root was day-loop
dress composition collapse (19F/2D rosters, lone D pair renormalized
to ~100% episodes, D 33% pts/29.6% goals vs NHL 28/19), not star
weights. Bulk dress() now excludes on_waivers, emergency AHL recall
fills 12F/6D, converted surplus last resort; D shot locations
point-heavy / F slot-heavy (fixture D goals 24%, pts 31.7% at equal
ovr). Star divisor /16 unchanged pending two real years.
GameSim candE on PP/SOG patch: BACKGROUND_PENALTY_MULT .85->1.12,
GAMESIM_LEVEL_ANCHOR .925->.97, OZ gate .285->.279, PP gate
.60->.613. Projected on 768g base: GPG 2.97 SOG 29.6 PPO 2.84
PP 20.1 PPG .571 SV .9026 OT 22.5. Confirm 768g run owed.

Closed 2027-01-01: the shipped level anchor is `GAMESIM_LEVEL_ANCHOR =
0.93`, not the 0.97 projected above. Current tuning and its reasons are
kept in the comments of `scoring_balance.py`.
