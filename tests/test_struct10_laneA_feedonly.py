"""Structural pass10 laneA permanent guards: ATF feed-only AT.

Repeat class: spatial A/G mechanism real but volume cost shipped
past guardrails (pass8 ATPS pooled A/G 1.348, dSOG -2.04, breach
both sets => ship nothing). AT alone was volume-preserving in arms
(dA/G +.127, dSOG -0.10, n=48) but Jacobian-only, not shippable.
Pass9: AT alone sole candidate, confirm n=64 seeds 41000 + held-out
n=64 seeds 42000 (fresh/unused), pooled primaries + multivariate
level/delta guardrails EVERY set; ship only if all pass per-set.
Pass10: ATF feed-only (ETA<=1.0 feed, never hold), confirm 51000 +
held-out 52000 fresh, bands retained un-widened (PREREG amendment:
near-miss is not justification). Verdict: qa_struct10_laneA/REPORT.md.
"""
import importlib.util
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim

from _harness_guard import require_harness
require_harness(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "qa_struct10_laneA", "evaluate.py"),
    "qa_struct10_laneA/evaluate.py")
_spec = importlib.util.spec_from_file_location(
    "struct10_evaluate",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "qa_struct10_laneA", "evaluate.py"))
ev = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ev)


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
    """ATF alone: ARRIVAL_FEED on, AT/PS/other goalshape off."""
    for f in ("GOALSHAPE_TRAILER_V2", "GOALSHAPE_HOLD_V2",
              "GOALSHAPE_SEQ_V2", "GOALSHAPE_HOLD_CHAIN0_V2",
              "GOALSHAPE_HOLD_SUPPORT_V2", "GOALSHAPE_POINTSEQ_V2",
              "GOALSHAPE_ARRIVAL_V2"):
        setattr(sim, f, False)
    sim.GOALSHAPE_ARRIVAL_FEED_V2 = True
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
    # Updated only with the pass10 confirm+held-out verdict.
    assert SpatialHockeySim.GOALSHAPE_ARRIVAL_FEED_V2 is False
    assert SpatialHockeySim.GOALSHAPE_ARRIVAL_V2 is False
    assert SpatialHockeySim.GOALSHAPE_POINTSEQ_V2 is False


def test_atf_no_arrival_no_hold_ps_inert():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None  # baseline decision, volume preserved
    pt = next(a for a in sim.on_ice("home") if a.role == "LD")
    pmates = [a for a in sim.on_ice("home") if a is not pt]
    pt.x, pt.y = d * 38.0, 16.0
    partner = next(m for m in pmates if m.role == "RD")
    partner.x, partner.y = d * 38.0, -16.0
    sim._assist_chain = [pmates[0]]
    sim._gain_kind = "pass"; sim._gain_t = sim.t
    g = sim._arrival_gates(pt, 38.0, 55.0, 0.3, pmates, opps=opps)
    assert g["mode"] not in ("ps_seq", "ps_screen_hold", "hold")


def test_atf_feed_window_never_hold_covered_reject():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 68.0, -10.0  # arrived at slot: feed
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "atf_feed" and g["trailer"] is tr
    tr.x, tr.y = d * 50.0, -10.0  # ETA ~0.84: AT held, ATF feeds
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "atf_feed" and 0.45 < g["eta"] <= 1.0
    tr.x, tr.y = d * 42.0, -10.0  # ETA >1.0: baseline, NEVER hold
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None
    tr.x, tr.y = d * 68.0, -10.0
    for o in opps:  # covered now and at target: no feed into coverage
        o.x, o.y = d * 59.0, -10.0
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None


def test_atf_chain_prime_window_and_at_precedence():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 50.0, -10.0
    sim._assist_chain = [mates[0]]  # chain1 arriving: feed (no delay)
    sim._gain_kind = "pass"; sim._gain_t = sim.t - 2.0  # widened age
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] == "atf_feed"
    sim._assist_chain = [mates[0], mates[1]]  # chain2: already 2 touches
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None
    sim._assist_chain = []; sim._gain_kind = "loose"; sim._gain_t = sim.t
    assert sim._arrival_gates(c, 70.0, 20.0, 0.3, mates,
                              opps=opps)["mode"] is None  # prime shoots
    sim._gain_t = sim.t - 3.0  # stale chain0 gain: no read
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None
    sim._gain_t = sim.t - 2.5  # widened chain0 window (AT: 2.2)
    sim.GOALSHAPE_ARRIVAL_V2 = True  # ATF precedence: feed, not hold
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] == "atf_feed"


def test_no_xg_slider_in_atf_paths():
    for fn in (SpatialHockeySim._arrival_gates,
               SpatialHockeySim._arrival_read):
        src = inspect.getsource(fn)
        assert "_shot_probability" not in src
        assert "xg" not in src.lower()


def _good_set():
    return {"dag": 0.12,
            "levels": {"GPG": 2.95, "SOG": 29.0, "att": 42.0, "ent": 61.0,
                       "ctrl": .49, "NZ": .23, "FO": 46.0, "PPpool": .20,
                       "off": 2.3, "icing": 5.0, "SHg": .45, "SHs": 9.5},
            "deltas": {k: 0.0 for k in ev.DELTAS}}


def test_verdict_ships_only_if_every_bar_passes_both_sets():
    ship, _ = ev.verdict(1.31, 0.13, [_good_set(), _good_set()])
    assert ship
    # Near-miss A/G (pass9 pooled 1.271) does NOT ship: no widening.
    assert not ev.verdict(1.271, 0.13, [_good_set(), _good_set()])[0]
    assert not ev.verdict(1.31, 0.09, [_good_set(), _good_set()])[0]
    for mutate in (
            lambda s: s.update(dag=-0.01),
            lambda s: s["levels"].update(SOG=26.9),
            lambda s: s["levels"].update(att=39.4),
            lambda s: s["levels"].update(PPpool=.29),
            lambda s: s["levels"].update(SHg=.76),
            lambda s: s["levels"].update(NZ=.27),
            lambda s: s["deltas"].update(SOG=-2.01),
            lambda s: s["deltas"].update(att=-3.01),
            lambda s: s["deltas"].update(FO=-3.51),
            lambda s: s["deltas"].update(SHg=.36),
            lambda s: s["deltas"].update(icing=1.11)):
        for idx in (0, 1):
            sets = [_good_set(), _good_set()]
            mutate(sets[idx])
            assert not ev.verdict(1.31, 0.13, sets)[0]
