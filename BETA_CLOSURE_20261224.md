# Native-ui beta closure — interim report (2026-12-24)

Numbers: see `NUMBERS_LEDGER.md` (metric/path/tree/n/distribution/
date; carried numbers labelled, not proof). No GitHub/public push.
Caleb-PC proof owed (smoothness/DPI/install/human battery).

## Closed this pass (measured in native)

- **Visualizer physics Qt**: `rink_geometry.py` +
  `visualizer_engine.py` ported verbatim (pure Python);
  `native_ui/widgets/visualizer_qt.py` adapter feeds real GameSim
  events, physics snapshot (formations/boards/net) preferred in
  Watch with raw-skate fallback named in status; GOAL/BIG-SAVE
  banner overlay + goal slow-mo hold, label cycle
  numbers/names/off, Auto pace, ✨ FX trails/bursts (opt-in),
  📷 screenshot export, EN strength pill. QA files copied
  (`qa_rink_geometry`, `qa_visualizer_engine`,
  `qa_visualizer_net_barrier`, `qa_visualizer_physics_formations`)
  — run in native since (engine 51/51, net-barrier 0 violations;
  formations 165/176, 11 fails = missing Tk `rink_renderer`
  screenshot checks only; see NUMBERS_LEDGER).
- **Scoring slider widgets**: shared `ScoringSlider` (70–140%,
  presets) in Settings (new-career default, persists — loader
  key-drop fixed) and Setup (league rule, stamped in
  `apply_startup_settings`).
- **Shop GUI**: Trade Block "Shop to All Clubs" → ranked validated
  offers → Accept Best / Accept Selected (2 clicks).
- **Presser/media**: handlers ported Tk→GameManager (native inbox
  was calling nonexistent methods and swallowing the failure);
  🤖 Auto-answer all (pre + post), skip, team talk, instruction;
  failures print instead of `pass`.
- **xG**: box-score xG + xG share from recorded
  `expected_goals_for`/grade counts; "—" when absent.
- **Staff editor**: 22 attributes, 1–20 spins, legacy >20 preserved.
- **Grayed menus**: pre-career menu items disabled with reason
  status-tip; enabled with career.
- **Installer/docs**: launcher chdir + crash-report hook, bats →
  native entry (were Tk/missing launcher), installer per-user +
  real version + native exe name, QUICKSTART / BETA_CHECKLIST /
  CRASH_REPORTING written.
- **Integration smoke**: `qa_beta_closure/qa_beta_closure.py`
  22/22 (69 screens, new/advance/save/load, all new surfaces).
- **Error hunt**: `qa_beta_closure/qa_error_hunt.py` — routes clean,
  refresh failures 0, safe_call contexts 0 after fixes. Fixed:
  standings Lane-C `t` branch crashes (division + grid showed one
  division), lines toolbar build-time crash, history champions
  None, manager board shim methods. Morale "dead buttons" =
  QButtonGroup false positive.
- **Hunter sim**: `qa_beta_closure/qa_hunter_sim.py` 7/7 —
  pipeline `daily_tick` wired (was zero production callers) via
  revolutionary hub in daily maintenance + `simulate_day` wrapper
  (blocker-parked days included; idempotent per date);
  revolutionary state + league history ensured; invariant checker
  on live advance (errors printed, result recorded); standings
  PP/PK/GAA/SV derived from recorded team_stats (was permanent 0.0
  from nonexistent team attrs); email drop loud + returns False;
  waiver exemption-unknown flagged + loud; contracts auto-negotiate
  salary staging restored on reject (leak). Salary reads already
  contract-first in roster/finances/contracts/trades/trade_block.

## Blocked / deferred (superseded — see sprint-2 addendum below)

The original blockers in this section (package/upload not done,
save/MP hunter sweep designed-not-applied, factor/OT/slider/leakage
deferred, career-data save warning) are **closed or superseded** by
the lane A/B/C addendum, the Lane 3 balance proof, the P0 balance
fix, and the sprint-2 addendum below. They are not current claims.
Current remaining gates are listed only in the sprint-2 addendum.

