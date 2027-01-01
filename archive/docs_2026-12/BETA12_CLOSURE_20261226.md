# Beta12 closure — 2026-12-26 (VERSION 0.26.52)

Caleb beta11 footage verdict: "The animations dont keep up with the
commentary. Every plauer and puck seems to be moving in slow motion"

## Root cause (three speeds on one screen, lane B measured / lane A traced)
1. Presentation clock never achieved design rate: dt clamp 0.12s threw
   away elapsed wall time under tick starvation. Footage clock
   1.92 game-s/wall-s vs 6.0 design (3.1x slow).
2. Motion caps ~half real hockey speed in game-time (cruise 13,
   burst 17, pass 36, shot 72 ft/game-s) + arrive-easing creep +
   parked anchoring: token median 8.9 px/s wall (~0.8 ft/game-s).
3. Commentary burst-released (61% gaps <0.2 wall-s, 59% before the
   previous visual completed) while centre ticker updated only on
   highlights: "Puck drop" held 36 wall-s, "Offside" 16+s.

## Fix (lane A: watch.py, visualizer_engine.py)
- Speed calibration: cruise 24, burst 34, accel 44 ft/game-s; puck
  pass cap 68, shot 118; arrive gain/floor, formation blend, obstacle
  braking, heading cap, display-only stride bob.
- PresentationSync event queue: base 4 game-s/wall-s at 1x (~12.5 min
  game), time-warped (slow while visual completes/commentary queues,
  dead-gap fast-forward to 9); commentary line releases at visual
  start, next waits visual completion + dwell 0.34-1.6 wall-s;
  highlights preempt; nothing dropped; 0.5/1/2/4x/Auto scale clock
  and dwell together.
- dt clamp 0.12->0.35s (starved ticks catch up honestly); centre
  ticker updates on every sync-released line.

## Measured before -> after
Headless same stream 60 wall-s: commentary gap p50 0.10->0.35s,
next-line-before-visual-complete 59%->2%, token median
12.0->19.3 ft/wall-s, puck p90 102->131 ft/wall-s, eff clock 4.95
(4.93 under 350ms tick starvation; beta11 model 2.06), commentary
lag p50 0.67 / p95 2.75 game-s.
Tester footage (lane B2, Xvfb real cursor, BOS@BUF P1 1x):
clock 1.92->4.37 game-s/wall-s (88% of new design, FAIL vs old ~6
bar — design traded rate for dwell, one constant); token median
8.9->19.2 px/s (FAIL order-100 bar on VM, measurement-biased,
open-play per-second medians 30-49); centre holds 36/16s -> none
>~6s PASS; freezedetect 85%->71.7%, longest 11.8->2.63s; rink
unique 17.3->20.9 fps capture-bound. One sync slip: scorebug goal
~2s before GOAL text. Verdict PARTIAL on VM; Caleb PC + footage
judgment is the gate. No EHM-smooth claim.

## Carryovers (lane C, no production change shipped)
- Ironman: dress pass is NOT binding (dress-only 5.47 full-84/team,
  NHL band); soak GP ledger loses ~500 GP/team somewhere in flow/
  credit. Next lever GP-credit reconciliation before tuning.
- Watched +0.154 does not replicate: paired n=192 watched-bulk
  +0.029 (SE .131). No correction shipped (would overshoot ~5x).
- Possession monopoly alive; OZ-siege decay tried, reverted on
  evidence. Next: gate-gradient instrumentation.

## Tests
test_beta12_sync 9/9, test_beta12_laneC_carryovers 3/3 (integration
re-run), qa_visualizer_engine 51/51, lane G pacing + lane I
watch-state ALL PASS, physics/formations 157 PASS.
Lane reports: qa_beta12_laneA/B/C (B includes AFTER.md).
Footage: ~/workspace/pd-footage/puck-dynasty-beta12-footage.mp4
No GitHub push.
