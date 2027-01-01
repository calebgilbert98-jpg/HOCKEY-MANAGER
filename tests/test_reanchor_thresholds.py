"""Regression (2026-12-24 post-deflation re-anchor lane).

Generation deflated ~5 pts (fresh 90+ 7-9, 85+ 35-40, median 73).
Constants calibrated to the old curve sat ~4-5 pts high: talent tiers
92/88/84/80, lightweight centre 81.8 / refs at old fresh means, trade
value centre 62, expected-salary centre 60, star lines 88-90.
Re-anchored by rank (tiers -4, goalies -3, centres -4) so tier
populations, pick parity and fresh-league scoring bands hold again.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scoring_balance as sb
from attribute_composites import (talent_tier, tier_index,
                                  tier_proxy_overall)
from game_classes import PlayerPosition


def test_talent_tiers_name_real_roles():
    """Caleb, 2026-12-31: more labels, in hockey words."""
    forward = [(95, "Generational"), (94, "Superstar"), (88, "Superstar"), (84, "Elite"),
               (80, "NHL 1st line"), (76, "NHL top 6"),
               (70, "NHL middle 6"), (66, "NHL bottom 6"),
               (62, "AHL top 6"), (56, "AHL bottom 6"), (48, "ECHL"),
               (47, "Junior")]
    for ovr, label in forward:
        assert talent_tier(ovr) == label
    assert talent_tier(82, "LD") == "NHL top pair"
    assert talent_tier(72, PlayerPosition.RIGHT_DEFENSE) == "NHL 3rd pair"
    assert talent_tier(64, PlayerPosition.GOALIE) == "AHL starter"
    assert talent_tier(None) == "Junior"


def test_ai_star_cutoffs_did_not_move():
    # Every AI threshold is written against these four steps.
    for ovr, index in ((99, 0), (88, 0), (87, 1), (84, 1), (83, 2),
                       (80, 2), (79, 3), (76, 3), (75, 4)):
        assert tier_index(talent_tier(ovr)) == index, ovr
        assert tier_index(talent_tier(ovr, "D")) == index, ovr
        assert tier_index(talent_tier(ovr, "G")) == index, ovr


def test_value_math_reads_back_as_the_same_tier():
    for ovr in range(0, 100):
        assert talent_tier(tier_proxy_overall(ovr)) == talent_tier(ovr)
    # Better players never price below worse ones.
    reps = [tier_proxy_overall(o) for o in range(100)]
    assert reps == sorted(reps)


def test_every_screen_uses_the_shared_scale():
    from types import SimpleNamespace
    import trade_engine as te
    for pos in ("LW", "LD", "G"):
        p = SimpleNamespace(overall_rating=lambda: 77,
                            primary_position=pos)
        assert te.tier_label(p) == talent_tier(77, pos)


def test_screens_ask_the_shared_scale():
    """No screen keeps its own table of tier names."""
    import re
    folder = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "native_ui", "screens")
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".py"):
            continue
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            src = fh.read()
        for body in re.findall(
                r"def _?tier_label\(.*?(?=\n(?:def |    def |class )|\Z)",
                src, re.S):
            assert "talent_tier" in body, name


def test_projected_pick_shows_its_slot_not_a_rating():
    import trade_engine as te
    from game_classes import DraftPick
    pick = DraftPick(2027, 1, "Boston Bruins", "Boston Bruins")
    pick.projected_overall = 5
    assert "proj. #5" in te.asset_label(pick)


def test_lightweight_anchors_at_fresh_means():
    fresh = dict(strength=sb.LIGHTWEIGHT_REF_STRENGTH,
                 top15=sb.LIGHTWEIGHT_REF_TOP15,
                 offensive=sb.LIGHTWEIGHT_REF_OFFENSIVE,
                 defensive=sb.LIGHTWEIGHT_REF_DEFENSIVE,
                 fatigue=sb.LIGHTWEIGHT_REF_FATIGUE)
    assert abs(sb.lightweight_league_correction(fresh)) < 1e-9
    assert 75.0 < sb.LIGHTWEIGHT_TALENT_CENTER < 77.0
    assert 2.3 < sb.LIGHTWEIGHT_BASE_GOALS < 2.8  # 2026-12-29 retarget
    # Pre-deflation save ctx recentres DOWN (symmetric clamp), not up.
    old = dict(strength=0.776, top15=80.75, offensive=0.396,
               defensive=0.339, fatigue=1.049)
    assert sb.lightweight_league_correction(old) < -0.5


def test_star_weight_centre():
    # Rank ratios preserved; absolute weight sane at new star level.
    star = sb.star_scoring_weight(88, shooting=86, passing=86,
                                  offensive_awareness=86)
    depth = sb.star_scoring_weight(72, shooting=68, passing=68,
                                   offensive_awareness=68)
    assert 2.0 < star / depth < 4.5


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)


def test_generational_talent_keeps_the_name_just_below_95():
    from types import SimpleNamespace
    from attribute_composites import talent_tier_for_player

    def label(ovr, gen):
        return talent_tier_for_player(SimpleNamespace(
            overall_rating=lambda: ovr, primary_position="C",
            generational=gen))
    assert label(93, True) == "Generational"
    assert label(93, False) == "Superstar"
    assert label(95, False) == "Generational"
    assert label(91, True) == "Superstar"
