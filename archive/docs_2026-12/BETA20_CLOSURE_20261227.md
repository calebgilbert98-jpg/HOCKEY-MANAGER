# Beta20 closure v0.26.60 — Prompt pack third pass (merged-tree integration)
Local only. No GitHub push, no upload. NOT beta-ready: Prompt 9 gate still fails.
Version bumped 0.26.59 -> 0.26.60 (VERSION, native_ui/VERSION, installer.nsi resynced; latter two were stale).

## Merged-tree proof (lanes A+C both edited spatial_hockey_engine.py)
Before snapshots of A and C are byte-identical; merged engine = A mechanism
(soft-chip dump, wall board-battle, NZ carrier speed) + C mechanism
(goal-shape decision weights), verified by diff. Re-ran paired n=48, seeds
1-48, same stub fixture both harnesses (qa_promptpack_integration3/
merged_base48.json + merged_goalshape48.json). Before = pre-third-pass tree
(beta19 closure numbers were pre-final-tweak; this is the honest baseline).

| Metric | Band | Before | A only | Merged A+C | Verdict |
|---|---|---|---|---|---|
| GPG/team | 2.7-3.1 | 2.96 | 3.22 | **3.02** (xG 2.87) | PASS — A overshoot resolved on merged tree, no slider |
| Shots/team | 28-32 | 28.26 | 28.78 | **27.72** | FAIL low by 0.3 — lane C cost is real: -1.06 vs A-only (C alone -1.57, partly offset by A +0.52) |
| Attempts/team | ~55 | 40.5 | 42.1 | 40.3 | low (unchanged class) |
| SV% | ~.900 | .894 | .889 | .891 | near |
| PP% pooled | 18-24 | 21.3 | 21.9* | **24.5** (67/274; mean-of-games 25.8) | borderline high |
| NZ time % | 15-22 | 25.49 | 23.55 | **23.91** (-1.58 paired, sd 3.30) | FAIL, improved; C interaction costs +0.37pp of A's gain |
| Entries/team | ~45-55 | 60.69 | 60.55 | 60.85 | FAIL, unmoved (counter-entry root untouched) |
| Controlled share | ~50% | 45.1 | 51.3 | **50.2** | PASS |
| Width span_y ft | hold ~41 | 40.76 | 41.46 | 41.40 | held |
| Faceoffs/game | 50-65 | 43.35 | 45.02 | 43.71 | FAIL low (C interaction -1.31 vs A-only) |
| Icing/game | 4-6 | 5.10 | 4.94 | 4.46 | PASS |
| Offside/game | 3-5 | 1.40 | 1.65 | 2.17 | FAIL low, improved |
| Penalties/game | ~6 | 6.31 | 5.81 | 5.73 | PASS-ish |
| OT rate | ~23% | 12.5 | 20.8 | 20.8 | near |
| Assists/goal | 1.6-1.8 | 0.879 | — | **1.073** (307/286; 0/1/2 = 31/31/38%) | FAIL, improved; identical to C-only 1.071 — no interaction loss |
| SH / EN goal share | ~3% / ~5% | 20% / 11% | — | 15.7% / 7.0% | improved, SH still far off |
| PP assists/PP goal | ~1.7 | 1.40 | — | 1.51 | improved |

*A-only PP% is mean-of-games as reported by lane A.

Footage: qa_promptpack_laneA/footage_after3.mp4 (+contact sheet) postdates the
last engine edit, but lane A rendered it from the after3 tree and its snapshot
lacks lane C, so it is A-tree footage, not merged-tree proof. Merged engine
mechanism is unchanged since; a merged re-render + Caleb-PC/Qt smoothness
remain open. Do not quote footage_after3 as merged.

## Prompt-by-prompt gate
P1 One truth: PARTIAL PASS. Conformance suite OK 0 failures (own runner,
venv python); assists 0.879->1.073 merged, still far from 1.6-1.8 (loose
first-touch + SH solo goals are the gap); backup-goalie/RW/ROW closed earlier.
P2 Calibration: PARTIAL PASS. Merged n=48 above: GPG/controlled/icing/width
pass, NZ 23.9 and entries 60.9 fail, shots 27.7 just low (lane C cost
confirmed on merged tree), FO 43.7/offside 2.2 low, PP 24.5 borderline.
Next lever unchanged: OZ possession retention / counter-entry suppression.
P3 Fog: PASS materially. ELC auto-sign truth path closed (label-swap 0/240
flips both directions, partial r .106->.089 in a compressing band); generation
salary perceived-only and roster partials from pass 2 stand. No known
walk-around left named; scout-spread proof remains pass-2 evidence.
P4 Detail/speed: PASS dev-rig (unchanged since beta18). Caleb PC open.
P5 AI planner: PARTIAL PASS, 10y audit DONE (1 seed, paired ON/OFF):
unsigned/club ~6.1 vs 11.9 by Sep33+, hoarding cost 0.08 vs 0.43, youth GP
share up, no cap harm, label-swap plan-identical 12/12. FAIL/OPEN: top-6
decay -8.1 ovr/10y both arms (generation/development talent centre),
worst-club hoard 28+ untouched, expiring-share churn 0.67, true prospect TOI
unmeasured (quick detail records none), multi-seed/human difficulty open.
P6 Development: PARTIAL PASS (unchanged since beta18); top-6 decay above is
partly this prompt's bill.
P7 Human/UI: hub PP/PK dash FIXED, real-save verified (Boston PP 20.7%,
PK 66.7%; preseason honest dash). Caleb PC/Chris/human blind session open.
P8 Long-run: PARTIAL PASS. Fresh paired 10-season soak (2,908 days, seed
20261228): cap_over 0 error-days both arms, buyout dead-cap ceiling 15%
binds and never breaks, LTIR no softlock in 10y, save/load rollover 10/10
both arms + reboot-resume proof, retention caps hold as bounds.
FAIL/OPEN: RSS does not plateau (198MB -> ~1.27GB by season 10, +107MB
S6->S7; per-player career state/allocator suspects), save size grows
~0.6MB/season, multi-seed soak open, buyout pinning at 15% forever is an
economy question. Existing ruined saves remain unfixable.
P9 Beta gate: FAIL. NZ/entries/shots/FO/offside bands, assists shape,
RSS plateau, top-6 decay, merged footage, Caleb PC + Chris first look.
No beta claim.

## Tests (merged tree)
Direct runner, 12 suites: 99/106 by naive runner; all 7 fails are runner
artifacts, not code — 6 conformance tests need pytest fixtures (suite's own
runner: OK, 0 failures) and hub test needs PySide6 (venv: laneC third-pass
2/2). Net: laneA3 3/3, laneC third-pass 2/2, beta17 spatial 17/17,
positional 22/22, calibration 6/6 + 6/6, p1 leftovers 8/8, fog 6/6,
generation 4/4, p8 retention/LTIR 6/6, planner 12/12, conformance OK.

Reports: qa_promptpack_laneA/REPORT3.md, laneC/REPORT_THIRD_PASS.md,
laneB/REPORT3.md (soak), laneE/third_pass/REPORT.md (planner),
qa_promptpack_integration3/ (merged n=48 JSONs + tests.txt).
Next: OZ retention/counter-entry + shots recovery without undoing assists,
RSS career-state retention, generation talent centre, merged footage,
human gates. Package: puck-dynasty-native-beta20-20261227.zip (local only).
