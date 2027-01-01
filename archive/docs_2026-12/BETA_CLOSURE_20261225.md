# Native beta5 closure — question gates + soak final (2026-12-25)

Version 0.26.45. Package `puck-dynasty-native-beta5-20261225.zip`
(SHA-256/file count in delivery report and stamped post-package
into NUMBERS_LEDGER.md + AUDIT_EVIDENCE_PACK.md tree copies — a
zip cannot contain its own hash). No GitHub push. Evidence:
NUMBERS_LEDGER.md gate sections, BLIND_EXPLOIT_20261225.md,
PERF_DATA_ONBOARDING_20261224.md, AUDIT_EVIDENCE_PACK.md,
SOAK_50_50_20261225.md. Freeze scope held: fix/prove/package
only, no new systems. Beta5 = beta4 gates + completed soak +
core regression rerun; no tuning in integration.

## Soak final (50/50, mixed code — read the caveat)

5 seeds x 10 years completed 2026-12-25, all final 2036-07-01,
50/50 champion seasons (SOAK_50_50_20261225.md). Caveat that
governs every claim below: seeds resumed across code versions,
so this is completion + late-run health evidence, NOT a fresh
single-version soak. No new softlocks in the final resumes; no
code fix needed. October invariant errors 0 in every seed from
Oct 2032 onward; duplicate ids 0 at every October snapshot; AHL
max/team <=34 from Oct 2033; prospects max/team <=40 from Oct
2032. Final census (July-1 contract-expiry trough): invariant
errors 0 all seeds, warnings 121-160, FA 1,202-1,349, dup ids 0.
Pooled champions: 24 distinct / 50 (Toronto 8 = user club in
every seed, partly auto-GM strength, not pure parity evidence);
back-to-back repeats 5/45. Lightweight scoring late-run
2032-35: GPG/team 2.76-2.79, SV% ~.911, PP 18.5-20.0% (2035),
OT ~19-21% — early-run scoring collapse does not persist.
Untested by this soak: the 2036-07-02 advance past the July-1
expiry trough (user roster 4-10, payroll far under floor at
census; floor blocker repaired it in prior years).

## Q-gate summary (pass / fail / open — no pass on code existence)

- **A GENERATION/WORLD: PASS with OPEN.** Fresh 90+ 6–9, 85+
  36–38 (was 216–223); draft cap85+ mean 7.3; bust/boom, aging
  decline (peak→35 −4.2/−4.1/−2.8 F/D/G), AHL gap fixed and
  cohort-proven. OPEN: FA-pool drift, 10y talent-centre drift,
  star concentration in soak. Soak now 50/50 complete but
  mixed-code (seeds predate deflation); late-run census healthy
  (see soak final above), fresh single-version soak still owed
  for a pure claim.
- **B DIFFERENTIATION: PASS.** Archetype/coach/GM/personality/
  identity/sliders/chemistry/matchups/home/rest/travel/goalie
  styles/special teams all paired-trial proven
  (qa_differentiation_gate failures: none, beta4 rerun;
  archetype decision n=4000/arch). OPEN: coach-system goal swing
  magnitude is a design call; lightweight has no PP1/PP2 identity.
- **C SIM TRUTH: coherence PASS, parity FAIL/OPEN.** Every
  ledger-coherence check 100% across bulk/quick/watched after
  fixes (GA double-count, dead xG/FO, PPG/PIM, EN/SH, faceoffs…).
  Engine levels still differ (regress3 GPG bulk 2.855 / quick
  3.273 / watched 2.047; PP 24.4/27.4/19.0) while anchors settle
  — do not quote a single league GPG/PP/SV. OPEN: quick EN goals
  ~absent, bulk blocks high, watched FO volume low, quick xG
  grade-C overstated, bulk has no xG.
- **D ECONOMY/AI: PASS with FAIL/OPEN named.** Quantity-fleece
  9/36→1/36, shop winner's-curse capped, waiver dump fixed,
  ask age-cliffs blended, offer-sheet/buyout/LTIR PASS, lines/PP
  PASS. FAIL/OPEN: salary/ask as public talent signal (partial
  r .46; AI provably does not read it — repricing is a design
  call), AI cap_over in soak (historical pooled 98; October errors
  0 from 2032 in completed mixed-code soak), long-run AI roster
  holes (position-depth repair owed),
  prime ask level vs generated salaries.
- **E UX: PASS (headless), human OPEN.** Density, task clicks,
  blockers (13/13 routed), scouting-belief display (true-rating
  leak fixed), analytics puzzle-not-answer, save/load 7 phases,
  MP 53/53, a11y, visualizer CPU 0.45ms median tick. Fresh-career
  salary-floor/empty-FA softlock found + fixed. Beta4 rerun:
  23 PASS / 0 FAIL before OOM kill at inbox day 23/24 under VM
  contention (full PASS earlier same day). OPEN: presser value
  in headless advance, Caleb-PC DPI/smoothness/human battery.
