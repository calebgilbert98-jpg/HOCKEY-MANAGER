"""Regression (2026-12-24 lightweight decline lane): league-relative
recentering of lightweight goal expectation.

Root: dressed NHL pool dilutes ~8 ovr over 5 soak years (seed404
top15 81.0 -> 72.7, strength .785 -> .596) while goalies are
retained (defensive_reduction .322 -> .220); absolute anchors
penalised dilution twice, GPG/tm fell 2.12 -> 1.85, SV .939.
Recentering adds back league-mean drift vs fresh references and
must: be ~0 for a fresh league, ~+0.83 for seed404-2031, preserve
team-vs-league spreads, and degrade to 0 without a league/context.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scoring_balance as sb

# RE-ANCHOR 2026-12-24: refs at post-deflation fresh means; diluted
# state scaled by the same -4/-3 shift (top15 72.7 -> 68.7 etc.).
FRESH = dict(strength=0.645, top15=75.88, offensive=0.330,
             defensive=0.290, fatigue=1.032)
SEED404_2031 = dict(strength=0.465, top15=68.7, offensive=0.258,
                    defensive=0.171, fatigue=0.994)


def test_fresh_league_correction_is_zero():
    assert abs(sb.lightweight_league_correction(FRESH)) < 1e-9
    assert abs(sb.lightweight_fatigue_recenter(FRESH) - 1.0) < 1e-9


def test_diluted_league_correction_restores_expectation():
    corr = sb.lightweight_league_correction(SEED404_2031)
    # Slope 2.5 -> 2.2 (2026-12-29 parity) scales the correction.
    assert abs(corr - 0.83) < 0.05, corr
    assert 1.03 < sb.lightweight_fatigue_recenter(SEED404_2031) < 1.05


def test_missing_context_is_legacy_behaviour():
    assert sb.lightweight_league_correction(None) == 0.0
    assert sb.lightweight_league_correction({}) == 0.0
    assert sb.lightweight_fatigue_recenter(None) == 1.0
    assert sb.lightweight_fatigue_recenter({"fatigue": 0}) == 1.0


def test_correction_is_clamped():
    degenerate = dict(strength=0.5, top15=40.0, offensive=0.0,
                      defensive=-0.85, fatigue=0.90)
    assert sb.lightweight_league_correction(degenerate) == 1.10
    inflated = dict(strength=1.0, top15=95.0, offensive=0.4,
                    defensive=0.7, fatigue=1.10)
    # RE-ANCHOR: symmetric clamp so pre-deflation saves recentre down.
    assert sb.lightweight_league_correction(inflated) == -1.10


def test_kill_switch():
    old = sb.LIGHTWEIGHT_LEAGUE_RECENTER
    try:
        sb.LIGHTWEIGHT_LEAGUE_RECENTER = False
        assert sb.lightweight_league_correction(SEED404_2031) == 0.0
        assert sb.lightweight_fatigue_recenter(SEED404_2031) == 1.0
    finally:
        sb.LIGHTWEIGHT_LEAGUE_RECENTER = old


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
