# Puck Dynasty — Native-UI Merge Plan (Lane A, 2026-12-24)

**Target (only shell):** `~/workspace/HOCKEY-MANAGER-native-ui`, detached HEAD
`21f6fca` (native-ui line), PySide6, `puck_dynasty_native.py` →
`native_ui/main_window.py`, 72 screen modules in `native_ui/screens/`
(70 imported/registered + base/helpers), 91 files under `native_ui/`,
VERSION 0.26.43. **Source of fixes:** `~/workspace/HOCKEY-MANAGER-fix`
(Dec 23–24 work, VERSION 0.18.4, **not a git repo** — no history, backups
only in `qa_output/`). No code was edited for this plan; this file is the
only write. Nothing pushed.

Status key: **PORT** = copy/adapt engine code into native tree ·
**REIMPLEMENT** = rebuild surface in Qt (Tk/CTk code does not come over) ·
**ALREADY** = verified present in native · **SUPERSEDED/DROP** = do not
bring over, reason stated · **BLOCKED** = needs Caleb/Chris call or Caleb-PC
proof before it can close. "Evidence" = test/soak result recorded in the fix
tree docs (not re-run here); every PORT item must re-prove in native.

---

## 1. Divergence inventory (measured, md5 over all files excl. `.git`/`__pycache__`)

| | native | fix |
|---|---|---|
| total files | 1,135 | 1,218 |
| only in this tree | 783 | 866 |
| common paths | 352 (222 identical, **130 differ**) | |
| root `.py` | 231 | 630 |
| root `.py` common / differ / identical | 220 / **105** / 115 | |
| root `.py` only here | 11 | 410 |

Raw divergent paths = 1,779, but most is non-code bulk that must **not**
merge: native `archive/` 556 files (dead Oct snapshots, 7.2 MB) and fix
`qa_output/` 376 files / 346 MB (logs, saves `.hm` ×67, screenshots,
face_cache) are **DROP** both ways. The real merge surface:

- **105 differing root `.py`, 30,720 lines of churn** (diff native→fix).
  By fix-side type: 71 engine/logic, 26 CustomTkinter UI, 8 Tk UI.
  Largest: `main.py` +6,109/−788, `manager_career.py` 1,466,
  `simulation.py` 1,409, `trade_engine.py` 1,395, `roster_limits.py` 1,268,
  `save_load_system.py` 1,261, `checkpoint_manager.py` 1,213,
  `quick_sim.py` 1,200, `trade_deadline_manager.py` 1,162,
  `game_classes.py` 759, `media_engine.py` 751 (native larger),
  `auto_resolve.py` 736 (native larger), `trade_market.py` 670,
  `inbox_window.py` 567, `season_flow_ui.py` 519, `fantasy_draft.py` 515.
  ~55 files churn <100 lines (cheap, mostly constants/wiring).
  **Direction is not uniform:** fix is newer for Dec 23–24 systems, but
  native carries R-series refactors (e.g. R21 snapshot extraction) and
  larger `media_engine`/`auto_resolve`/`manager_career` — blind
  copy-over would regress native. Per-file 3-way judgement required;
  there is no common-ancestor commit available for the fix tree.
- **410 root `.py` only in fix:** 345 `qa_*.py` + 10 `playtest_*.py`
  (test assets — PORT selectively, §5) and **55 real modules** (§3).
- **11 root `.py` only in native:** `puck_dynasty_native.py` (launcher,
  keep), `game_manager.py`, `story_arcs.py`, `daily_news.py`,
  `draft_recap.py`, `buyout_math.py`, `mp_routes.py`,
  `advanced_stats_analytics.py`, `position_specific_attributes.py`,
  `r10_acceptance_probe.py`, `validate_release.py`. Note: fix tree
  **deleted** `advanced_stats_analytics.py` (fabricated placeholders) and
  `position_specific_attributes.py` (PlayerV2, dead/broken import) on
  Dec 23 with caller-grep proof — native still ships both: **DROP in
  native** after re-grep (native callers may differ).
- **130 differing common files** also include `multiplayer/`
  (`__init__`, `net_client`, `net_host`, `protocol`), `mp_adversarial/`
  (3), `docs/` (4 md), `playthrough_harness_A/dayloop.py`, spec/bat/yml.
