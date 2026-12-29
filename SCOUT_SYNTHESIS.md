# Scout Synthesis (Item 5)

The department held one report per player (first scout to file owns
it), so scouts could never visibly disagree and no scout's potential
grades were graded against outcomes. `scout_synthesis.py` is the
synthesis layer; Scouting > Synthesis is the dense screen.

## Pieces
- **Opinions** — per-scout filed potential grades in
  `team.scout_synthesis` (plain dict, save/load round-trip, old saves
  backfill from `scouting_reports`). Harvested from filed reports;
  cross-checks file an independent second voice (button on the tab +
  monthly bounded auto cross-check for the user club, 8/month).
  One live opinion per (player, scout); the first filing each season
  is frozen as a snapshot for grading — later edits cannot rewrite
  the track record.
- **Consensus board** — reliability × report-accuracy × viewings
  weighted mean grade per player, ranked against the public
  consensus grade/order: lean (rungs vs public), rank delta, every
  scout's grade on the row. No opinions = public grade, labelled
  "public only".
- **Disagreement** — opinion spread in ladder rungs; ≥3 is a split
  room, flagged on the board, filterable, and listed with voices.
- **Reliability** — snapshots grade once the outcome is public
  knowledge (3+ seasons on and age 23+, or age 26+ a season on):
  outcome tier from career NHL games/production (public counting
  stats via the canonical career ledger -- season_history + live
  season, never the seeded flat career_points field, which never
  accrues; goalies cap at B+, no public career save% is carried).
  Grading observes every pool plus the retired archive, and a
  player gone from every pool five seasons on grades F, so busts
  cannot dodge the track record.
  Per scout: graded n, MAE (rungs), bias (+ optimistic), exact/±1.
  Reliability **weights the consensus** once a scout has 5+ graded
  calls (shrunk by sample; MAE 0 → ×~1.25, MAE 4+ → ×0.45 floor).

## Fog architecture (enforced)
- Consumption (board, disagreement, reliability, outcome grading)
  reads filed opinions + public consensus grade + card identity +
  public career stats only. **Label-swap test**
  (`tests/test_scout_synthesis.py::test_label_swap_board_invariant`):
  identical cards/opinions with every sealed field swapped produce a
  byte-identical board.
- Production (a scout watching and filing a cross-check grade)
  centres between public consensus and truth pulled by JPP with
  seeded noise — same class as `ScoutingReport` potential and
  `file_ai_belief`. Isolated in `_produce_cross_check_grade`; an AST
  guard test fails if any other function in the module references a
  sealed name.
- `audit_payload()` rejects `fog_integrity.SEALED_KEYS` anywhere in
  a board payload.
- Grading waits for maturity precisely so the error cannot leak
  sealed truth early.
