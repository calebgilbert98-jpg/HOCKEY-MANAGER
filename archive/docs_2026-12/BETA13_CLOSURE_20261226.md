# Beta13 closure — 2026-12-26 (VERSION 0.26.53)

Three lanes (qa_beta13_laneA/B/C/REPORT.md). Beta12 was partial on
Caleb's beta11 verdict ("animations dont keep up with the commentary,
slow motion"): goal scorebug ~2s before GOAL text, "pass." repeats
read as a ~10s hold, clock 4.37 vs ~6 design. **Caleb PC footage is
the smoothness gate; VM is coherence only. No EHM-smooth claim**
(measured-EHM baseline still FAIL/OPEN).

## Lane A — watch sync / slow-motion further
Root causes (seed-7 real stream, measured): two ledgers (scorebug
from physics snapshot, GOAL text queued behind routine dwell —
p50 0.60 / max 1.70 wall-s delay); `_event_text` had no pass branch
(537/537 lines "pass.", identical run 13; saves 20/20 "Unknown" from
a `goaltender=`/`goalie=` field mismatch); dwell divided by clock
speed incl. goal slow-mo factor 0.22 (slow motion compounding
itself); dt clamp 0.35s discarding wall time under GUI tick
starvation (700ms ticks = 44% of design clock).
Fix (visualizer_engine.py, native_ui/screens/watch.py): one
clock/event ledger — PresentationSync `ledger_score`/`ledger_last`
move only on release, score/shots/ticker/LATEST/banner render only
from released events, snapshot supplies positions/period/clock only.
Goal atomic transaction: due highlight flushes the stale routine
queue in the same `advance()` call (order preserved, nothing
dropped); score/shots/ticker/banner land the same tick as GOAL text.
Pass uses the sim's enriched named commentary; battle/freeze/faceoff
named; save goalie fixed. Dwell separated from slow-mo factor;
legibility floors (highlight ≥0.8 wall-s even at 4x, routine ≥0.10).
Clock base 4.0→4.6, dead-gap 9→11, min 1.1→1.6; dt clamp
0.35→0.6s. Stride bob wall-speed based (was invisible ≤2px).
Measured headless same stream: goal text delay 0.60/1.70 → **0.00/
0.00** wall-s (n=8); pass lines distinct 1/537 → **436/537**;
identical centre run 13→2; save Unknown 20/20→0/20; eff. clock
4.74→**5.30** full game (11.3 min at 1x); token p50 19.3→21.9
ft/wall-s; 700ms-tick clock 2.44→4.26 eff. Honest trades: lag
p95 2.59→3.19 game-s with the hotter clock (goal lag zero); puck
median still 0; 19% of tokens <2 ft/wall-s (parked/gliding).
Footage attempt 1 (pre-clamp, VM load ~4.8): coherence PASS (goal
banner+score+shots together, named lines), clock FAIL contaminated
(2.75 eff.) — drove the clamp fix. Attempt 2 (post-clamp, load
~2.7): clock **4.68 eff.** (beta12 4.37; 85% of modelled 5.53 on
VM), coherence PASS, no goal in segment. Freezedetect share worse
than beta12 (85.5% vs 71.8%, load-contaminated, static-UI
dominated) — stated, not hidden, not a smoothness claim either way.

## Lane B — ironman GP ledger + possession breaks
GP classification audit (instrumented soak seed 1212): stint capture
lost 378 skater GP/team vs diff-ledger. Root causes: direct-append
roster joins (recall/call-up/sign/trade) never opened a stint anchor
(EOS synthesize sealed a zero delta — full 84-GP seasons recorded
as 0); playoff fold credited GP to the full roster incl. scratches;
`undrafted_pool` outside the EOS loop (GP rows up to 158); FA
prune/trim + retirement deleted pending stints/history.
Fix: `reconcile_stints` (pending stints must sum to reg-season line,
shortfall appended at EOS), `seal_season_stints` before FA prune/
trim, undrafted pool in `get_all_players`, anchors on recall/
call-up, playoff fold dressed-only, retirement carries
season_history. Remeasure: exact class 442→808 players, partial-lost
252→0, skater capture 1050→1250 GP/team, lost 378→174 (now almost
all other deletion paths — emergency-filler drop, pool cleanups —
named remaining hole). Full-84 still 2.44/team in flow vs NHL 4-7:
avg dressed 16.27 (healthy-D shortage) + rotation cap it; dress-only
bound 5.47. **No durability retune** — next lever is dress depth/D
supply, not ironman constants.
Possession monopoly: gate-gradient probe (n=96 paired talent+8)
showed steepest gates dump-in/pass-entry/cycle and equal gate energy
both sides — fatigue alone cannot break possession. Shipped
(simulation.py): fatigue-symmetric battle gates, OZ-work drain
asymmetry (attacking 1.55 vs defending 1.15, mean preserved),
structure slope/noise compression at steep gates with intercept
pivots holding baseline rates, level restoration (OZ shot gate,
PP modifier). Paired evidence: talent SOG response +15.3/-7.6 →
**+11.3/-5.4** (~30% monopoly reduction, not eliminated — attempt
frequency still compounds, next lever if pursued); gate gradients
dump .706/.432→.623/.518, pass-entry .652/.375→.518/.432, cycle
.532/.401→.496/.460. Baseline sits ~+0.1 GPG vs bulk (~1 SE),
watched-bulk +0.143 (SE .120) — honest residual, no correction.

