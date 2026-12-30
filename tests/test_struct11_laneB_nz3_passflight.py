"""Structural pass11 laneB guards: NZLOOSE_V3 tag-up-aware
gather (tag-up/support clamp + winner hold) + PASSFLIGHT_V3
pass-flight geometry (distance-scaled speed, flight-time
lead, swept/target-plane reception resolve).

Repeat classes: mode2 gather crosses with support ahead of
puck (offsides 3.20/3.47 pass10); NZ pass-flight 113s class
is missed-pass t>2.2 timeout tail (123 misses/game diag).
Defaults legacy-exact; verdict qa_struct11_laneB/REPORT.md.
"""
import math
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim as S


def test_defaults_pin_verdict():
    # PASS11_VERDICT_PIN: updated only with pass11 per-set verdict.
    assert S.NZLOOSE_V3 == 0
    assert S.PASSFLIGHT_V3 == 0
    assert S.NZLOOSE_V2 == 0
    # 1.65 since PP mechanism parity (07580ad): PP quality priced
    # once here, shoot volume 2.1x (was 3.4x x 1.55 multi-priced);
    # test_pp_mechanism_parity pins the 1.6-2.0 band.
    assert S.CTX_PP == 1.65
    assert S.FREEZE_BASE == 0.30


class _Stub:
    _nz_loose_live = S._nz_loose_live
    _nz3_offenders = S._nz3_offenders
    _nz3_tagup_target = S._nz3_tagup_target
    _nz3_hold_step = S._nz3_hold_step
    _pf_pass_form = S._pf_pass_form
    _pf_flight_resolve = S._pf_flight_resolve
    _pf_gain_or_offside = S._pf_gain_or_offside
    _seg_dist = staticmethod(S._seg_dist)

    def __init__(self, puck_x=0.0, puck_y=0.0, carrier=None):
        self.puck_x, self.puck_y = puck_x, puck_y
        self.puck_vx = self.puck_vy = 0.0
        self.puck_mode, self._flight = "loose", None
        self.carrier = carrier
        self.t = 100.0
        self._gain_t = 99.8
        self._men = {"home": [], "away": []}
        self.gained = []
        self.whistles = []

    def on_ice(self, side):
        return self._men[side]

    def _dir(self, side):
        return 1.0 if side == "home" else -1.0

    def _gain(self, a, kind="loose"):
        self.gained.append((a, kind))

    def _whistle_offside(self, side):
        self.whistles.append(side)


def _agent(x, y=0.0, job="support", side="home", role="C",
           vx=0.0, vy=0.0, pid=1):
    return SimpleNamespace(x=x, y=y, tx=x, ty=y, job=job, side=side,
                           role=role, vx=vx, vy=vy, pid=pid,
                           changing=False, cover_pid=None, priority=1.0)


def test_tagup_target_offender_and_clamp():
    st = _Stub(puck_x=10.0)
    off = _agent(35.0, 5.0)                    # ahead of line, puck NZ
    assert st._nz3_tagup_target(off)
    assert off.tx == 23.5 and off.ty == 5.0    # skate back, lane kept
    # Support target held onside while puck not in OZ.
    sup = _agent(20.0); sup.tx = 45.0
    assert st._nz3_tagup_target(sup) and sup.tx == 24.0
    # Puck in OZ: no clamp/tag-up (possession established).
    st2 = _Stub(puck_x=40.0)
    deep = _agent(50.0); deep.tx = 60.0
    assert not st2._nz3_tagup_target(deep) and deep.tx == 60.0
    # Onside target untouched.
    st3 = _Stub(puck_x=0.0)
    ok = _agent(10.0); ok.tx = 22.0
    assert not st3._nz3_tagup_target(ok) and ok.tx == 22.0
    # Away side mirrored.
    sta = _Stub(puck_x=-10.0)
    offa = _agent(-35.0, side="away")
    assert sta._nz3_tagup_target(offa) and offa.tx == -23.5


def test_offenders_definition():
    st = _Stub()
    ahead = _agent(30.0, pid=2)
    tagging = _agent(30.0, vx=-8.0, pid=3)     # skating back: nullified
    onside = _agent(24.0, pid=4)
    carrier = _agent(20.0, pid=5)
    st._men["home"] = [ahead, tagging, onside, carrier]
    offs = st._nz3_offenders("home", exclude=carrier)
    assert offs == [ahead]


