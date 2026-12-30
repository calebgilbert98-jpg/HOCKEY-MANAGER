"""Structural pass10 laneB guards: spatial NZ loose geometry
(NZLOOSE_V2 intercept/support/gather) + bulk PP stability form.

Repeat class: spatial NZ dwell excess is loose-puck race
geometry (tail-chase target, one stale chaser, crawl steering,
anti-bees separation, flat contested gather), not a slider.
Default legacy-exact; verdict qa_struct10_laneB/REPORT.md
(PREREG pre-registered good-enough bands, per-set confirm+
held-out n=144 multivariate, joint ship or nothing).
"""
import math
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from simulation import GameSim
from spatial_hockey_engine import SpatialHockeySim as S


def test_defaults_pin_verdict():
    # PASS10_VERDICT_PIN: updated only with pass10 per-set verdict.
    assert S.NZLOOSE_V2 == 0
    assert S.CTX_PP == 1.65
    assert S.FREEZE_BASE == 0.30
    assert GameSim.BACKGROUND_PENALTY_MULT == 0.85
    assert GameSim.PP_VOLUME_MODIFIER == 1.75
    assert GameSim.ICING_PRESSURE_COEF == 0.0
    assert GameSim.PASS_DEFLECT_OG_P == 0.0
    assert GameSim.NZ_TRANSIT_CHAIN == 0


class _Stub:
    _nz_loose_live = S._nz_loose_live
    _nz_chase_target = S._nz_chase_target
    _nz_loose_support = S._nz_loose_support
    _nz_loose_reassign = S._nz_loose_reassign

    def __init__(self, puck_x=0.0, puck_y=10.0, vx=20.0, vy=0.0,
                 mode="loose", flight=None, carrier=None):
        self.puck_x, self.puck_y = puck_x, puck_y
        self.puck_vx, self.puck_vy = vx, vy
        self.puck_mode, self._flight = mode, flight
        self.carrier = carrier
        self._men = {"home": [], "away": []}

    def on_ice(self, side):
        return self._men[side]


def _agent(x, y, job="support", side="home", role="C"):
    return SimpleNamespace(x=x, y=y, job=job, side=side, role=role,
                           changing=False, cover_pid="x", priority=1.0)


def test_nz_loose_live_gating():
    assert _Stub()._nz_loose_live()
    assert not _Stub(puck_x=40.0)._nz_loose_live()          # territorial
    assert not _Stub(carrier=object())._nz_loose_live()     # possessed
    assert _Stub(mode="flight", flight={"receiver": None,
                 "kind": "chip"})._nz_loose_live()
    assert not _Stub(mode="flight", flight={"receiver": object(),
                     "kind": "pass"})._nz_loose_live()      # pass flight
    assert not _Stub(mode="faceoff")._nz_loose_live()


def test_intercept_target_geometry():
    # Flight: skate to landing spot, not tail-chase.
    st = _Stub(mode="flight", flight={"receiver": None, "kind": "chip",
                                      "tx": 2.0, "ty": 35.0})
    assert st._nz_chase_target(_agent(-20, 0)) == (2.0, 35.0)
    # Loose sliding puck: friction integral, lead < v*tau, > 0.25s lead
    # for a distant chaser, clamped to rink.
    st = _Stub(puck_x=0.0, vx=30.0)
    tx, ty = st._nz_chase_target(_agent(-25, 10))
    assert 0.25 * 30.0 < tx < 30.0 * 0.9
    st = _Stub(puck_x=24.0, puck_y=39.0, vx=80.0, vy=80.0)
    tx, ty = st._nz_chase_target(_agent(0, 0))
    assert tx <= 97.0 and ty <= 40.0


def test_support_assignment_nearest_and_cap():
    st = _Stub()
    chaser = _agent(5, 10, job="chase")
    near = _agent(12, 10)
    far = _agent(-30, 10)
    st._nz_loose_support("home", [chaser, far, near])
    assert near.job == "chase2" and near.cover_pid is None
    assert far.job == "support" and chaser.job == "chase"
    assert st._nzloose_support_count == 1
    # Beyond 34ft: no support convergence.
    st2 = _Stub()
    far2 = _agent(40, 10)
    st2._nz_loose_support("home", [_agent(5, 10, job="chase"), far2])
    assert far2.job == "support"
    # Territorial loose: no assignment.
    st3 = _Stub(puck_x=60.0)
    near3 = _agent(62, 10)
    st3._nz_loose_support("home", [_agent(58, 10, job="chase"), near3])
    assert near3.job == "support"


def test_reassign_nearest_chases_second_supports():
    st = _Stub()
    a, b, c = _agent(20, 10), _agent(4, 10), _agent(10, 10)
    g = _agent(1, 10, role="G")
    st._men["home"] = [a, b, c, g]
    st._nz_loose_reassign()
    assert b.job == "chase" and c.job == "chase2"
    assert a.job == "support" and g.job == "support"
    # Puck moves: identity follows arrival, stale chaser releases.
    st.puck_x = 22.0
    st._nz_loose_reassign()
    assert a.job == "chase" and b.job in ("chase2", "support")
