# Beta11 closure — 2026-12-26 (VERSION 0.26.51)

Caleb's direction this cycle: "Go ahead dont worry about my calls"
(taste calls delegated to lead dev), "Dont be hiding mistakes or
anything", "Take out the negatives but use the positive parts of it"
(agent-ensemble workflow). Operating note: BETA11_OPERATING_NOTE.md.
Twelve lanes A–L ran in parallel with claimed scopes; this doc is the
integration record. Every lane report is in `qa_beta11_lane*/REPORT.md`
and ships in the package. Nothing below is dressed up: fails are
labelled FAIL, unproven is OPEN, and the only remaining gate that
matters is Caleb's PC + his judgment of the new watch footage
(`~/workspace/pd-footage/puck-dynasty-beta11-footage.mp4`, outside the
zip).

## Taste calls made for Caleb (all reversible)

1. **Salary priced off perceived value, not truth** (lane A).
   Asks = public scout belief (JPA 9) shrunk 0.85 toward 75, plus
   bounded public-performance adjustment (±2.5 ovr), plus seeded
   agent noise (σ=3.5 ovr, stable within an age-year). Rationale:
   salary was a side channel for sealed talent (partial r 0.713,
   residual quartile spread 8.81 ovr). After: partial r 0.394,
   spread 4.56, perceived~true R² 0.52 (target band 0.50–0.70).
   Cost, stated plainly: top-end asks compress (mean roster ask
   $5.43M→$4.88M). Revert: constants `MARKET_*` in
   salary_cap_system.py, or restore `qa_beta11_laneA/before/`.
2. **Bounded salary prior in AI valuation** (lane A): ≤15% weight,
   decaying with scout viewings and games played, zero for own
   players, salary-implied overall clamped to belief ±12 (max move
   1.8 ovr). Rationale: salary now mostly encodes public belief, so
   it is a legitimate market signal — capped so legacy
   generation-priced deals can't leak much. Revert: same constants.
3. **Ironman bounded durability trait** (lane A): proneness ×
   durability victim weight in the shared injury roll, product floor
   ≈0.19 (most durable still gets hurt, ~5× less than average);
   severity/concussion/career-ending untouched; injury counts held
   by construction. Proneness alignment fixed (generated 5–50 range
   now actually spans). Dress coach-swap threshold 4→2 ovr.
   Result: full-84 players/team 1.89→2.13 in the offline model
   (~2.2–2.4 expected in soak). **NHL 4–7 NOT reached** — the
   remaining lever is load-management dress behaviour in quick_sim,
   not done. Revert: `IRONMAN_*` in injury_data.py.
4. **Roster source: ship fictional, NHL-shaped bands** (lane C,
   options A+E from ROSTER_SOURCE_OPTIONS.md). No licensed data.
   Veteran tail exists (35+ = 34–42, was 0), handedness fixed
   (skater L% 59.8–60.6, was inverted 32.7–36.6), 9–12 roster
   shapes, contract aging (~25–30% in a contract year), CSV
   playable template with 12 AHL + 5 prospects per club + 64-man FA
   pool. Median OVR +1–2 and median payroll ~$95M vs ~$99M are
   knock-ons a fresh soak still owes (see Open).
5. **Watch presentation rate 6.0 game-s/wall-s at 1×** (lane G,
   full game ~10 min, Auto 1.7×). Unconfirmed taste call — Caleb
   judges from footage/PC.