- **Native-only assets:** `assets/` 84, `tests/` 29 (R3–R21 pytest suite —
  keep, it is the native regression gate), `qtstub/` 4.
- **Fix-only non-code:** 52 md reports (the Dec 23–24 record — PORT the
  load-bearing ones as docs, §5), `saves/` 33, `multiplayer/` extras.

**Headline:** this is not an 850-file merge; it is ~105 edited engine/UI
files + 55 new modules + selected QA, landing on a Qt shell that already
has screens for most surfaces. The Tk/CTk *surfaces* in fix are reference
only — native screens already exist; what ports is **behaviour + engine**.

## 2. Already in native (verified by grep/read — do not re-port)

- PySide6 shell, 72 screens incl. roster/lines/trades/trade_block/
  standings/stats/scouting/settings/setup/watch/replay/multiplayer.
- Right-click context menus (`native_ui/widgets/player_table.py:43`,
  `EntityContextMenu`), clickable names/standings surfaces exist.
- `personal_grade_ceiling` exists in native `mesh_system.py:2251`
  (but GameSim wiring = Dec 23 fix, verify — §4.1).
- `BASE_SAVE_TUNE` exists but **0.93 in native vs 1.01 calibrated in fix**
  — stale value, PORT the calibration, not the symbol.
- Legacy `scoring_level` Low/Med/High in native settings — this is the
  pre-slider state; fix migrates it (1.00/1.09/1.30). REIMPLEMENT as slider.
- Native `watch.py` (2,750 ln): real GameSim on a thread, QGraphicsView
  rink, PBP/chart/box modes, tactics whiteboard, camera. It is an
  **event-dot viewer, not the physics visualizer** — no boards/net CCD,
  no formations engine, no fixed-timestep interpolation. Superseded in
  part by §4.6; keep its Qt shell/whiteboard, replace the motion core.
- R-series tests (`tests/test_r3…r21`, trade dress-minimum, season-flow
  bypass) — ALREADY, extend rather than replace.

## 3. Fix-only modules (55) — classification

**PORT (pure engine, no Tk):** `hitting_model`, `potential_bands`,
`invariant_checker`, `revolutionary_systems` (hub), `trade_brain`,
`category_overall`, `development_uncertainty`, `league_memory`,
`adaptive_personalities`, `player_agency`, `cap_ecosystem`,
`commissioner_era`, `expansion_live`, `assistant_gm_explain`,
`pipeline_world`, `pipeline_live`, `pipeline_leagues`,
`league_rule_sheets`, `league_structure_validator`, `history_engine`,
`save_repair`, `crash_report`, `rink_geometry`, `visualizer_engine`,
`shots_screens`→(data only), `shot_unified_targets`, `scenario_narrative`,
`world_event_scheduler`, `people_systems`, `bulk_ai_club`,
`commentary_micro_events`, `async_mp_league`, `async_trade_assets`,
`league_structure_validator`, `simple_schedule_data`.
**REIMPLEMENT in Qt (Tk/CTk surface, engine logic extracted):**
`rink_visualizer` (4,380 ln Tk → Qt renderer over `visualizer_engine`),
`rink_renderer` (Tk canvas → QGraphicsScene), `ctk_manager_hub`,
`ctk_tactics`, `ctk_trade_block`, `ctk_parity_common` (RowList lesson →
Qt model/view, §4.9), `async_mp_ui`, `expansion_wizard`,
`pipeline_leagues_window`, `press_conference_page`.
**SUPERSEDED/DROP:** `launcher`, `launch_game`, `simple_launcher`,
`splash_launcher`, `enhanced_launcher` (native has its own launcher;
port only behaviours: chdir-to-app-dir, crash-report-on-failure,
join-secret passing), `ehm_simulation_engine` + `enhanced_player_system`
(zero-reference in fix tree, deliberately left — DROP, EHM lessons live
in `potential_bands`/`history_engine`), `ehm_world` (check callers;
likely DROP), `schedule_engine`, `simple_schedule_interfaces`
(zero-ref candidates named Dec 23), `expansion_wizard` Tk form
(REIMPLEMENT above, drop file), `commissioner.py`-era duplicates if any.
**BLOCKED:** none of the modules themselves; their *design calls* are §7.

## 4. Dec 23–24 inventory — every item, no silent drops