- **F LONG RUN: PASS with OPEN.** Memory/save slope bounded
  post-fix, history/records reg-only fixed, expansion/
  relocation 83/83 + native League Office entry, era presets
  reachable + cap-era wired, save migration PASS (PDSS,
  restricted legacy, crafted pickle rejected). OPEN: pool bloat
  bounded in tree and late-run census healthy in completed
  mixed-code soak (prospects/AHL tails settled), fresh-code
  purity unproven,
  save-time RSS spike ~170MB.
- **Blind/exploit: PASS except design-accepted.** Extension cap
  rewrite, trade-spam reroll, shop reroll, term-unpriced fixed;
  slider/bury/LTIR/buyout/UFA/retention BLOCKED proven.
  Save-scum design-accepted (ironman = design call). Blind-play
  friction top-5 fixed; menu density + preselected team remain
  IA/design calls.
- **Perf/data/onboarding: mixed, fixes shipped.** AHL 30→32 +
  real affiliations, bundle datas 33.9→10.9MB, crash dialog/
  unique logs/bundled VERSION+docs, DB-size hint wired.
  OPEN: Windows package/startup/DPI proof, Oct-1 dev spike
  15.2 CPU-s, Utah Mammoth rename, lottery odds vs real NHL,
  AHL shell pool, name-pool duplicates, player editor, tutorial.
- **Ops/feel/a11y: PASS.** qa_ops_feel_a11y 38/38 (colourblind
  palette simulation-checked, sound hooks, Space semantics,
  settings round-trip, version/docs consistency). OPEN: palette
  not total on hardcoded screens, full screen-reader pass on
  real Windows, English-only (~1,800 strings, deferred).

## Beta4 integration battery (this pass, re-measured)

- `run_regression.py` core: 11/13 first run — ops-feel-a11y
  FAIL was CHANGELOG/version race during bump (rerun 38/38
  PASS); visualizer-engine FAIL was wall-clock checkpoint build
  35.5s under shared-CPU contention (CPU 6.35s; harness now
  measures process_time per perf-lane doctrine, rerun 51/51,
  build 5.88 CPU-s). Other 11 PASS: invariant, viz-net-barrier,
  perf-regression, bundle+syntax, beta-closure, lane-c-ui,
  save-mp-trust, lane4-a11y, rivalry, story, media-memory.
- Gate harnesses: blind exit 0; exploit-mitigations 24/25 →
  root-caused (RNG-rolled mate contract expiry, test brittleness)
  → pinned, 25/25; generation fresh+draft --check PASS;
  differentiation failures: none; gate-D exit 0; lane-F
  FAILURES: none; lane-E 23 PASS/0 FAIL then OOM-killed day
  23/24 (contention; full PASS earlier 2026-12-25); save-audit
  51/51; audit harness compiled (areas still FAIL/OPEN as
  listed there — compiled evidence, not passes).
- Gate unit tests direct-import: sim-truth coherence, gate-A
  world 4/4, generation distribution, re-anchor thresholds,
  archetype 9/9, differentiation 7/7 — all PASS (one argv-parse
  artifact under direct-tests harness, standalone PASS).
- No S1 product regressions found this pass; two S2 harness
  fixes above. No tuning done in integration.

## Beta5 integration battery (this pass, re-measured)

- `run_regression.py` core: **13/13 PASS first run** (ops-feel-
  a11y, invariant, visualizer-engine, viz-net-barrier,
  perf-regression, bundle+syntax, beta-closure, lane-c-ui,
  save-mp-trust, lane4-a11y, rivalry, story, media-memory).
- Soak 50/50 complete as above; no code fix needed this pass,
  no tuning done in integration.

## Remaining gates (honest, complete)

Taste / design calls (Caleb/Chris):
1. Engine parity calibration settle (C) + Art Ross concentration
   + PP%/OT/standings-spread targets.
2. Salary-as-signal repricing decision (D); save-scum/ironman;
   menu density + preselected team (IA); coach-system goal-swing
   magnitude.
3. EHM baseline bands: measure them or explicitly drop the
   "at least as good as EHM" numeric claim — bands in tree are
   NHL/s3-anchored, EHM comparison is qualitative only (FAIL/OPEN
   as a measured claim; see AUDIT_EVIDENCE_PACK.md).

Caleb-PC only (cannot be proven headless):
4. Clean install from beta5 zip, DPI 125/150/200%, visualizer
   60Hz feel/smoothness, human click battery, screen-reader pass
   on real Windows.
5. Packaged-build rerun from beta5 zip on clean machine
   (audit Area 6).

Proof still owed (not taste, not PC):
6. Fresh single-version 5x10y soak on beta5 code for pure
   A/D/F long-run claims (completed soak is mixed-code), incl.
   advancing past a July-1 expiry trough at decade scale.