6. **Season Wrapped** (lane L, Caleb's request): 14 cards, season-end
   prompt, PNG export, Almanac replay, snapshot persisted at build
   time so rollover can't wipe it.

## Tester defects (TESTER_REPORT_20261226.md) — status

| # | Defect | Status |
|---|---|---|
| 1 | Watch slideshow / freezes 2.4–4.7s | **Improved, target NOT met under VM load** (lanes G+I): root causes fixed (508ms GUI-thread snapshot, 2.5s highlight holds, parked positions, three clocks). Footage: unique rink frames 200/600→457/600, longest identical run 49→3 frames. But freezedetect still flags 0.5–3.4s chunks under shared-VM load; ≥10fps visible update NOT demonstrated here. Caleb's PC is the real test. |
| 2 | Three clocks lie | Fixed + regression-tested (lane I): one presented-state truth; scorebug/banner/LATEST agree in footage. |
| 3 | Tokens unreadable/overlap, puck detached | Mostly fixed (I): numbers legible, carrier ring + puck attached ≤3.1ft, goalie in crease. Overlap remains: min-pair < token diameter in 67.6% of frames (separation floor 3.9ft < 5.2ft diameter by design) — needs a real answer. |
| 4 | Formations cluster, rink 55%×35% | Rink now ~73%×50% (camera-fit bug), on-ice panel live. Formation shape improved, not EHM: clusters at puck, boards-parked line-change traffic 1.40% of skater-frames. |
| 5 | New career ~80s static, ~10s black launch | Splash first (1.8s in footage), staged progress, initial save; jersey-number waste 32.7s→0.30s isolated (23×). Career generation itself still ~a minute-plus; save encode 31–49s under load adds to it. |
| 6 | Dual navigation | Single nav labels/menus (lane J, tested). |
| 7 | Hub dead space, blockers buried | ACTION NEEDED above Continue banner, denser hub (J). Panels below row 1 still scroll at 800px height. |
| 8 | Roster: MOR all 70, exact POT, oversized cards | Density/fog fixed (K); morale seed spread fixed at integration (below). |
| 9 | Lines: empty bottom, slot codes leak | Human labels, chemistry/TOI projection labelled as projection (K). Actual season TOI not persisted by engines — open. |
| 10 | Scouting: giant empty boxes, exact OVR | Fog ranges/bands, dense DB/staff tabs (K). Scout belief centre biased for prospects — open, sim scope. |
| 11 | Trades screen bad, propose clipped, wrong-team label | Redesigned (H): columns, sort, records/needs, value bars, propose visible at 1024/1280/1600, full-name retention label. Pick tables cramped at 1280×800 (~1.5 rows). |
| 12 | Schedule screen bad | Redesigned (H): records/form/rest, filters, opens at today, OTL fixed. |
| 13 | Load Game "No saves found" | Root-caused (J): saves anchored to app folder not cwd; discovery de-cluttered; initial save + save-on-close; save→restart→load verified in fresh process from hostile cwd. |
| 14 | Watch controls clutter | One controls row, side panels 216→164px (I). Panels still ~60% empty below on-ice unit. |
| 15 | Setup screen empty right half | 32-team grid + preview (J). |

Plus Caleb's own: choppy sim (above), trade/schedule UI (11/12).

## Integration fixes (this pass)

- **Morale seed spread** (lane K flag): `Player.morale` was flat 70.
  Now seeded in `__post_init__` from an identity hash (mean 70,
  sd ~11, clamp 35–95). Hash, not `random.gauss`: the gauss version
  consumed the global RNG and shifted seeded generation streams
  (test_r3_quality_dial min 89 vs 90 in the battery) — caught,
  replaced, r3 back to 6/6. Smoke roster morale: min 43, max 92,
  19 distinct. Note: `happiness` is still flat 70 — same pattern,
  not flagged by a lane, left for a future pass rather than
  silently widening scope.
- **Draft recap production caller** (lane L flag):
  `draft_recap.build_entry_draft_recap` had zero production callers,
  so Season Wrapped's draft card always read "No draft on file".
  Wired into `draft_night.persist_draft_grades` — the single funnel
  every finalize path uses (headless conductor, war-room resume,
  legacy war room) — and `draft_recap_history` now persists through
  save/load (it never did). Tested in
  `tests/test_beta11_integration.py`.
- **Generation-stock salaries: NOT repriced — documented open.**
  Lane A's perceived pricing covers every new ask, but day-one
  generation contracts still price off true overall (partial 0.734,
  spread 8.25 on the same league) and roll off as new deals sign.
  Integration judged this not low-risk: generation slot selection
  salary-fits best-of-12 candidates and lane C's census/payroll
  bands (median payroll $94.6–95.8M, max salary $20.4–20.5M) were
  measured on the current pricing; repricing invalidates both and
  owes a census + soak re-run. Next lane: price generation slots
  off `market_pricing_overall`, re-run lane C census, fresh soak.
- **Archetype tendency id-less fix**: `_tendency` cached by `p.id`;
  any player-like without `id` silently lost the whole archetype
  event mix (identical Sniper/Playmaker/Grinder mixes in
  test_archetype_differentiation). Pre-existing (present in lane B
  before-copies). Fixed in quick_sim + simulation (`id(p)` fallback);
  archetype suite 9/9.
- **Bundle allowlist**: spec was missing `native_ui.screens.fog_display`
  (lane K) and `native_ui.screens.season_wrapped` (lane L) —
  PyInstaller bundle would have shipped without them. Added;
  test_r18 6/6.
- **qtstub refresh**: stub lacked QRadioButton/QPlainTextEdit/QLayout/
  QRect/QSize/QEvent/QObject/QSettings/etc. that current screens
  import; test_native_team_h couldn't even import. Stubs added;
  16/16.
- **Two stale test assertions fixed, with reasons in-file**:
  season_flow_bypass captured QMessageBox but the modal layer now
  auto-skips under NO_MODAL by design (capture at modal layer);
  sim_truth paired own penalties with own PPO instead of opponent
  PPO (Tampa PPO 1 / pen 0 with Montreal pen 1 was coherent).

## cap_over soak repro (lane D) — investigated, root NOT proven, open

7 error-days, years 4–5, all self-clearing, no softlock:
seed 2323 2030-04-04 Detroit +$1,051,969 over $119.7M ceiling (1d);
seed 1212 2031-02-28–03-04 Boston +$3,611,663 over $121.8M (5d);
seed 4545 2031-04-17 Boston +$3,647,515 over $117.2M (1d).
LTIR relief $0 in all three; raw totals $135–141M with ~$15M
cap-exempt filler excluded. Not the user club in any seed.
Checked at integration: invariant definition matches the day gate
(compliance − filler vs cap + LTIR), and end-of-day recheck already
re-runs daily_compliance once on cap_over. So the club was genuinely
over after compliance ran: either `_enforce_cap` hit its honest
residue path (no legal shed: NMC/NTC/IR/waiver-blocked money,
buyout savings ≤0) or post-compliance inflow (trade/callup/LTIR
return) re-broke it and repair lagged 1–5 days. The monthly saves
that could prove which were overwritten; final saves are 2031-07-01.
No blind fix applied — forcing sheds past clause protection would be
worse than the bounded defect. Repro: lane D resume path + seeds
above; detail in each `soak_seed*.json` `invariant_new_errors`.
Next soak should snapshot the club state on first cap_over day.

## Regression battery (integration, this tree)

Method honesty: no pytest in the VM venv. `qa_beta11_integration/
run_battery.py` runs every `tests/test_*.py` in its own subprocess
(definition order, monkeypatch undo, argv isolation — three harness
bugs found and fixed during triage; they had manufactured failures
in pool_promotion/gate_lane_a/injury_recovery, all green after).
Direct-run suites via `run_part2.py`. Logs in qa_beta11_integration/.

- **tests/ modules: 44/49 pass** after integration fixes. The 5 not
  passing, each triaged:
  - `test_r16b_engine_smoke` TIMEOUT at 900s twice (two full engine
    boots + 25 sim days each on a 1.5-CPU shared VM). Its 3
    non-boot tests pass standalone; boot-determinism is covered
    separately by det_check ×2 byte-identical (below). Not claimed
    as pass.
  - `test_r4_trade_economy` 4 fails — **pre-existing**: 5 fails
    against lane A before-copies, 4 after (lane A fixed one).
  - `test_r8c_award_races` 2 fails — pre-existing stale premise
    (race order is now points-first; test expects star-boost order).
    Headline maximality gate unverified by this test; open.
  - `test_r21_method_lengths` 2 fails — baseline stale since
    2026-10-17 (game_manager 15 methods >200 lines vs pinned 10).
    Refactor debt, not a beta11 break; baseline not silently raised.
  - `test_trade_value_breakdown_parity` 4 fails — pre-existing per
    lane A (verified identical on before-code; lane A fixed a 5th).
- **Part 2: 19/20 pass** (sim-truth fixed above; trade-value parity
  is the pre-existing 4). Includes sim parity beta8/beta10/beta11
  direct-run, exploit lane1 + qa_exploit_mitigations, save audit,
  invariant checker, qa_cap_over_fix, lane A/C/F/G/H/I/K/L suites,
  lane C texture+career, lane F 74-screen sweep (dead buttons 0,
  empty panels 0, widget delta 0), determinism det_check ×2
  byte-identical across processes (all five engines).
- **Career smoke** (`qa_beta11_integration/career_smoke.py`): new
  career via CSV template → advance 2026-09-15→09-20 → save
  (714,515 bytes) → load into fresh GameManager, team/date/roster
  verified. PASS.
- Lane collision files compile clean (watch.py G+I, main_window.py
  F/J/L, game_manager.py A+B).

## Honest fails / open (not hidden, not fixed)

- **Ironman 2.13, not NHL 4–7** full-84/team (model; ~2.2–2.4
  expected). Dress/load-management pass still owed. Hit-path
  injuries don't read the trait (simulation.py, lane B scope).
- **Watched +0.154 GPG/team vs bulk** (1.5 SE, composition-clean,
  EV conversion residual SV .907 vs .915). Beta10 was +0.129; not
  closed.
- **Possession monopoly NOT fixed**: talent SOG +16/−9 event vs
  +1/−1 bulk, essentially beta10 shape. Battle slope wasn't the
  binding constraint; zone-time allocation is next. Weak-goalie
  event overshoot ~2× bulk, trap response weak, bulk home edge
  +0.33 vs event ~0, EN goals event ~0.06/t vs bulk ~0.12/t.
- **Freeze target unmet under VM load** (defect 1 above). Render
  compute p95 63.6ms under shared load; presentation ran
  1–2.2 game-s/wall-s vs 6.0 design in footage. Do not read VM
  rate as PC rate; do not claim EHM-smooth.
- **Measured-EHM baseline FAIL/OPEN** (lane E): zero EHM outcome
  distributions exist or are measurable from workspace files; NHL
  bands are a labelled proxy, not EHM. Pilot protocol ready
  (3 careers × 3 seasons, aggregates-only), not run, not blocking.
  Audit pack: no area claimed PASS.
- **Soak bound**: 4 seeds × 5 seasons is mixed-version — 2026–2028
  on beta9 snapshot, ~1.7–2.0 seasons/seed on beta11 snapshot,
  8 complete seed-seasons in the resumed era. Not 5 seasons on
  beta11 code alone, not 10y. Scoring stable across the boundary
  (GPG 2.710, SV .9128, PP 19.21%, OT 21.66%, 26,796 games).
  Warnings grow (daily max 110–116/seed); errors-rare ≠
  warning-clean. RSS slope +30–37 MB/month in-process, no plateau
  observed — 10y memory open. Fresh-seed beta11 soak still owed,
  doubly so after lane C texture changes sim inputs.
- **Generation-stock salary leak** until roll-off (above).
- Salary top-end $20.5M max unchanged (2026-market gates; census
  band said ~$14–15M real max — design argument in code comments,
  Caleb's call if he wants it revisited).
- Art Ross level: soak mean 144.2 (116–180), star tail hot
  (87g/85g seasons). Level/share remains a taste call, untouched.
- Lane F opens: onboarding ticks persist globally across careers
  (taste), double-Continue +2 days observed once, records
  empty-state duplicate panels untouched.
- Lane G route defects found while recording, not fixed: LEAGUE
  menu arrow doesn't open (Watch Live unreachable there), pregame
  Watch Live overridden for preseason, sim modal stacks over
  pregame modal, header date stale after advance.
- Editor create/delete/move player still open (beta10 item).
  AHL shell clubs (123/club dead weight) unchanged, owner call.

## Caleb-PC-only gate

Install, DPI, smoothness, human clicks — none measured here.
Specifically: watch footage judgment + presentation rate taste,
Player Editor/CSV click-through, Wrapped prompt on a live
Continue crossing rollover (exercised via direct trigger + lane D
soak save, not a live click), PyInstaller bundle with the two new
allowlist entries. Package stamp below is appended post-package;
the in-zip copy of this doc predates the stamp.

## Package stamp (post-package)

puck-dynasty-native-beta11-20261226.zip: 1025 files, 61976713 bytes,
SHA-256 `5334170ab6a4a95c3cf25c477fbd730b4e8a3b686615acfdda3d2c320038b14a`,
testzip None, VERSION 0.26.51 inside. Exclusions as beta10
(archive/qa_output/saves/logs/__pycache__/.git dir/telemetry bulk,
*.log/*.hm/*.mp4/*.jsonl/*.before/*.orig, snap/ + footage frames,
soak seed JSON bulk); lane REPORT.md ×12 + scripts + evidence shots
kept. In-zip copy of this doc predates this stamp.