### 4.1 Beta blockers (Dec 23, `BETA_BLOCKER_FIXES.md` pass 1)
| Item | Status | Evidence in fix tree |
|---|---|---|
| Scoring/GPG retune, personal clamp final step | PORT (`simulation`, `scoring_balance`, `mesh_system`) | 2.445→2.539 GPG/tm, SOG 22.8→29.2, 256g |
| E4 floor wired (`personal_grade_ceiling` called) | PORT-verify (symbol ALREADY) | wired + cohort QA |
| Franchise pricing wired into trade AI/market/block | PORT (`trade_engine`, `trade_market`) | cornerstone 8080-for-3600 accept→reject |
| Bust-proof prospects removed (variance, goalie +2yr, caps) | PORT (`prospect_development`, `player_generator`) | A+ bad-org ≥85: 78%→44%, n=150/cell |
| Fan/board narratives routed to team inbox | PORT (`fan_narratives`, `fan_sentiment`) | 0 delivered → delivered, qa 10/10 |
| Coach scale 1–100→1–20 normalization | PORT (`manager_career` etc.) | efficacy 1.100 const → 0.72–0.996 |
| AdvGS rotation = shared deployment weights | PORT (`quick_sim`) | F1 15.3 vs F4 11.9 TOI |
| Block path reads `defensive_positioning()` | PORT | 17.1% vs 23.4% blocked, 4,000 rolls |
| Positioning split in live DB generation | PORT (`player_generator`) | 0/180 → 5,168/5,168 skaters |
| Treeview wheel routing | SUPERSEDED (Qt scroll native) | qa_scroll_wheel 26/26 (Tk only) |
| Fabricated PP%/PK% removed; shootout parity; quick-sim creativity scale; Bucket-5 sentiment | PORT | in pass-1 sweep, qa suites green |

### 4.2 Parity ports (issue #1 + surpass)
Season Flow + auto-advance resurrection, grayed conditional menus with
reason dates, Lines cancel/revert + reset confirm + live overview,
inbox free-text search, xG on box score, staff attribute editing (22
attrs), scout-hire duplicate retired (paid market only), faithful
training effects, cancellable round sim — all **REIMPLEMENT/verify in
Qt screens** (native has season_flow/lines/inbox/staff screens; audit
each behaviour, port the missing ones; engine hooks PORT).
Already-wired-in-fix items (weekly training, private chats, IR/LTIR
menu, scouting profiles, Auto Best, staff detail) — verify native
equivalents, ALREADY only where proven. Evidence: qa_auto_advance
41/41, qa_menu_reorg 24/24, Xvfb UI 42/42+14/14; **no live GUI proof —
BLOCKED on Caleb PC** for visual confirmation in either shell.

### 4.3 Scoring slider (Dec 23 pass 2)
70–140%, presets 85/100/115/130, league-rule semantics
(`league.scoring_rate` authoritative, saved, MP STATE_SYNC host-governs,
settings = new-game default, legacy dropdown migration, old saves
default 100%), applied exactly once per engine post-clamp (GameSim,
AdvGS/quick, lightweight, AHL; empty-net excluded). **PORT engine +
REIMPLEMENT Qt controls** (Settings, setup wizard; native settings
currently has legacy `scoring_level`). Native has **zero**
`scoring_rate` references — nothing is already done. Evidence:
qa_scoring_slider 26/26; calibration 70%→2.188 … 100%→2.645 pooled
384g … 140%→3.367 GPG/tm, SOG flat. `BASE_SAVE_TUNE` 0.95→1.01 (native
still 0.93 — recalibrate after port, do not copy blindly if native
engine constants differ).

### 4.4 Recent-iteration audit fixes (Dec 23 pass 2)
Inbox decision handlers success-only/no MP fallthrough; MP buyout
"Keep" no-op; inbox badge counts; fantasy-draft pause manager-owned;
fantasy right-click real app + tier-only popup + real scout JPA; exit
teardown socket timeouts; MP host port validation; **rejoin-token leak
stripped from client snapshots**; team-claim validation; responder
authorization; repeatable-action cooldowns; snapshot worker callback
composition; **team record/identity serialization**; player-ID counter
reseed; atomic manual saves; partial-restore = failure; checkpoint
manifest honesty; training registry leak on load; awards NHL-only
pools + stable Vezina seed; scale sweep (ScoutingReport, opposition
report, staff tiers, morale, staff negotiation, Season Flow dead
checkboxes). All **PORT** (engine/MP/save layer; UI-error surfacing
REIMPLEMENT in Qt). Evidence: qa_recent_audit_ui 65/65, qa_save_audit
50/50, qa_mp_audit 18/18, qa_scale_audit 39/39, qa_main_audit 16/16,
test_multiplayer_phase1 16/16, qa_awards_race 20/20.

