# Beta9 streamline/optimize — 2026-12-26 (VERSION 0.26.49)

Caleb: "Streamline and optimize now. Make the game run smoothly
with quicker sim speeds if possible. Dont cut anything"
Four lanes, disjoint scopes, profile-before/after same workloads.
Evidence: qa_beta9_advance/sim/ui/saveload REPORT.md.
**Nothing cut**: census unchanged (760 py files excl qa/tests,
78 native_ui screen files, 74/74 screens construct, screenshots
pixel-identical sampled). No formula/RNG/balance change.
Audit pack held, not sent to Chris. No GitHub push.
Machine caveat: shared throttled VM, lanes contended; CPU-s and
interleaved/back-to-back ratios are the honest claims, wall is
contention-inflated. Caleb-PC smoothness still his gate.

## Gains (before -> after)

- Sim ms/game: quick 244->171 (-30%, n=128), coarse 484->385
  (-20%), watched 902->629 (-30%, n=64), playoff 494->389 (-21%);
  bulk 11.78->11.77 flat (game_manager.py, profiled not edited).
  Fingerprint identical 640/640 games all five paths, RNG exact.
- Advance 3 days CPU-s interleaved A/B n=3 pairs: Jul1-3 2028
  4.62->4.08 (-11.7%), Nov1-3 2029 6.91->6.36 (-8.0%).
  belief_overall calls -27%, cum share 24.3%->15.8%.
  Trajectory fingerprints identical; save/load==continuous exact.
- UI headless: MainWindow construct 1433->127ms, process-to-hub
  3622->459ms; 74-screen first show mean 592->139ms, revisit
  283->91, refresh median 220->73; watch pump frame mean/p95
  187/294 -> 6.6/9.0ms (n=570), interp+repaint p95 59->4.5ms,
  replay seek 97->23ms. Refresh widget delta 0 all 74.
  Crash fixed: QTableWidgetItem.__lt__ super() recursion segfault
  sorting text columns (7 files).
- Save/load CPU n=3: save 10.62->4.67s (-56%), load 5.09->3.58s
  (-30%), encode bytes identical; save RSS peak 491->366MB,
  load peak 712->622MB, after-load 450->318MB. Root cause:
  beta8 streamed encode used pure-Python iterencode path.
  New career 2.66->2.59 CPU-s, fingerprint identical.

## Verification

Core regression 13/13 (after changelog entry), sim parity 10/10,
determinism 23/23, UI 39/39 + spot 22/22, save-audit 51/51,
lane equivalence suites 148/148 + 60/60. Old saves load.
Pre-existing test_trade_value_breakdown_parity 5 fails identical
base/after (verified file swap, not this pass).

## Remaining slow, ranked

Stats/records refresh ~1.0-1.4s retained-tab state; hub ~300ms;
belief validation O(roster+staff)/call (mutation epochs design
call); trade_engine day-cache key recompute on hits; full FA-pool
sort per team/day; bulk condition_system date parsing; load peak
text+graph (streaming parser/format decision); GameSim run()
stack-depth sensitivity fragility (pre-existing, fingerprint
before any refactor); lazy UI imports need frozen-build confirm
on Caleb PC/PyInstaller.
