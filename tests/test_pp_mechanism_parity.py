"""PP mechanism pricing constants (2026-12-28).

These tests check the shared prices and the shoot multiplier only. They do
NOT measure PP% in either engine, so they can't prove the two agree.

Audit: spatial PP 11-17%, SH goals ~= PPG, assists spatial < bulk.
Measured paired seeds 1000-1031 (n=32): PPO 2.55/tg, PP% 16.6,
PPG 0.422/tg, SHG 0.297/tg, A/G 1.18, PPA/PPG 1.63 vs bulk
prices PPO ~2.85, conversion 0.225, PPG ~0.60, SH ~0.03/tg.
Root: PP multi-priced (shoot volume 3.4x AND xG 1.55x) while PK
carriers rushed/shot at near-EV rates and the clear often was not
even in the choice set. Fix: one shared target definition in
scoring_balance; spatial prices by volume (PK clear-first, shoot
only breakaway) and PP quality once in xG.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spatial_hockey_engine import SpatialHockeySim
import scoring_balance as sb


def test_shared_targets_are_bulk_prices():
    assert sb.PP_CONVERSION_TARGET_P == sb.LIGHTWEIGHT_PP_BASE_P == 0.235
    # 0.225 -> 0.235 in v0.26.90 (toward NHL PP 21.6%).
    # Bulk SH allocation 0.032/tg over ~2.85 opps ~= 0.011/opp.
    assert 0.008 <= sb.SH_GOALS_PER_PK_OPP_TARGET <= 0.016


def test_shoot_pricing_order_pk_ev_pp():
    m = SpatialHockeySim.special_teams_shoot_mult
    assert m(-1, prime=False, ahead=2, u=40) < 0.15
    assert m(-1, prime=True, ahead=1, u=60) < 0.35
    # True breakaway keeps the real SH chance.
    assert m(-1, prime=True, ahead=0, u=60) > 0.7
    assert m(0) == 1.0
    assert 1.8 < m(1) < 3.0  # volume up, not old 3.4x multi-price


def test_pp_quality_priced_once():
    # xG premium exists but shoot volume no longer stacks 3.4x on it.
    assert 1.6 <= SpatialHockeySim.CTX_PP <= 2.0
    assert SpatialHockeySim.special_teams_shoot_mult(1) < 3.4