### 4.5 Ranked 1–10 landed (Dec 23 pass 3) + Slice C (pass 4)
1. Offseason programs + season goals WIRED (daily tick, season-end
   eval, MP actions, serializer whitelist) — PORT + Qt menu entries;
   qa_offseason_goals_awards 59/59. Native has both screens already.
2. Snapshot trust: data-only envelope, HMAC join secret, legacy pickle
   opt-in only — PORT (`multiplayer/*` diffs + main hooks);
   qa_mp_snapshot_trust 50/50. **Qt join-secret UX still missing in fix
   too (env-only) — REIMPLEMENT properly in native, don't copy the gap.**
3. AdvGS level parity 2.641 vs GameSim 2.672 — PORT; shape gaps remain
   (attempts/blocks/PPO/OT) — carry as known gap, §7.
4. SP checkpoints (+ async capture/write split, Slice C) — PORT
   (`checkpoint_manager` +1,127/−86); qa_sp_checkpoints 53/53.
5. Award integrity (pure Ross/Rocket, idempotent bump, post-Cup
   Smythe, stored ceremony winner) — PORT; qa_item8_stars 24/24.
6. Dead code cut — DROP in native per §1 (2 modules), keep
   `tactics_window` lesson (live via ctk_tactics in fix; native tactics
   screen is the surface), `windows.ScoutingView` QA-only — DROP.
7. Fatigue unification, consistency wiring, D11 `shot_fate` live —
   PORT; qa_advgs_parity 31/31.
8. Replay scrubber (presentation-only), phase-yielding cancellable day
   advance (+ per-game checkpoints, MP host park/resume, Slice C),
   CTk Hub/Tactics/Trade Block — scrubber/cancel **REIMPLEMENT in Qt**
   (native replay screen exists; day-cancel needs native advance-loop
   audit), CTk screens SUPERSEDED by native screens (behaviour audit
   only). qa_replay_scrubber 23/23, qa_day_cancel 56/56.
9. Perf: serialize-once, coalescing, encode-once, awards cache
   12→3.6 ms — PORT.
10. Docs/backfill — PORT docs (§5); 0.10/0.11 changelog gap stays named.
Slice C balance: score-state **volume** mult (not conversion), PP
entry/setup fix, penalty-rate rebalance → GameSim 2.637 GPG, PP 14.4%,
OT 19.5%; AdvGS 2.691/16.8%/21.9%; B-goalie viability 3%→18% ≥80 good
org. PORT (`scoring_balance.score_state_volume_mult` — 0 refs in
native). qa_slice_c_systems 31/31.

### 4.6 Visualizer: boards / net / formations / smoothness
Fix stack: `rink_geometry` (200×85 NHL, corner origin) +
`visualizer_engine` (5,013 ln deterministic frames, formations,
`clamp_boards`, swept net CCD, puck z-height) + `rink_renderer` +
`rink_visualizer` (4,380 ln Tk window: score bug, win-prob/momentum,
PBP feed, Three Stars, shot trails/map, skate marks, hit bursts, goal
slow-mo replay, scrubber, Next Big Moment, speeds/Auto) +
smoothness layer (fixed-timestep accumulator, interpolation, dt clamp,
quality governor, frame percentiles; qa_visualizer_smooth).
**PORT `rink_geometry` + `visualizer_engine` as-is (pure Python);
REIMPLEMENT renderer/window in Qt** (QGraphicsScene, pooled items —
native watch.py already has scene/whiteboard/camera scaffolding to
reuse). Tk `rink_renderer`/`rink_visualizer` = reference spec, DROP
files. Legacy `pbp_visual_sim` fallback + env/settings toggle: keep
concept, Qt equivalent. MP spectator presentation-only replay: PORT
rule (never sim a different game locally; no host PBP transport exists
— named gap). Evidence: qa_rink_visualizer 60/60 Xvfb, perf avg
0.42 ms/tick p95 0.57 (synthetic), real GameSim 0.94 ms/tick;
qa_rink_geometry 273, qa_visualizer_engine 51/51,
qa_visualizer_physics_formations 176/176 (boards margin, formation
slots ≥1.9 ft), qa_visualizer_net_barrier 600 shots/32 checks/0
violations. **BLOCKED: Caleb-PC 60 Hz smoothness/DPI proof** — headless
p95 3.45 ms / jerk numbers do not prove on-screen smoothness; this was
Caleb's explicit immersion bar (EHM-smooth or better, hard boards, net
fixed barrier, no puck jumping).

