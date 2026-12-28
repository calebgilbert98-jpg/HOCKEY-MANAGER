"""Structural pass8 laneA permanent guards: arrival-timed second
touch (AT) + point-sequence timing (PS).

Repeat class: spatial A/G emergent-but-low; pass7 CHn pooled
1.272 FAIL vs 1.28, paired +.072, SOG cost ~-1.2. Hn leaked:
blind delay, no pass boost, gain-age expired during delay, hold
fired with nobody arriving. Pass8: hold only when trailer/point
arrival creates the second touch, delay timed to ETA, feed
forced to trailer; PS screen-arrival/partner-open point timing.
Distributions + verdict: qa_struct8_laneA/REPORT.md
(PREREG.md pre-registered before arms).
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


def _setup(sim):
    """Carrier LW low strong side; mates/opps parked far/covered
    unless a test places an arrival. Home attacks +x in period 1
    if _dir(home)>0 else mirrored via d."""
    sim.GOALSHAPE_ARRIVAL_V2 = True
    c = next(a for a in sim.agents
             if a.side == "home" and a.role == "LW")
    mates = [a for a in sim.on_ice("home") if a is not c]
    opps = sim.on_ice("away")
    d = sim._dir("home")
    sim.puck_y = 20.0
    c.x, c.y = d * 62.0, 24.0
    for m in mates:  # deep / far: no arrival qualifies
        m.x, m.y = d * 0.0, 35.0
        m.job = "anchor"
    for o in opps:
        o.x, o.y = d * 80.0, 0.0
    sim._assist_chain = []
    sim._gain_kind = "loose"; sim._gain_t = sim.t
    sim._last_save_side = None
    sim._gs_arrival = None
    return c, mates, opps, d


def test_defaults_pin_verdict():
    # Updated only with the pass8 confirm+held-out verdict.
    assert SpatialHockeySim.GOALSHAPE_ARRIVAL_V2 is False
    assert SpatialHockeySim.GOALSHAPE_POINTSEQ_V2 is False
    assert SpatialHockeySim.GOALSHAPE_HOLD_CHAIN0_V2 is False
    assert SpatialHockeySim.GOALSHAPE_SEQ_V2 is False


def test_no_arrival_no_hold():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None  # volume preserved: shoot as baseline


def test_arrived_trailer_feeds():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 68.0, -10.0  # at weak-side slot target, open
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "feed" and g["trailer"] is tr
    assert g["eta"] <= 0.45


def test_arriving_trailer_holds_covered_rejects():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 50.0, -10.0  # 18ft from slot: ETA ~0.85s
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "hold" and 0.45 < g["eta"] <= 1.4
    # Covered now AND at target: no hold into coverage.
    for o in opps:
        o.x, o.y = d * 59.0, -10.0
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None


def test_chain1_immediate_only_and_prime_exempt():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 50.0, -10.0
    sim._assist_chain = [mates[0]]  # chain1: arriving != hold
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None
    tr.x, tr.y = d * 68.0, -10.0  # arrived: immediate feed chain2
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "feed"
    sim._assist_chain = []
    g = sim._arrival_gates(c, 70.0, 20.0, 0.3, mates, opps=opps)
    assert g["mode"] is None  # prime slot look shoots


def test_arrival_window_survives_gain_age():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 68.0, -10.0
    sim._gain_t = sim.t - 3.0  # stale gain: window closed
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None
    sim._gs_arrival = {"pid": c.pid, "until": sim.t + 0.5}
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "feed"  # live arrival window re-opens read


def test_ps_partner_open_vs_covered_and_screen_hold():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    sim.GOALSHAPE_ARRIVAL_V2 = False
    sim.GOALSHAPE_POINTSEQ_V2 = True
    pt = next(a for a in sim.on_ice("home") if a.role == "LD")
    mates = [a for a in sim.on_ice("home") if a is not pt]
    pt.x, pt.y = d * 38.0, 16.0
    for m in mates:
        m.x, m.y = d * 0.0, 35.0; m.job = "anchor"
    partner = next(m for m in mates if m.role == "RD")
    partner.x, partner.y = d * 38.0, -16.0
    for o in opps:
        o.x, o.y = d * 80.0, 0.0
    sim._assist_chain = [mates[0]]
    sim._gain_kind = "pass"; sim._gain_t = sim.t
    sim.puck_y = 16.0
    g = sim._arrival_gates(pt, 38.0, 55.0, 0.3, mates, opps=opps)
    assert g["mode"] == "ps_seq"  # partner open: D-to-D
    for o in opps:  # partner covered, no screen arrival
        o.x, o.y = d * 38.0, -16.0
    g = sim._arrival_gates(pt, 38.0, 55.0, 0.3, mates, opps=opps)
    assert g["mode"] is None  # shoot as baseline, volume kept
    fwd = next(m for m in mates if m.role == "C")
    fwd.x, fwd.y = d * 68.0, 0.0  # 16ft from net-front: ETA ~0.76
    g = sim._arrival_gates(pt, 38.0, 55.0, 0.3, mates, opps=opps)
    assert g["mode"] == "ps_screen_hold" and g["eta"] > 0.30


def test_no_xg_slider_in_arrival_paths():
    for fn in (SpatialHockeySim._arrival_gates,
               SpatialHockeySim._arrival_read,
               SpatialHockeySim._screen_arrival_eta):
        src = inspect.getsource(fn)
        assert "_shot_probability" not in src
        assert "xg" not in src.lower()
