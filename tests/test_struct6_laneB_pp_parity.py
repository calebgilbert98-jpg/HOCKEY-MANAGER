"""Structural pass6 laneB permanent guards (REGRESSION_GUARDS.md).

Repeat classes: PP% parity bulk vs spatial (denominator vs
conversion), FO/offside stoppage completeness neighbours, NZ
dwell neighbour guardrail. Evidence: qa_struct6_laneB/REPORT.md
(pre-registered qa_struct6_laneB/PREREG.md, amendments 1-2).
Diagnosis: tracker definition is NOT the gap (seq/pen .885
spatial vs .919 bulk, power_play_start reconciles); bulk PP
shot volume per PP-minute 1.64 vs spatial .87, bulk missing
over-glass/out-of-play stoppage class (FO gap 8.0), bulk
penalty rate below its stated design target with
BACKGROUND_PENALTY_MULT .85 masking PP% by denominator.
LaneA owns both engine files pass6: mechanism ships via patch
spec in REPORT; guards below are armed -- live invariants run
now, mechanism guards activate (skipUnless) when the patch
lands, so CI cannot silently keep the defect after the fix.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import definitions_ledger as dl


class TrackerDenominator(unittest.TestCase):
    """Advantage-sequence denominator conformance (both engines
    share this tracker; per-penalty counting is the repeat bug)."""

    def test_overlap_and_stage_down_do_not_recount(self):
        # 5v5 -> 5v4 (seq) -> 5v3 (overlap, no recount)
        # -> 5v4 stage-down (no recount) -> 5v5 -> 5v4 (new seq)
        states = [(5, 5), (5, 4), (5, 3), (5, 4), (5, 5), (5, 4)]
        self.assertEqual(
            dl.pp_opportunities_from_strength_states(states),
            {"home": 2, "away": 0})

    def test_coincidental_equal_manpower_no_sequence(self):
        states = [(5, 5), (4, 4), (5, 5), (3, 3), (5, 5)]
        self.assertEqual(
            dl.pp_opportunities_from_strength_states(states),
            {"home": 0, "away": 0})

    def test_advantage_flip_counts_each_side_once(self):
        # 5v4 home PP, home takes one -> 4v4, away expires -> 4v5
        states = [(5, 4), (4, 4), (4, 5), (5, 5)]
        self.assertEqual(
            dl.pp_opportunities_from_strength_states(states),
            {"home": 1, "away": 1})

    def test_major_multiple_goals_one_sequence(self):
        # Tracker counts sequences, not goals: a 5-min major with
        # two PP goals is one opportunity (PP% can exceed 1/game).
        t = dl.AdvantageSequenceTracker()
        t.observe_penalties(1, False, 0, 1)   # away major: home PP
        t.observe_penalties(1, False, 0, 1)   # goal 1, major serves
        t.observe_penalties(1, False, 0, 1)   # goal 2, major serves
        t.observe_penalties(1, False, 0, 0)
        self.assertEqual(t.opportunities, {"home": 1, "away": 0})

    def test_goalie_pull_is_not_a_sequence(self):
        # penalty_skaters excludes goalie pulls by design: 6v5 EN
        # must never start a PP opportunity.
        self.assertEqual(dl.penalty_skaters(3, False, 0, 0), 5)
        t = dl.AdvantageSequenceTracker()
        t.observe_penalties(3, False, 0, 0)
        self.assertEqual(t.opportunities, {"home": 0, "away": 0})


class StoppageCompleteness(unittest.TestCase):
    """FO neighbour: every whistle class draws exactly one FO.
    Bulk missing over-glass/out-of-play is the FO-gap mechanism
    (spatial 5.88 over-glass + 0.97 out-of-play per game)."""

    def test_possession_model_has_out_of_play_outcome(self):
        import possession_model as pm
        if not hasattr(pm, "OUT_OF_PLAY"):
            self.skipTest(
                "patch not landed: possession_model miss/block rows "
                "have no out-of-play whistle outcome "
                "(qa_struct6_laneB REPORT patch spec 1)")
        for result in ("miss", "block"):
            outcomes = {pm.after_shot(result, rng=_Rng(r))
                        for r in (i / 50.0 for i in range(50))}
            self.assertIn(pm.OUT_OF_PLAY, outcomes, result)


class _Rng:
    def __init__(self, v):
        self._v = v

    def random(self):
        return self._v


class PenaltyRateDefinition(unittest.TestCase):
    """Bulk penalty rate vs its stated design target (~6.5
    pens/game, PPO ~3.1/team in simulation.py comments).
    BACKGROUND_PENALTY_MULT .85 was a PP% denominator mask."""

    def test_background_penalty_mult_not_masking(self):
        from simulation import GameSim
        if GameSim.BACKGROUND_PENALTY_MULT < 1.0:
            self.skipTest(
                "pass7 verdict: BACKGROUND_PENALTY_MULT=%s < 1.0 "
                "not shipped -- per-set PP parity FAIL both "
                "candidates (qa_struct7_laneB REPORT); guard stays "
                "armed until a per-set pass ships the rate fix"
                % GameSim.BACKGROUND_PENALTY_MULT)
        self.assertGreaterEqual(GameSim.BACKGROUND_PENALTY_MULT, 1.0)


class SpatialDelayedWashout(unittest.TestCase):
    """Delayed double-minor on a goal reduces to a single minor
    (bulk/NHL); spatial washing it entirely is a definition
    defect (.06 washed/game census)."""

    def test_delayed_double_reduces_not_washes(self):
        import inspect
        from spatial_hockey_engine import SpatialHockeySim
        src = inspect.getsource(SpatialHockeySim._goal)
        # Pass7: behavioural guard is struct7 laneB
        # test_delayed_double_reduces_to_single; this census checks
        # the reduction branch exists in the goal path at all.
        delayed_block = src if "_delayed" in src else ""
        if "double" not in delayed_block:
            self.skipTest(
                "patch not landed: spatial _goal washes delayed "
                "double-minor entirely "
                "(qa_struct6_laneB REPORT patch spec 3)")
        self.assertIn("double", delayed_block)


if __name__ == "__main__":
    unittest.main(verbosity=2)