### 4.7 Hitting / body physics (revolutionary #1)
`hitting_model`: attributes ~80–85%, size bounded ×0.90–1.15, log mass;
99-rated 6'5"/300 = 106.6 > 5'9"/185 = 95.6; small elite ≫ big
mediocre; excess mass taxes skating/stamina/agility/injury, never
hitting. Wired GameSim/mesh/quick/visualizer knockdown/player card.
**PORT + Qt player-card display.** Native: 0 refs. Evidence:
qa_hitting_model PASS; league calibration neutral (big-hit 13.6→13.7%).

### 4.8 Revolutionary 2–12 (`REVOLUTIONARY_FEATURES.md`)
All state on `league.revolutionary_state` (0 refs in native — save
migration required, old saves default empty):
2. Trade brain (personalities, wanted/dump, ratio bands, grudges) PORT, qa 71/71.
3. Category overall/archetypes/role fit PORT + Qt card.
4. Development uncertainty (scout belief vs truth, bust/late-bloomer,
   rushing harm) PORT, Monte Carlo QA pass.
5. League memory/rivalries PORT, qa 61/61.
6. Adaptive GM/coach postures + series adaptation PORT.
7. Player agency (NTC/NMC, agents, holdouts) PORT, qa 68/68.
8. Pipeline world+live (routes/minutes/rights clocks CHL 4/3/2y,
   NCAA/Europe 4y, June-1 expiry, AI farm moves, human inbox-only)
   PORT engine + Qt digest; gap: external leagues statistical only,
   unowned prospects unticked. qa_pipeline_live.
9. Cap ecosystem (retention 3×50%, buyouts, LTIR, offer sheets,
   arbitration, era cap growth) PORT, qa 97/97.
10. Commissioner/era + `expansion_live` (protection schemes, expansion
    draft, 33/34-club schedule regen 84/team, relocation) PORT +
    REIMPLEMENT wizard in Qt GM Options; qa 96/96 + 82/82.
11. Explainable Assistant GM PORT + Qt panel, qa 63/63.
12. Async MP (signed PDSS envelopes, host inbox, consent queue,
    first-valid-wins, deadline auto-resolve/AI caretaker, full asset
    sheet incl. pick protection + retained salary, waiver claims,
    per-GM privacy) PORT engine/`multiplayer/async_bridge` +
    REIMPLEMENT Qt window; qa 63/63 + 70/70.
Hub `revolutionary_systems.py` + Manager Hub League tab: PORT hub,
REIMPLEMENT tab in native manager screen.

### 4.9 EHM lessons / potential / history
`potential_bands`: EHM-style bands + weighted roll (prime-growth
performance weights it; strong vs weak prime +5.1 peak skater / +7.5
goalie, variance remains, scout belief no sealed leak) — PORT
(0 refs native). `history_engine` (records/progression, landmarks,
retired numbers, award histories, milestone ladder, era data-packs,
backfill) + `save_repair` — PORT; qa_ehm_history 88/88. Event-grain
commentary, league validator, rule sheets, world scheduler 70/70,
recurring injury, scout-gated roles, staff/board/media 59/59 — PORT.
Original implementation only; no EHM text/assets/values (keep it so).