def test_winner_hold_arm_clamp_release():
    carrier = _agent(18.0, pid=5); carrier.tx = 60.0
    st = _Stub(puck_x=18.0, carrier=carrier)
    mate = _agent(32.0, pid=2)
    st._men["home"] = [carrier, mate]
    st._nz3_hold_step()
    assert st._nz3_hold_arm_count == 1
    assert carrier.tx == 23.0                  # hold at line
    # Mate tags up -> release, carrier free.
    mate.x = 24.0; carrier.tx = 60.0; st.t += 0.5
    st._nz3_hold_step()
    assert st._nz3_hold is None and carrier.tx == 60.0
    # No re-arm on same gain.
    mate.x = 32.0
    st._nz3_hold_step()
    assert st._nz3_hold_arm_count == 1
    # Timeout release.
    st2 = _Stub(puck_x=18.0, carrier=carrier)
    carrier.tx = 60.0
    st2._men["home"] = [carrier, _agent(32.0, pid=2)]
    st2._nz3_hold_step()
    assert carrier.tx == 23.0
    st2.t += 2.0; carrier.tx = 60.0
    st2._nz3_hold_step()
    assert st2._nz3_hold is None and carrier.tx == 60.0
    # No offenders / DZ gain / stale gain: no arm.
    for kw, mx, gt in ((dict(), 20.0, 99.8), (dict(), 32.0, 90.0)):
        c2 = _agent(18.0, pid=5)
        stx = _Stub(puck_x=18.0, carrier=c2)
        stx._gain_t = gt
        stx._men["home"] = [c2, _agent(mx, pid=2)]
        stx._nz3_hold_step()
        assert getattr(stx, "_nz3_hold", None) is None


def test_pass_form_speed_and_lead():
    st = _Stub()
    st.PASSFLIGHT_V3 = 1
    c = _agent(0.0)
    short = _agent(10.0, vx=20.0)
    speed, lead = st._pf_pass_form(c, short)
    assert speed == 49.5                        # 44+.55*10
    assert lead[0] > 10.0                       # led in stride
    long_ = _agent(60.0, vx=25.0)
    speed2, lead2 = st._pf_pass_form(c, long_)
    assert speed2 == 68.0                       # capped
    assert lead2[0] - 60.0 <= 18.0              # lead displacement cap
    st.PASSFLIGHT_V3 = 2
    speed3, _ = st._pf_pass_form(c, _agent(60.0))
    assert speed3 == 78.0
    speed4, _ = st._pf_pass_form(c, _agent(5.0))
    assert speed4 == 52.0                       # floor


def test_flight_resolve_swept_plane_miss():
    recv = _agent(30.0, 0.0, pid=7)
    fl = {"tx": 30.0, "ty": 0.0, "t": 0.5, "puck_u0": 0.0,
          "recv_u0": 20.0}
    # Swept: puck segment passes within 4ft though endpoints far.
    st = _Stub(puck_x=34.0, puck_y=3.0)
    st.puck_vx = 60.0
    assert st._pf_flight_resolve(fl, recv, 26.0, 3.0)
    assert st.gained == [(recv, "pass")]
    # Plane gain: past lead point, receiver within legacy 9ft.
    st = _Stub(puck_x=33.0, puck_y=6.0)
    st.puck_vx = 60.0
    assert st._pf_flight_resolve(fl, recv, 31.0, 6.0)
    assert st.gained == [(recv, "pass")]
    # Plane miss: past lead point, receiver far -> loose now,
    # velocity damped, no 2.2s timeout tail.
    st = _Stub(puck_x=33.0, puck_y=20.0)
    st.puck_vx = 60.0
    assert st._pf_flight_resolve(fl, recv, 31.0, 20.0)
    assert st.puck_mode == "loose" and st._flight is None
    assert st.puck_vx == 36.0 and not st.gained
    # Before plane: unresolved.
    st = _Stub(puck_x=20.0, puck_y=20.0)
    st.puck_vx = 60.0
    assert not st._pf_flight_resolve(fl, recv, 18.0, 20.0)
    # Offside reception still whistles (legacy check identical).
    st = _Stub(puck_x=33.0, puck_y=6.0)
    st.puck_vx = 60.0
    fl_off = dict(fl, puck_u0=10.0, recv_u0=28.0)
    assert st._pf_flight_resolve(fl_off, recv, 31.0, 6.0)
    assert st.whistles == ["home"] and not st.gained
