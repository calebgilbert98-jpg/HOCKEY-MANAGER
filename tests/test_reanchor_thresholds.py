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
from attribute_composites import (TALENT_TIERS, TIER_REPRESENTATIVE_OVR,
                                  talent_tier, tier_proxy_overall)


def test_talent_tiers_reanchored():
    assert [lo for _, lo, _ in TALENT_TIERS] == [88, 84, 80, 76, 0]
    assert talent_tier(88) == "Generational"
    assert talent_tier(84) == "Elite"
    assert talent_tier(80) == "Very good"
    assert talent_tier(76) == "Good"
    assert talent_tier(75) == "Decent"
    # Representative of a tier reads back as that tier (proxy coherence).
    for name, lo, hi in TALENT_TIERS:
        assert talent_tier(TIER_REPRESENTATIVE_OVR[name]) == name
    assert tier_proxy_overall(85) == 86
    assert tier_proxy_overall(70) == 66


def test_trade_engine_mirror_matches():
    import trade_engine as te
    from types import SimpleNamespace
    for ovr, want in ((90, "Generational"), (85, "Elite"),
                      (81, "Very good"), (77, "Good"), (70, "Decent")):
        p = SimpleNamespace(overall_rating=lambda o=ovr: o)
        assert te.tier_label(p) == want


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