### 4.10 Playtest / red flags / friction (Dec 24)
Deep 3y playtest complete (1,010 days, no unrecovered crash; 5,017
clicks, fun 13 vs frustration 55 — friction is the product problem).
Fixes to PORT: all-paths scoring 2.57–2.64 GPG (384g/path), presser
user-first (Auto 1,121→0 clicks), trade-market CPU 0.166 s/day, dress
cascade, filler-trade exclusion, memory bounds (DETAIL_KEEP 512→64,
CPU-game detail drop), hash determinism, goalie return/unit, AI bulk
user club, season reset, popup/resume/salary-floor hangs, compliance
rosters 20–23, hits 20.4/23.7, Art Ross 129/121→fixed range, cap
save/load, signings/ELC/offer/buyout, user OTL, injury recovery
(injured/team ~11→2.58), NTC pre-accept. Evidence: re-soaks 11 seasons
/5 seeds (not 5×10y — honest), verification soak Toronto 86/94 pts.
**Followup pass (Dec 24, `FOLLOWUP_20261224.md`) — PORT all:**
frozen-lineup root fix (`resolve_game_lineup` in GameSim +
`roster_limits.scrub_team_lineup` — 0 refs native; stale probe
1/1/1→0/0/0), invariant-checker flatten fix, double compliance pass +
`trim_spc_to_limit`, hits double-population (37.0→22.99/tg), shot
volume/conversion (`GAMESIM_LEVEL_ANCHOR` 1.27→1.03, tick 6–16s),
goalie gradient compression (`GOALIE_PARITY_K` shared; native has the
symbol in mesh only — verify GameSim side), home edge 1.020/0.985,
clutch 0.08→0.35. Full seed-707 season: cap/spc/roster invariants →0,
SV% .9134, hits 23.25; **still failing: standings spread 140/38,
Art Ross 108/68G, GPG 2.715** (§7, do not claim closed).
**Sprint 2 (long-run/data) — PORT:** champion-repeat root (stale
bracket cleared at rollover + load migration), AHL bloat caps (28 AI /
34 human / FA 1,200 / undrafted 160; synthetic 10y AHL 608→896),
save schema 3 + integrity sha256 + pool-exact FA + corruption fuzz,
invariant AHL/prospect/FA/stale-bracket checks. qa_sprint2_longrun
76, qa_ahl_league 56/56, qa_save_audit 50/50. Named gap: pickle load
of untrusted `.hm` still code execution.
**Sprint 3 (friction/UI/release):** Trade Block BadAlloc root
(2,019 widgets/2.95s → Treeview 6 widgets/0.06s) — SUPERSEDED as code
(Qt model/view is the native answer), PORT the lesson + click-economy
(no rebuild on select/right-click, patch cells in place); modal
clamp/DPI matrix — REIMPLEMENT verify in Qt dialogs; names/standings/
right-click/back matrix — verify native (partly ALREADY, §2);
installer.nsi fixes, bats, crash_report, spec bundle list,
QUICKSTART/BETA_CHECKLIST/CRASH_REPORTING — PORT adapted to native
entry point. qa_sprint3_ui 30/30 Xvfb. **BLOCKED: clean Windows VM
install + Caleb PC DPI/Trade Block proof.**

### 4.11 Improvements pass: OT / shop / salary / UI (Dec 24)
- OT parity FAIL→PASS (gap 12.5pp→2.3pp; AdvGS 22.8% n900, GameSim
  20.5% n600) — PORT (rides on §4.5 Slice C + followup; re-measure
  after merge, OT still low-ish in full soak 17.6%).
- Shop-player 188 clicks → 2 (compare-all + Accept Best) —
  REIMPLEMENT in Qt trades/trade_block (native trade_block mentions
  shop; Accept Best not present); live click proof owed.
- Salary leakage residual −.43→−.015, value invariant salary sweep —
  PORT (`trade_engine` valuation); scout leakage banded by JPA
  (r .547–.947) — PORT + audit protocol.
- GUI matrix: new/advance/save/load/phase live, standings/name/
  right-click/back mostly pass; blocker modal, back nav, load
  clipping, profile crash, dead links fixed — verify each in Qt,
  REIMPLEMENT missing; load pool 2,729→2,428 still open in fix.
- Factor parity: 10/14 green n384; weak-goalie gap 1.25→0.50 (light
  floor curve), talent/toxic/rush red at n64 — PORT fixes, **BLOCKED**
  on n384 rerun for closure.
- Full-vs-quick divergence fixes (deployment 36/29/20/15, retention,
  scrub) — PORT; full-season re-soak still owed (GPG 2.814/ArtRoss
  150/memory 1,446 MB was the pre-fix full path).