## Lane C — Wrapped trim + blind spots + live rollover
Wrapped 14→**8 cards** (merged, every value kept in `values` +
traced source line) + new `honest_low` card (worst defeat, longest
losing streak, reg/shutout/one-goal loss counts; labelled honest
card for no-loss seasons, never invented). Old persisted 14-card
snapshots replay verbatim. Top-severity defect: season-end Wrapped
prompt hung only off single Continue — Skip Week/Month and
automation crossing rollover archived silently. Now also on
season-flow quick-advance, automation day-done, and UI load;
seen flag marked only after the dialog actually opens. Export/
Copy Path leakage across season/career switches reset; in-flight
flip animation no longer swaps the previous card back; Wrapped
combo newest-first. Behavioural audit 16/8 → **24/24**; 22-screen
sweep clean; archetype distribution not degenerate (10 distinct,
max 6/32); honest low traced vs independent recompute.
Live rollover drive (real MainWindow, Xvfb, QTest clicks, no modal
bypass): Skip Month ×3 from 2030-03-01 through playoffs quick-sim
to **2030-07-01, champion Dallas Stars**, Wrapped prompt fired on
the season-flow path, 8 cards flipped/exported, Almanac replay,
prompt once only — **PASS all checks**. Drive found+fixed two more:
Skip Month counted trade-deadline 30-min ticks as bulk days
(Mar 1→Mar 20; now calendar days) and a stale Season Flow identity
band after bulk advance. Gaps: interactive bracket path to rollover
not driven; settings-consumer audit sampled only; Caleb PC/DPI/
real mouse untested.

## Chris bounce — adopted / rejected
ADOPTED: one clock/event ledger with pure renderers (goal-slip
root); goal atomic transaction; transferable footage metrics
(frame-interval distribution, freezedetect, container fps — VM =
coherence gate, Caleb PC = smoothness gate); dwell on events, never
lie the clock (floor raised, never freezes/rewinds, clamp widened);
legibility bar at fastest speed (0.8s highlight floor at 4x);
possession breaks from fatigue/forecheck/structure (symmetric gates
+ OZ drain asymmetry + slope compression); Wrapped 14→8 with honest
low; prompt on every advance path; export-leakage and stale-option
fixes.
REJECTED with evidence: raising puck/token caps past real hockey
speeds to fake wall speed; stronger dwell shrink + clock base 5.2
(lag p95 3.63, burst gaps 4%→10/12%); idle-orbit amp increase
(fakes speed, jitter); OZ-siege decay (rubber-band, reverted
beta12); defender lane-read on setup passes (amplifies
differential); fatigue-only possession fix (gate energy equal both
sides); dual nav (one topbar system by design); finances "None"
placeholder (legit English, regex tightened); 80-season
virtualization (0.4-0.5s opens, no defect); export filename
collision change (expected behaviour, path shown).

## Tests
Lane A: test_beta13_sync 8/8, test_beta12_sync 9/9,
qa_visualizer_engine 51/51, lane G pacing + lane I watch-state
ALL PASS. Lane B: test_beta13_laneB_gp_ledger 8/8,
test_beta13_laneB_possession_gates 4/4, beta11 salary/ironman
14/14, beta12 carryovers 3/3, playoff bracket 6/6, trade dress
14/14. Lane C: test_beta13_laneC_wrapped 6/6, audit 24/24, live
drive PASS. Packaging regression battery results appended below
post-package with the stamp; in-zip copy predates the stamp.
Footage: ~/workspace/pd-footage/puck-dynasty-beta13-footage.mp4
(preclamp attempt kept alongside for honesty).
No GitHub push.

## Package stamp (post-package)

puck-dynasty-native-beta13-20261226.zip: 1097 files, 68306741
bytes, SHA-256
`040870b54fa827ea0e39aae70202cba2b38ccaf83b584adb354be57ac74b95b5`,
testzip None, VERSION 0.26.53 inside (root + native_ui resynced).
Manifest = beta12 manifest + beta13 closure, lane A/B/C reports/
scripts/evidence shots, tests/test_beta13_*; exclusions as beta12
(archive/qa_output/saves/logs/__pycache__/telemetry bulk,
*.log/*.hm/*.mp4/*.jsonl/*.before/*.orig, footage frames).
Packaging regression battery: beta13 sync 8/8, laneB GP ledger 8/8,
laneB possession 4/4, laneC Wrapped 6/6, beta12 sync 9/9, beta12
carryovers 3/3, beta11 salary/ironman 14/14, playoff bracket 6/6,
trade dress 14/14 (72/72), qa_visualizer_engine 51/51, syntax gate
3/3, bundle hygiene 6/6. Footage verified: h264 1600x1000, 193.0s,
4310 frames, decode clean, montage shows setup -> hub -> BOS@BUF
watch P1 with named LATEST lines. In-zip copy of this doc predates
this stamp.