## Addendum — beta push lanes A/B/C + blocker fix (2026-12-24 late)
Native-ui sole source of truth (Caleb). Lane A UI/P0: Season Meeting CTk, bulk-advance blockers, dress card route, refresh leak, name index, nav traps, profile one-screen (no scroll 1280x800+1600x1000), dashboard polish/density — QA 69/69, Lane C 36/36, screenshots qa_beta_closure/shots_profile/ (16). Lane B save/MP: PDSS data-only saves, restricted legacy unpickle, fail-loud serializers, fingerprint v2, responder auth, rollback+warnings, token strip fail-closed — 45/45. Lane C sim: pipeline proven, revolutionary wired/superseded registry, salary property, standings derivation, waiver/email implemented, history, +/-/PIM, lightweight re-anchor 2.650 GPG/tm PP19.0 SV.9121 OT20.0 (n=240) — 34/34. Blocker: PlayerPotential plain-data serialization; beta closure 22/22 x3. Deferred at that point (mostly closed since — see sprint-2 addendum): 5x10y, factor n=384, OT paired, slider sweep, leakage sample, Caleb-PC DPI/smoothness/install/human battery, watch letterbox side panels, profile secondary tabs, deeper team-colour identity.

## Addendum — sprint 2 integration + package (2026-12-24 late)

All sprint lanes landed in native-ui (sole source; no GitHub push):
UI density/identity, S1 wizard/bundle, MP spectator + wiring,
balance P0 injury-recovery fix, soak bounds, 3-year playtest
complete, perf lane (CPU/day −32%, save bytes −36% on the 60-day
profile; season-2029 save −53% on re-save — PERF_LANE_20261224.md),
invariant 90-day census 0 errors (lane-reported).

Legacy Tk CI deleted (git-tracked, recoverable):
`.github/workflows/build.yml`, `.github/workflows/smoke.yml`,
`puck_dynasty.spec` (pickle-era). `build-native.yml` verified intact
(446 lines, builds `puck_dynasty_native.spec`).

### Integration QA battery, current tree (re-measured this pass)

compileall PASS; beta closure 22/22; Lane C UI 36/36 (70 screens);
density/identity 31/31; lane4 spectator/wizard/a11y 53/53 (full,
wizard included); wiring 12/12; invariant checker 27/27;
invariant cleanup ALL PASS (after fix below, ×3 runs); save trust
45/45; MP snapshot trust 52/52; sim wiring 34/34; injury recovery
10/10; perf regression ALL PASS; r18 bundle hygiene 6/6 (after
allowlist regeneration below). No pytest in the VM venv: injury/r18
run by direct test-function import (pytest import stubbed; r18 uses
no pytest API).

Regressions found and fixed this pass (class sweep included):
1. Salary-floor tiny-shortfall trap, main-loop form
   (`ai_team_management._enforce_salary_floor`): pre-pass demotion
   sheds only part of salary (buried AHL money still counts), so the
   recalculated shortfall could exceed every remaining FA ask and
   signing at ask left the club under the floor with an empty pool.
   Fix: overpay to close when the whole remaining pool at ask cannot
   cover the shortfall (20%-of-cap guard, same as upgrade loop);
   exact shortfall recalc after each signing; demotion ordering
   (worst ovr, cheapest salary, goalie-dress protection) applied in
   all three floor demotion paths. Invariant cleanup was 1 FAIL
   (77.58M vs 78M floor) before, ALL PASS after.
2. r18 allowlist drift: `multiplayer.snapshot` missing from
   `puck_dynasty_native.spec` _ENGINE_ALLOWLIST (new lane import) —
   regenerated/added, rerun 6/6. Also `GAME_VIEWER.py` had the sole
   unguarded module-level `from PIL import Image` (all other PIL
   imports are function-level/guarded) — guarded like ImageTk, with
   fallback-rink guard; Pillow remains in requirements-lock.

Package: `puck-dynasty-native-beta2-20261224.zip` (see ledger for
SHA256/file count/size; excludes archive/, qa_output/ bulk, saves/,
__pycache__, .git, logs, telemetry; includes docs, QA scripts, and
a small screenshot set).

### EHM pass/fail (sprint 2)

PASS (native-measured): core GM loop, 70 screens, density/identity,
wizard + bundle hygiene, MP spectator/wiring + snapshot trust,
save trust (PDSS + restricted legacy), shop/presser click economy,
physics visualizer determinism/boards/net, invariant census,
injury recovery in production form, perf/save-size slope.
FAIL/OPEN: event-engine (GameSim) full-season anchor (fresh level
3.14–3.32 GPG/tm vs 2.35–2.85 band; anchor deliberately not tuned
blind), 5×10y long-career proof incomplete, Caleb-PC
smoothness/DPI/install/human battery, salary-as-talent-information
design call, bracket-control playoff recovery tick.