## 5. QA + docs to bring over
PORT the load-bearing QA as native regression (adapt imports/paths;
Tk/Xvfb UI suites → Qt offscreen equivalents or DROP with reason):
scoring slider/balance, advgs parity, slice-C, bust cohort, save/mp/
scale/main/recent audits, snapshot trust, sp checkpoints, day cancel,
replay scrubber, offseason/goals/awards, hitting, revolutionary
subsystem QAs (71+61+68+97+96+63+63+70), pipeline live, expansion
live, ehm history, rink geometry/engine/physics-formations/net-barrier/
smooth, sprint2 longrun, sprint3 UI (Qt version), invariant checker,
soak balance, factor/OT parity, friction fixes, gui clickthrough
(Qt). DROP: 346 MB `qa_output`, screenshots, saves, one-off probes
already superseded. PORT docs: BETA_BLOCKER_FIXES, PARITY_MATRIX,
REVOLUTIONARY_FEATURES, PLAYTEST_FINAL_REPORT, FOLLOWUP_20261224,
IMPROVEMENTS/REDFLAGS 20261224, SPRINT2/3, LEAD_AUDIT, CHANGELOG
entries, QUICKSTART/BETA_CHECKLIST/CRASH_REPORTING (adapted). Native
`tests/` R-suite stays the gate; new QA lands beside it, not instead.

## 6. Sequence (each step: port → native tests + named QA → soak gate)

0. **Freeze + safety:** branch native-ui, snapshot fix tree read-only;
   record per-file direction for the 105 diffs (fix-newer / native-newer
   / both) before touching anything. No GitHub push (not authorized).
1. **Save/data trust first** (everything else rides on it):
   save schema 3 + integrity + pool-exact + atomic saves + identity
   serialization + ID reseed + checkpoint async + `save_repair` +
   `history_engine` hooks. Gate: qa_save_audit, sprint2 fuzz,
   old-save load (native + fix saves), R-suite green.
2. **Engine balance core:** scoring slider + calibration constants +
   Slice C + followup (lineup scrub, compliance×2, hits, anchor,
   goalie gradient, home/clutch) + beta blockers §4.1 + fatigue/
   consistency/shot_fate + AdvGS parity. Gate: 256–384g/path
   GPG 2.55–2.70, SOG ~29–30, SV% .905–.915, hits 20–24, OT/PP
   reported, slider sweep 70–140.
3. **League health:** invariant_checker + sprint2 caps/bracket +
   roster_limits scrub wiring. Gate: 1 full season daily invariants,
   cap/spc/roster errors 0, AHL ≤34, champion distinct.
4. **Systems modules:** revolutionary 1–11 + potential_bands +
   hitting + pipeline + expansion + cap/commissioner (hub state +
   save migration). Gate: subsystem QAs in native, old save loads
   with empty revolutionary_state.
5. **Trade/valuation:** franchise pricing, trade brain, salary-leakage
   fix, shop-player engine. Gate: qa_cap_trade, rfa value, salary
   sweep residual ~0.
6. **MP:** protocol/net diffs, snapshot trust + join-secret Qt UX,
   async MP engine, token stripping, cooldowns, host park/resume.
   Gate: qa_mp_* + 2-peer disconnect/reconnect/old-version test.
7. **Qt surfaces:** slider controls, season-flow/grayed menus/lines
   revert/inbox search/xG box score/staff edit, shop-player Accept
   Best, replay scrubber, day-cancel, modal/DPI matrix, names/
   standings/right-click/back audit across all 72 screens.
   Gate: Qt clickthrough matrix 100%, no dead links.
8. **Visualizer:** port geometry+engine, Qt renderer over watch.py
   shell, boards/net/formations/smoothness QA headless, then
   **Caleb PC proof** (60 Hz, DPI, cold seek). Gate: net-barrier 0
   violations, formations 176, frame p95 <16.7 ms headless + Caleb
   sign-off. Do not declare smoothness from Xvfb numbers.
9. **Long-run + release:** overnight 5×10y (champion entropy, AHL/FA
   bounds, RSS/day-cost flat, factor n384), installer/spec/crash/
   quickstart for native entry, clean-VM install. Gate: LEAD_AUDIT
   sprint gates 1–3.

## 7. Risks + open design calls (BLOCKED items, explicit)

