"""Structural pass7 laneA permanent guards: narrowed chain0 hold.

Repeat class: spatial A/G emergent-but-low (pass6 C pooled 1.173
FAIL vs 1.28, bulk emergent 1.594 shipped -- parity gap is spatial
goal shape); pass6 H hold ate SOG volume (26.06 breach) holding
chain1 carriers who already had an assist touch booked. Pass7:
Hn chain0-only first-touch hold, HnS volume-preserving support-
open gate, C+Hn(S) candidate. Distributions + verdict:
qa_struct7_laneA/REPORT.md (PREREG.md pre-registered).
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
    # Updated only with the pass7 confirm+held-out verdict.
    assert SpatialHockeySim.GOALSHAPE_TRAILER_V2 is False
    assert SpatialHockeySim.GOALSHAPE_HOLD_V2 is False
    assert SpatialHockeySim.GOALSHAPE_SEQ_V2 is False
    assert SpatialHockeySim.GOALSHAPE_HOLD_CHAIN0_V2 is False
    assert SpatialHockeySim.GOALSHAPE_HOLD_SUPPORT_V2 is False


def test_hn_chain0_only():
    sim = _mk()
    sim.GOALSHAPE_HOLD_CHAIN0_V2 = True
    c = _home(sim, "LW")
    mates = [a for a in sim.on_ice("home") if a is not c]
    sim._gain_kind = "loose"; sim._gain_t = sim.t
    sim._last_save_side = None
    sim._assist_chain = []
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is True
    # Chain1: one assist touch already booked -- Hn exempts (the
    # pass6 H volume cost), legacy H would have held.
    sim._assist_chain = [mates[0]]
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is False
    sim.GOALSHAPE_HOLD_CHAIN0_V2 = False
    sim.GOALSHAPE_HOLD_V2 = True
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is True  # legacy H chain<2 unchanged


def test_hns_support_open_gate():
    sim = _mk()
    sim.GOALSHAPE_HOLD_CHAIN0_V2 = True
    sim.GOALSHAPE_HOLD_SUPPORT_V2 = True
    c = _home(sim, "LW")
    mates = [a for a in sim.on_ice("home") if a is not c]
    opps = sim.on_ice("away")
    d = sim._dir("home")
    sim._assist_chain = []
    sim._gain_kind = "loose"; sim._gain_t = sim.t
    sim._last_save_side = None
    # All support covered / outside OZ: no hold (volume preserved).
    for m in mates:
        m.x, m.y = d * 60.0, 30.0
    for o in opps:
        o.x, o.y = d * 60.0, 30.0
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates,
                                   opps=opps)
    assert hold is False
    # One open OZ support mate: hold fires.
    mates[0].x, mates[0].y = d * 68.0, -10.0
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates,
                                   opps=opps)
    assert hold is True
    # Support gate off: covered support still holds (Hn alone).
    sim.GOALSHAPE_HOLD_SUPPORT_V2 = False
    mates[0].x, mates[0].y = d * 60.0, 30.0
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates,
                                   opps=opps)
    assert hold is True


def test_hn_exemptions_retained():
    sim = _mk()
    sim.GOALSHAPE_HOLD_CHAIN0_V2 = True
    c = _home(sim, "LW")
    mates = [a for a in sim.on_ice("home") if a is not c]
    sim._assist_chain = []; sim._last_save_side = None
    sim._gain_kind = "loose"; sim._gain_t = sim.t
    hold, _ = sim._goalshape_gates(c, 70.0, 20.0, 0.3, mates)
    assert hold is False  # prime slot look shoots
    sim._gain_kind = "pass"
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is False  # pass reception is not first-touch loose
    sim._gain_kind = "loose"; sim._gain_t = sim.t - 3.0
    hold, _ = sim._goalshape_gates(c, 60.0, 40.0, 0.8, mates)
    assert hold is False  # stale gain, window closed


def test_no_xg_slider_in_goalshape_paths():
    src = inspect.getsource(SpatialHockeySim._goalshape_gates)
    assert "_shot_probability" not in src
    assert "xg" not in src.lower()
