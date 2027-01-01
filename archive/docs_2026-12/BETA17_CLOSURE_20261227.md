# Beta17 closure v0.26.57 — positional hockey sense integrated
Caleb beta16: best-looking build, but no game sense positionally.
Local only: no upload, no GitHub push, no approval actions taken.

## What shipped in tree
- Lane D `positional_rules.py` (pure positional engine: per-phase
  systems shapes, F1/F2/F3 + coverage jobs, pinch/gap reads, breakout
  + carrier options, goalie angle/depth, faceoff plans, sense
  profile; 22/22 tests, 98-scenario grid 0 shape violations) —
  included in this package; fallback shapes only if module missing.
- Lane A integration into `spatial_hockey_engine.py` (846→1,833
  lines): steering from `plan_team`, tactics wired per team,
  aggression from coach slider, held sense offsets + reaction lag,
  carrier reads sampled (dump/regroup/delay/chip/clear/wheel),
  offside (controlled/delayed/tag-up), icing (hybrid race,
  no-change, PK waived), attack direction flips by period,
  entries counted controlled vs dump, penalties overlap/delayed,
  3v3 OT, playoff OT, shootout, Lane F P0s. Tests
  `tests/test_beta17_spatial.py` 17/17.
- Paired-seed stub harness n=24: GPG/team 2.73 (xG 2.70), shots
  29.5, SV% .905, NZ time 14.0% (was 8.0), zone SD .072 (was .174),
  NN 11.2ft, entries 41.6/team (20.4 controlled/21.2 dump),
  penalties 5.54, offside 1.21, icing 5.54. Coaching levers move
  intermediates in hockey direction; conservative forecheck and
  2-1-2 swarm balance smells at n=12 (lane A report).

## Footage (real gameplay, snapshot copy, Xvfb+x11grab, cursor in frame)
- `pd-footage/puck-dynasty-beta17-footage.mp4`: 96.6s, 1600x1000,
  30fps, h264, 7.34MB. Watch 1x untouched, BOS @ BUF preseason,
  P1 19:47→12:54 (413 game-s ≈4.5 game-s/wall-s at "1x"), 0-0,
  shots 0-0→8-18, BOS 5v4 PP seen. End-to-end play, both ends
  occupied, weak side present.
- `pd-footage/puck-dynasty-beta17-skim.mp4`: 59.1s, 1.34MB.
  Hub/roster/player/lines/standings/schedule/trades/scouting,
  all real pages (s_*.png in pd-footage/beta17/).
- Bees metrics (2fps, n=166 frames, median 9 skaters detected):
  hull 11.1% of rink (beta15 bees 4.9%, beta16 17.2%), thirds
  L/M/R 1/4/3 (beta15 7/0/0), median NN 10.9ft, pairs <12ft 9.3%,
  within 25ft of carrier 2.5, span 151x30ft, centroid x 58%.
  Not bees; more transition/NZ than beta16, but narrower.

## Lanes A–F / Space todo status
- A spatial core + D integration + F P0s: DONE in tree (above).
- B soak/memory/dress (todos 4/5/14): dress human-path drive DONE
  6/6 scripted; 4-seed fresh soak IN PROGRESS (2026 done x4,
  error-days 0, into 2027; July-1 RSS step +133–198MB, in-season
  slope +2.3–5.2MB/mo, no plateau claim; snapshot v0.26.56, so
  soak does not cover beta17 spatial). Todos 4/5/14 OPEN.
- C parity/scout/AI (todos 9/10/11): all OPEN, fresh evidence,
  no production change shipped. Parity 3/28 cells pass;
  scout salary partial .64/.69, prospect bias +6.0, reprice
  variants measured+reverted (talent inflation); AI off-card
  one small direct truth read (volatility discount).
- D positional rules: DONE, integrated by A (above).
- E EHM/FM/OOTP research: DONE as research; adoption ordering
  (hidden truth, fallible instruments, rules-as-data) is guidance,
  measured EHM baseline still FAIL/OPEN.
- F rules/potential audit: DONE as audit; P0s partly closed by A,
  remainder ranked (stats schema/RW-ROW, injuries+backup goalie,
  deployment depth, stoppage completeness, direct rendering,
  shared rules module, dead-engine archive).
- Space todos: DONE #12 Wrapped, #15 trade/schedule (prior);
  #13 structural spatial step done in beta16+17, Caleb footage
  verdict still the gate. OPEN #4 dress (human rerun), #5 memory,
  #7 Caleb PC/visual, #8 Chris first look, #9 parity, #10 scout
  leak, #11 AI off-card, #14 soaks/human rerun.

## Honest weak points
- Hockey sense reads better (house protected, F3 high, points
  staggered, dump/regroup/chip-out seen) but width compressed:
  span_y 30ft vs beta16 40.5ft, hull smaller — play funnels
  through middle more than real hockey; carrier crowd slightly up.
- Shot rate in footage very high: 26 shots in 7:06 of P1
  (~110/team/60 pace) vs stub-harness 29.5/team/game — preseason
  rosters/one game, but watch pace needs Caleb's eye.
- NZ time 14% still below realistic band; offside low (1.21/g);
  faceoffs low (37/g, missing stoppage types); forced turnovers
  still high; dump share of entries high.
- No goalie puck-play, no in-game injuries/backup goalie in
  spatial, no AI matchup/last-change, intentional offside /
  penalty shot / challenge not modelled.
- Drawn blue lines sit ~12%/88% of rink length (not NHL
  37.5%/62.5%) — visual only, known.
- Caleb PC install/DPI/smoothness and footage verdict untested;
  Chris pack held; nothing uploaded.
