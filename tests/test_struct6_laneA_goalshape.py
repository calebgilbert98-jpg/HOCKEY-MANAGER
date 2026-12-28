"""Structural pass6 laneA permanent guards: spatial goal shape.

Repeat class: A/G emergent-but-low (pooled 1.125 vs 1.28) from
solo/loose first-touch EV goals, with support-pricing attempts
(pass5 S) eating shot volume/offsides. Mechanisms are arrival
geometry (T), hold timing (H), second-touch sequence (C) -- no
xG/shoot-probability slider. Distributions + verdict:
qa_struct6_laneA/REPORT.md (PREREG.md pre-registered). Flag
defaults below pin the shipped verdict.
"""
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim


class _P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos
        self.full_name = "P%d" % i
        self.overall = ovr; self.skating = ovr; self.shooting = ovr
        self.defense = ovr; self.puck_control = ovr; self.faceoffs = ovr
        self.goaltending = ovr; self.rebound_control = ovr
        self.jersey_number = i % 90 + 1
        self.hockey_iq = ovr; self.discipline = ovr


class _T:
    def __init__(self, name, base):
        self.team_name = name; self.roster = []; self.lineup = {}
        self.tactics = {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = _P(i, role); i += 1; self.roster.append(p)
                self.lineup["F%d_%s" % (ln, role)] = p
        for ln in range(1, 4):
            for role, key in (("LD", "D%d_L" % ln), ("RD", "D%d_R" % ln)):
                p = _P(i, role); i += 1; self.roster.append(p)
                self.lineup[key] = p
        g = _P(i, "G"); self.roster.append(g); self.lineup["G1"] = g
        g2 = _P(i + 1, "G"); self.roster.append(g2); self.lineup["G2"] = g2


def _mk(seed=1000):
    return SpatialHockeySim(_T("Home", 0), _T("Away", 100), seed=seed,
                            record_stats=False)


def _home(sim, role="C"):
    return next(a for a in sim.agents
                if a.side == "home" and a.role == role)


def test_goalshape_defaults_pin_verdict():
    # Updated only with the pass6 confirm+held-out verdict.
    assert SpatialHockeySim.GOALSHAPE_TRAILER_V2 is False
    assert SpatialHockeySim.GOALSHAPE_HOLD_V2 is False
    assert SpatialHockeySim.GOALSHAPE_SEQ_V2 is False


def test_trailer_arrival_geometry():
    sim = _mk()
    sim.GOALSHAPE_TRAILER_V2 = True
    d = sim._dir("home")
    carrier = _home(sim, "LW")
    carrier.on_ice = True
    carrier.x, carrier.y = d * 60.0, 24.0
    sim.carrier = carrier
    sim.puck_x, sim.puck_y = carrier.x, carrier.y
    sim._assist_chain = []
    men = sim.on_ice("home")
    for a in men:
        a.job = "slot_support"
    trailer = sim._trailer_arrival("home", men)
    assert trailer is not None and trailer is not carrier
    assert abs(abs(trailer.tx) - 68.0) < 0.01
    assert trailer.ty == -10.0  # weak side vs puck at +24
    assert trailer.job == "weak_side_trailer"
    # Two chain touches already: no override (shape already made).
    mates = [a for a in men if a is not carrier][:2]
    sim._assist_chain = mates
    assert sim._trailer_arrival("home", men) is None
    # Carrier outside OZ: no deep trailer (offside guard).
    sim._assist_chain = []
    carrier.x = d * 10.0
    assert sim._trailer_arrival("home", men) is None


def test_hold_gate_exemptions():
    sim = _mk()
    sim.GOALSHAPE_HOLD_V2 = True
    c = _home(sim, "LW")
    mates = [a for a in sim.on_ice("home") if a is not c]
    sim._assist_chain = []
    sim._gain_kind = "loose"; sim._gain_t = sim.t
    sim._last_save_side = None
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is True
    # Prime slot look shoots: exempt.
    hold, _ = sim._goalshape_gates(c, 70.0, 20.0, 0.3, mates)
    assert hold is False
    # Pass reception is not first-touch loose: exempt.
    sim._gain_kind = "pass"
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is False
    # Stale gain: hold window closed.
    sim._gain_kind = "loose"; sim._gain_t = sim.t - 3.0
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is False


def test_seq_gate_screen_and_chain():
    sim = _mk()
    sim.GOALSHAPE_SEQ_V2 = True
    c = _home(sim, "LD")
    mates = [a for a in sim.on_ice("home") if a is not c]
    d = sim._dir("home")
    for m in mates:
        m.x, m.y = d * 40.0, 30.0  # nobody screening the net
    sim._assist_chain = [mates[0]]
    sim._gain_kind = "pass"; sim._gain_t = sim.t
    _, seq = sim._goalshape_gates(c, 34.0, 55.0, 0.4, mates)
    assert seq is True
    # Screen mate at the net: point shot is the play, gate off.
    mates[1].x, mates[1].y = d * 82.0, 2.0
    _, seq = sim._goalshape_gates(c, 34.0, 55.0, 0.4, mates)
    assert seq is False
    # Chain 0 or 2: sequence read does not apply.
    mates[1].x, mates[1].y = d * 40.0, 30.0
    sim._assist_chain = []
    _, seq = sim._goalshape_gates(c, 34.0, 55.0, 0.4, mates)
    assert seq is False


def test_no_xg_slider_in_goalshape_paths():
    for fn in (SpatialHockeySim._trailer_arrival,
               SpatialHockeySim._goalshape_gates):
        src = inspect.getsource(fn)
        assert "_shot_probability" not in src
        assert "xg" not in src.lower()
