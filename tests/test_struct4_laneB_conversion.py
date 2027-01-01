"""Structural pass4 laneB permanent guards (REGRESSION_GUARDS.md).

Repeat class guarded: coupled calibration / spatial off-anchor
(3.25-3.45 GPG vs one anchor 2.60 at SOG ~29) and wired-but-inert
mechanisms (screen counting the goalie, rebound_control unread,
context premiums multiplying). Full distributions + Jacobian:
qa_struct4_laneB/REPORT.md (pre-registered in qa_struct4_laneB/PREREG.md).
These are the fast CI forms: bundle defaults on, each lever's
direction on shot probability, freeze composition, bounds.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from spatial_hockey_engine import SpatialHockeySim


class _P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos; self.full_name = "P%d" % i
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


def _prob(sim, ctx=None, dist=20.0, angle=0.2, screen_all=3, screen_att=0,
          pressure_ft=99.0, pp=False, deflected=False, goalie_off=0.0):
    """Shot probability for a home shooter at (69, 7) vs away goalie
    placed on the shot line (+ goalie_off lateral ft)."""
    shooter = next(a for a in sim.agents
                   if a.side == "home" and a.role == "C")
    shooter.x, shooter.y = 69.0, 7.0
    goalie = sim.goalies["away"]
    goalie.on_ice = True
    goalie.x = 86.0
    goalie.y = 7.0 + (0.0 - 7.0) * (86.0 - 69.0) / (89.0 - 69.0) + goalie_off
    return sim._shot_probability(shooter, ctx or {}, dist, angle,
                                 screen_all, screen_att, pressure_ft,
                                 goalie, pp, deflected=deflected)


def test_bundle_defaults_on():
    for flag in ("CONV_QUALITY_V2", "CONV_SAVE_V2", "CONV_CONTEXT_V2",
                 "CONV_REBOUND_V2", "CONV_DEFLECTION_V2"):
        assert getattr(SpatialHockeySim, flag) is True, flag


def test_screen_counts_attackers_not_goalie():
    sim = _mk()
    # Legacy: 3 bodies in the box (goalie + 2 defenders) already
    # boosted xg. Bundle: no attacking body -> no screen boost;
    # attacking bodies boost, capped.
    base = _prob(sim, screen_all=3, screen_att=0)
    assert _prob(sim, screen_all=5, screen_att=0) == base
    assert _prob(sim, screen_att=1) > base
    assert _prob(sim, screen_att=2) > _prob(sim, screen_att=1)
    assert _prob(sim, screen_att=6) == _prob(sim, screen_att=2)  # cap


def test_defender_pressure_reduces_quality():
    sim = _mk()
    clean = _prob(sim, pressure_ft=99.0)
    assert _prob(sim, pressure_ft=6.0) == clean
    assert _prob(sim, pressure_ft=3.0) < clean
    assert _prob(sim, pressure_ft=0.0) < _prob(sim, pressure_ft=3.0)


def _rate_goalie(player, level):
    """The engine reads the goalie composite (PD-61), so a good goalie is
    good at the whole job and not only at one attribute."""
    for attr in ("goaltending", "positioning", "reflexes", "glove_hand",
                 "stick_side", "rebound_control", "composure",
                 "breakaway_skill"):
        setattr(player, attr, level)


def test_goalie_skill_and_positioning():
    sim = _mk()
    _rate_goalie(sim.goalies["away"].player, 78)
    set_goalie = _prob(sim, goalie_off=0.0)
    beaten = _prob(sim, goalie_off=8.0)
    assert beaten > set_goalie  # beaten across concedes more
    goalie = sim.goalies["away"]
    _rate_goalie(goalie.player, 90)
    elite = _prob(sim, goalie_off=0.0)
    _rate_goalie(goalie.player, 66)
    weak = _prob(sim, goalie_off=0.0)
    assert elite < set_goalie < weak
    # Slope is steeper than legacy 0.006/pt: 24-pt spread moves xg
    # by more than the legacy factor ratio.
    assert weak / elite > (1 - (66 - 70) * 0.006) / (1 - (90 - 70) * 0.006)


def test_context_premiums_subadditive_and_pp_dedoubled():
    sim = _mk()
    base = _prob(sim)
    pp_only = _prob(sim, pp=True)
    assert 1.0 < pp_only / base < 1.9  # PP premium below legacy 1.9x
    stacked = _prob(sim, ctx={"one_timer": True, "rebound": True,
                              "rush": True}, pp=True)
    legacy_stack = base * 1.45 * 1.50 * 1.25 * 1.9
    assert stacked < legacy_stack
    # Each context still helps on its own (mechanism not deleted).
    for ctx in ({"one_timer": True}, {"rebound": True}, {"rush": True}):
        assert _prob(sim, ctx=ctx) > base


def test_deflection_discounted():
    sim = _mk()
    clean = _prob(sim, screen_att=1)
    tipped = _prob(sim, screen_att=1, deflected=True)
    assert tipped < clean
    assert abs(tipped / clean - SpatialHockeySim.DEFLECT_XG_MULT) < 1e-9


def test_freeze_composition_quality_and_rebound_control():
    sim = _mk()
    goalie = sim.goalies["away"]
    low = sim._freeze_probability(goalie, 0.03)   # point shot: smother
    slot = sim._freeze_probability(goalie, 0.30)  # slot shot: spill
    assert low > slot
    goalie.player.rebound_control = 90
    assert sim._freeze_probability(goalie, 0.10) > \
        sim._freeze_probability(sim.goalies["home"], 0.10)
    for xg in (0.0, 0.1, 0.5, 0.82):
        assert 0.18 <= sim._freeze_probability(goalie, xg) <= 0.68


def test_probability_bounds_and_empty_net_unchanged():
    sim = _mk()
    hi = _prob(sim, ctx={"one_timer": True, "rebound": True}, pp=True,
               dist=4.0, angle=0.0, screen_att=2)
    lo = _prob(sim, dist=75.0, angle=1.2, pressure_ft=0.0)
    assert lo >= 0.012 and hi <= 0.82
    goalie = sim.goalies["away"]
    goalie.on_ice = False
    shooter = next(a for a in sim.agents
                   if a.side == "home" and a.role == "C")
    en = sim._shot_probability(shooter, {}, 40.0, 0.3, 0, 0, 99.0,
                               goalie, False)
    assert en >= 0.78  # empty-net floor untouched by the bundle


def test_legacy_path_reproducible_when_flags_off():
    sim = _mk()
    for flag in ("CONV_QUALITY_V2", "CONV_SAVE_V2", "CONV_CONTEXT_V2",
                 "CONV_REBOUND_V2", "CONV_DEFLECTION_V2"):
        setattr(sim, flag, False)
    import math
    # Legacy formula by hand: dist20 angle0.2 screen_all3, PP+rebound.
    xg = sim.XG_BASE * math.exp(-20.0 / 34.0) * (1.0 - 0.2 * 0.50)
    # Skill is the finishing and save composites on that scale (PD-61).
    shooter, goalie = sim.agents[0], sim.goalies["away"]
    xg *= 0.82 + (sim._skill(shooter, "finish") - 70) * 0.008
    xg *= 1.0 + max(0, 3 - 2) * 0.08
    xg *= 1.50 * 1.9
    xg *= 1.0 - (sim._skill(goalie, "save") - 70) * 0.006
    got = _prob(sim, ctx={"rebound": True}, pp=True)
    assert abs(got - max(0.012, min(0.82, xg))) < 1e-12
    assert sim._freeze_probability(sim.goalies["away"], 0.2) == 0.36


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