### Remaining gates (honest, complete list)

- 5×10-year soaks: 9/50 seasons done — long-career health unproven.
- Event-engine season anchor decision from soak GPG/SV/Art Ross,
  with watched-game check (same engine).
- Caleb PC: install, DPI, visualizer smoothness, human battery.
- Salary-info design call: contracts priced off true overall make
  salary a public talent channel (partial r .51–.66); AI does not
  read it (proven), but repricing contract generation off perceived
  overall is a design decision, not a bug fix.
- Bracket-control playoff path (`playoff_system` direct sim) still
  does not tick injury recovery/suspension; scheduled-playoff-day
  path fixed in P0 lane.

## Addendum — beta3 integration + package (2026-12-24 late)

Since beta2, landed in native-ui (sole source; no GitHub push):
July-1 salary-floor softlock fix (loaded-career `free_agents`
property / `database_manager=None` crash swallowed by headless
auto-action — SOAK_CONTINUATION_20261224.md); prospects/AHL/
duplicate/cap/leaders/standings/ask-scaling S2 fixes (cap-40 +
expiry, global cross-pool dedupe, cap_over in compliance pass,
reg-only leaders/weighted SV, NHL-only standings history, asks
scale with cap); bracket playoff recovery tick; GameSim anchor
1.03→0.76 + shot-volume/PP constants (pooled 4×164g=656g:
GPG/tm 2.644, SOG 30.7, SV .917, PP 20.3%, OT 22.3% — all
bands PASS; watched 2×64g GPG 2.520 SV .923 PP 19.8);
lightweight league recenter (year 3–6 pooled GPG 2.399,
SV .9197, PP 20.8 — PASS); pool promotion merit/stranded-injury
fixes (dressed18 and AHL-injured recovery measured from soak
saves, NUMBERS_LEDGER).

### Integration QA battery, beta3 tree (re-measured this pass)

compileall PASS; beta closure 22/22 (70 screens; 151.1s wall
under 5 parallel soak processes on 1.5 shared CPU); Lane C UI
36/36; density/identity 31/31; lane4 spectator/wizard/a11y
53/53; wiring 12/12; invariant checker 27/27; invariant cleanup
ALL PASS; save trust 45/45; MP snapshot trust 52/52; sim wiring
34/34; injury recovery 10/10; playoff bracket recovery 6/6;
pool promotion 10/10 (direct-import harness needed a
monkeypatch stub — no pytest in venv; first harness attempt
failed on the missing fixture, rerun with stub 10/10, no code
change); lightweight recenter 5/5; s2 longrun 14/14
(FAILURES: none); perf regression ALL PASS (FAILURES: none);
r18 bundle hygiene 6/6 (no allowlist drift this cycle).
No S1/S2 regressions found; no code fixes needed this pass.

Package: `puck-dynasty-native-beta3-20261224.zip` (SHA256/file
count/size in delivery report — zip cannot contain its own
hash; excludes archive/, qa_output/, saves/, __pycache__, .git,
logs, telemetry, screenshot bulk).

### Remaining gates (reconciled, complete list)

- 5×10-year soaks: was 16/50 champion seasons when processes
  were killed by a restart (resume owed at that snapshot);
  since resumed (5 processes running again ~2026-12-25
  02:25 UTC) and at beta3 packaging 20/50 (101:4, 202:4,
  303:3, 404:6, 505:3). Long-career health unproven until
  50/50; running seeds still predate some S2/pool/recenter
  fixes (loaded code), so a fresh multi-year soak with current
  code is also owed to prove dressed-pool health holds.
- Art Ross concentration: GameSim leader pace ~160–168
  full-season equivalent at every anchor/iteration (band top
  160, NHL 110–135) — concentration, not level; shooter-choice
  weight is shared with AdvGS and finishing-gated by design,
  flattening is not a cheap local knob. Design/tuning call.
- Salary-info design call: contracts priced off true overall
  make salary a public talent channel (partial r .51–.66);
  AI proven not to read it. Repricing contract generation off
  perceived overall is a design decision, not a bug fix.
- Caleb PC: install, DPI, visualizer smoothness, human
  battery — none measured (headless VM only).
