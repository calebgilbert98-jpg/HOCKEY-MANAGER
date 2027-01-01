"""Structural pass11 laneA permanent guards: FS receiver-shoot feed.

Pass10 ATF: pooled A/G 1.301 but datt -6.02/-3.87 both sets, ship
nothing -- receiver re-decide ate attempts. Pass11 FS = ATF feed
read at dose FS45 (chain0, ETA<=0.45) / FS70 (chain0/1, ETA<=0.70)
/ FS100 (chain0/1, ETA<=1.0) + tagged feed receiver shoots prime/
low-to-high on first decision (shoot x10, non-shoot x0.03).
Screen n=24 seeds 60000 selects ONE by prereg rule; confirm 61000 +
held-out 62000 n=64 fresh; pass10 bands retained un-widened.
Verdict: qa_struct11_laneA/REPORT.md.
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
                 "qa_struct11_laneA", "evaluate.py"),
    "qa_struct11_laneA/evaluate.py")
_spec = importlib.util.spec_from_file_location(
    "struct11_evaluate",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "qa_struct11_laneA", "evaluate.py"))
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
    """FS100 alone: FS100 on, ATF/AT/PS/other goalshape off."""
    for f in ("GOALSHAPE_TRAILER_V2", "GOALSHAPE_HOLD_V2",
              "GOALSHAPE_SEQ_V2", "GOALSHAPE_HOLD_CHAIN0_V2",
              "GOALSHAPE_HOLD_SUPPORT_V2", "GOALSHAPE_POINTSEQ_V2",
              "GOALSHAPE_ARRIVAL_V2", "GOALSHAPE_ARRIVAL_FEED_V2",
              "GOALSHAPE_FS45_V2", "GOALSHAPE_FS70_V2"):
        setattr(sim, f, False)
    sim.GOALSHAPE_FS100_V2 = True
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
    # Updated only with the pass11 confirm+held-out verdict: at most
    # one FS flag may ship default-on, and only the selected arm.
    _fs_on = [f for f in ("GOALSHAPE_FS45_V2", "GOALSHAPE_FS70_V2",
                          "GOALSHAPE_FS100_V2")
              if getattr(SpatialHockeySim, f)]
    assert _fs_on == []  # pass11 verdict pin (see REPORT.md)
    assert SpatialHockeySim.GOALSHAPE_ARRIVAL_V2 is False
    assert SpatialHockeySim.GOALSHAPE_POINTSEQ_V2 is False


def test_fs_no_arrival_no_hold_ps_inert():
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


def test_fs_feed_window_never_hold_covered_reject():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 68.0, -10.0  # arrived at slot: feed
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "fs_feed" and g["trailer"] is tr
    tr.x, tr.y = d * 50.0, -10.0  # ETA ~0.84: AT held, FS100 feeds
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] == "fs_feed" and 0.45 < g["eta"] <= 1.0
    tr.x, tr.y = d * 42.0, -10.0  # ETA >1.0: baseline, NEVER hold
    g = sim._arrival_gates(c, 62.0, 40.0, 0.8, mates, opps=opps)
    assert g["mode"] is None
    tr.x, tr.y = d * 68.0, -10.0
    for o in opps:  # covered now and at target: no feed into coverage
        o.x, o.y = d * 59.0, -10.0
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None


def test_fs_chain_prime_window_and_atf_precedence():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 50.0, -10.0
    sim._assist_chain = [mates[0]]  # chain1 arriving: feed (no delay)
    sim._gain_kind = "pass"; sim._gain_t = sim.t - 2.0  # widened age
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] == "fs_feed"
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
    sim.GOALSHAPE_ARRIVAL_V2 = True  # FS precedence: feed, not hold
    sim.GOALSHAPE_ARRIVAL_FEED_V2 = True
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] == "fs_feed"


def test_no_xg_slider_in_fs_paths():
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


def test_fs_dose_windows_chain_and_eta():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    tr = next(m for m in mates if m.role == "C")
    tr.x, tr.y = d * 68.0, -10.0  # arrived slot ETA~0
    sim.GOALSHAPE_FS100_V2 = False; sim.GOALSHAPE_FS45_V2 = True
    assert sim._fs_dose() == (0.45, 0)
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] == "fs_feed"
    tr.x, tr.y = d * 50.0, -10.0  # ETA ~0.84 > 0.45: no feed, no hold
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None
    sim._assist_chain = [mates[0]]  # chain1: FS45 dose excludes
    tr.x, tr.y = d * 68.0, -10.0
    sim._gain_kind = "pass"; sim._gain_t = sim.t
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None
    sim.GOALSHAPE_FS45_V2 = False; sim.GOALSHAPE_FS70_V2 = True
    assert sim._fs_dose() == (0.70, 1)
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] == "fs_feed"
    tr.x, tr.y = d * 50.0, -10.0  # ETA ~0.84 > 0.70
    assert sim._arrival_gates(c, 62.0, 40.0, 0.8, mates,
                              opps=opps)["mode"] is None


def test_fs_receiver_shoot_read_tag_lifecycle():
    sim = _mk(); c, mates, opps, d = _setup(sim)
    recv = next(m for m in mates if m.role == "C")
    sim._gain_kind = "pass"; sim._gain_t = sim.t
    assert not sim._gs_shoot_read(recv, 68.0)  # no tag: baseline
    sim._gs_shoot_pending = {"pid": recv.pid, "until": sim.t + 2.5}
    assert sim._gs_shoot_read(recv, 68.0)       # prime slot receiver
    assert sim._gs_shoot_read(recv, 38.0)       # low-to-high point
    assert not sim._gs_shoot_read(c, 62.0)      # other carrier: no
    assert not sim._gs_shoot_read(recv, 25.0)   # outside OZ: no
    sim._gain_t = sim.t - 1.2                   # stale reception
    assert not sim._gs_shoot_read(recv, 68.0)
    sim._gain_t = sim.t; sim._gain_kind = "loose"
    assert not sim._gs_shoot_read(recv, 68.0)   # not a feed reception
    sim._gain_kind = "pass"
    sim._gs_shoot_pending = {"pid": recv.pid, "until": sim.t - 0.1}
    assert not sim._gs_shoot_read(recv, 68.0)   # expired tag
    src = inspect.getsource(SpatialHockeySim._carrier_decide)
    assert "10.0 if name == \"shoot\" else 0.03" in src
    assert "_gs_shoot_pending" in src and "fs_feed" in src