- **No common ancestor / fix tree not git:** 105 files diverged both
  ways (native R-refactors vs fix Dec 23–24). Mitigation: step 0
  direction table; never wholesale-copy `main.py` (fix +6,109 lines is
  Tk GUI + wiring; native main is a different shell — extract hooks).
- **Save compat:** revolutionary_state, scoring_rate, schema 3,
  bracket season_year, identity fields — old native saves must load
  with defaults; pickle trust gap remains (restricted unpickler = 
  design call, breaks compat if rushed).
- **Balance re-opening:** native constants differ (BASE_SAVE_TUNE
  0.93); ported calibrations must re-measure in native, not assume
  fix-tree numbers. Known-unclosed in fix itself: standings spread
  140/38, Art Ross 108, GPG 2.715 full-path, OT 17.6%, PP ~11–14%
  vs NHL ~20, attempts 44.8 vs ~57, AdvGS shape gaps.
- **Design calls for Caleb/Chris:** PP% target, bust harshness,
  B-goalie viability (improved, confirm), OT rate, envelope
  permeability (slider is the explicit override), NHL-path potential
  movement display-only, scoring default, pickle-save trust,
  release/GitHub/beta path. Packet with distributions, not averages.
- **Proof debt:** Caleb PC visual/DPI/Trade Block/smoothness, clean
  Windows install, 5×10y soaks (~6 CPU-h), factor n384, full-season
  re-soak. Headless ≠ PC; simulations are a floor.
- **Scope:** freeze new features until gates clean (LEAD_AUDIT cut
  list: new leagues/eras, 3D/camera, more revolutionary modules,
  public release, monetization, mobile).

## 8. EHM baseline — deficiencies / next / solutions

Baseline rule (Caleb): visualizer almost identical to EHM's, just
better, as smooth or smoother; if Puck Dynasty is not at least as good
as EHM it needs work. Honest current state vs that bar:

| Deficiency vs EHM | Next step | Solution in hand |
|---|---|---|
| Visualizer legibility/smoothness unproven on real PC; native watch is event-dots, not physics | §6 step 8 + Caleb 60 Hz check | Fix-tree engine (boards/net/formations/CCD) ported to Qt; frame budget p95 0.57 ms headless |
| Long-career league health (AHL/draft bloat, champion repeat) — EHM careers run decades | 5×10y overnight gate | Sprint-2 caps + bracket fix + invariants (§4.10) |
| Sim-path divergence (full vs quick GPG/ArtRoss/memory) | Full-season re-soak, one balance authority | Followup lineup/compliance/anchor fixes (§4.10) |
| Friction: 5,017 clicks/3y, fun 13 vs frustration 55 | Click-economy persona rerun, −40% clicks/season | Presser Auto, shop-player 188→2, RowList lesson, auto-recall direction |
| Database/content depth: generated players, statistical pipeline leagues, no DB editor | DB editor/validator, name/identity pass, rights clocks (have clocks) | Era data-packs + history_engine (§4.9); editor = new work, post-gate |
| Scout/AI information design (leakage, salary signal) | JPA-band audit protocol pass | Banded leakage + salary residual −.015 (§4.11) |
| Save trust (pickle) vs EHM-grade save reliability | Restricted unpickler / JSON envelope decision | Schema 3 + integrity + fuzz now (§4.10) |
| Release/installer/docs sprawl (29 md, unsigned, unproven clean install) | Clean-VM gate, single quickstart | Sprint-3 installer/crash/quickstart (§4.10) |
| Accessibility (keyboard/screen-reader/font scaling unknown) | Keyboard-only core-loop audit | Visualizer colourblind/contrast/reduced-motion exist; UI audit owed |
| Architecture: dual engines, dual UI lines, 350 ad-hoc QA | Engine contract doc, CI smoke <10 min | This merge = one shell (Qt), one balance authority; QA consolidation §5 |

**Bottom line:** breadth already exceeds EHM in places (visualizer
physics, trade brain, hitting model, scoring slider, async MP);
depth/trust is the gap — parity, stability, friction, proof. The
merge above is how the Dec 23–24 depth work lands on the native shell
without losing either line. No item in §§3–4 is dropped silently:
anything not PORT/REIMPLEMENT is named SUPERSEDED/DROP with reason or
BLOCKED with the decision/proof it waits on.
