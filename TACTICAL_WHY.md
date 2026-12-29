# Tactical Why-Feedback (Item 6)

Post-game report answering "why did we lose/win, and what do I change?"
from the recorded data of the game just played — every generator.

## Where
Tactics > **Post-Game Why**: latest user game, picker for the last 20.
Dense one screen: headline + strip (generator, entries, xG, shots,
grade-A), ranked WHY with adjustments, matchup table, entries & shot
quality block, lever table (effect + cost per lever).

## Report contents (`tactical_report.build_report`)
- **Matchup losses**: per forward-line pair, high/medium-danger chances
  and goals for/against (focus perspective), worst first, verdicts.
- **Zone entries for/against**: total, controlled vs dump, controlled
  %, share, differential.
- **Shot quality**: xG for/against + share, xG/shot, grade A/B/C mix,
  finishing (goals − xG), goaltending (xG against − GA, GSAx).
- **Lever costs**: all seven tactic levers; effect = beneficial
  multiplier deviations from the real catalogs, cost = harmful
  deviations, pace/physicality tradeoffs, roster demands,
  familiarity/fit drag, or opportunity cost vs the best alternative.
  Every catalog system yields ≥1 effect and ≥1 cost (test-pinned).
- **Why**: ranked explanations (matchup, entries, shot quality,
  finishing/goaltending, special teams, discipline, faceoffs, system
  mismatch/familiarity), each number from this game, each with a
  concrete adjustment (named alternative system + delta) when one
  exists. Threshold-gated: no claim without the data crossing it.

## Generators (real recording, nothing allocated)
- **Spatial (watched)**: entries/controlled/dump + xG already recorded;
  now also shot-grade mix (xG bands A ≥ .14, B ≥ .07) and line-pair
  matchup attribution from on-ice lines at shot/goal time.
- **GameSim (full)**: canonical entries, grade mix, xG, and the
  existing `matchups.py` chance/goal tagging.
- **Bulk (lightweight)**: episodes already generated entries; now also
  grade A/B/C shots+goals, canonical grade xG, high-danger count, and
  line-pair attribution from the units actually dressed per episode.
- **Legacy AdvancedGameSim**: grade/xG aggregated from its recorded
  shot log; entries/matchups were never recorded there and the report
  says so (`unavailable`) instead of inventing them.

## Wiring
`GameManager._record_game_result` stamps `tactical_report` (plain
JSON-able dict, focus = user club when involved) on every recorded
game; detailed/full paths stamp from the sim object so spatial
channels survive. Reports ride `game_results` through save/load.
Old results without a report rebuild from recorded `team_stats`.
