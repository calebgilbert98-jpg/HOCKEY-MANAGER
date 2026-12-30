"""Structural pass7 laneB permanent guards: PP parity patch landed.

Repeat classes: bulk PP% double-priced extra man (possession
battles + PP volume x1.75), missing over-glass stoppage class
(FO gap), no delayed-offside tag-up, spatial delayed double-minor
washed entirely. Patch spec qa_struct6_laneB/REPORT.md; pass7
per-set confirm+held-out verdict qa_struct7_laneB/REPORT.md
(PREREG.md pre-registered, no pooled-only claim).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import possession_model as pm
from simulation import GameSim, SpecialSituation


class _Rng:
    def __init__(self, v):
        self._v = v

    def random(self):
        return self._v


class _T:
    def __init__(self, name):
        self.team_name = name


def _stub():
    gs = GameSim.__new__(GameSim)
    gs.home_team, gs.away_team = _T("Home"), _T("Away")
    gs.puck_pos = (170.0, 30.0)
    gs.offsides_called = 0
    gs.tagups_called = 0
    gs.over_glass_called = 0
    gs._regroup_episode = None
    gs._log_event = lambda *a, **k: None
    gs._get_current_situation = lambda: None
    return gs


def test_defaults_pin_verdict():
    # Updated only with the pass7 per-set verdict. Consistency:
    # possession_model shipped pin must match GameSim's.
    assert pm.OVER_GLASS_ENABLED == GameSim.OVER_GLASS_ENABLED
    # Shipped under disclosed deviation (deftag, no guardrail
    # breach); PP parity per-set FAIL, rate constants legacy.
    assert GameSim.OVER_GLASS_ENABLED is True
    assert GameSim.BACKGROUND_PENALTY_MULT == 1.12
    assert GameSim.PP_VOLUME_MODIFIER == 1.75
    assert GameSim.TAGUP_P_RUSH == 0.35
    assert GameSim.TAGUP_P_REGROUP == 0.65


def test_out_of_play_rows():
    for result in ("save", "miss", "block"):
        assert abs(sum(pm._BASE[result].values()) - 1.0) < 1e-9
        assert abs(sum(pm._BASE_OVER_GLASS[result].values())
                   - 1.0) < 1e-9
        assert pm._BASE[result][pm.OUT_OF_PLAY] == 0.0
    assert pm._BASE_OVER_GLASS["miss"][pm.OUT_OF_PLAY] == 0.24
    assert pm._BASE_OVER_GLASS["block"][pm.OUT_OF_PLAY] == 0.15
    assert pm._BASE_OVER_GLASS["save"][pm.OUT_OF_PLAY] == 0.0
    for result in ("miss", "block"):
        outcomes = {pm.after_shot(result, rng=_Rng(i / 50.0),
                                  over_glass=True)
                    for i in range(50)}
        assert pm.OUT_OF_PLAY in outcomes
        legacy = {pm.after_shot(result, rng=_Rng(i / 50.0),
                                over_glass=False)
                  for i in range(50)}
        assert pm.OUT_OF_PLAY not in legacy


def test_over_glass_faceoff_reason_and_dot():
    gs = _stub()
    seen = {}
    gs._emit_pbp = lambda ev, **kw: seen.update(event=ev, **kw)
    gs._resolve_faceoff = lambda reason=None, offending_team=None: (
        seen.update(reason=reason, offending=offending_team)
        or gs.away_team)
    gs._apply_shot_outcome(pm.OUT_OF_PLAY, gs.home_team, gs.away_team)
    assert seen["event"] == "puck_over_glass"
    assert seen["reason"] == "over_glass"
    assert seen["offending"] is gs.away_team
    assert gs.over_glass_called == 1
    # EZ dot of the defending (offending-for-placement) team.
    assert gs._faceoff_location("over_glass", gs.away_team) in \
        GameSim._FACEOFF_DOTS_EZ_AWAY
    assert gs._faceoff_location("over_glass", gs.home_team) in \
        GameSim._FACEOFF_DOTS_EZ_HOME


def test_pp_modifier_and_formation_factor():
    gs = _stub()
    gs.PP_VOLUME_MODIFIER = 1.15
    base = gs._apply_situation_modifiers(
        0.20, SpecialSituation.POWER_PLAY, formation=None)
    assert abs(base - 0.20 * 1.15) < 1e-12
    # Formation pp_shots factor still multiplies on top (prototype
    # replaced the whole modifier; shipped form re-measured).
    import tactics as tx
    name = next(iter(tx.POWERPLAY_SYSTEMS))
    factor = tx.POWERPLAY_SYSTEMS[name].get("pp_shots", 1.0)
    formed = gs._apply_situation_modifiers(
        0.20, SpecialSituation.POWER_PLAY, formation=("pp", name))
    assert abs(formed - 0.20 * 1.15 * factor) < 1e-12


def test_tagup_reads_regroup_state():
    gs = _stub()
    gs.TAGUP_P_RUSH = 0.35
    gs.TAGUP_P_REGROUP = 0.65
    assert gs._tagup_probability(gs.home_team) == 0.35  # rush
    gs._regroup_episode = {"team": gs.home_team, "phase": "entry",
                           "depth": 1, "source": "clear"}
    assert gs._tagup_probability(gs.home_team) == 0.65  # waited
    assert gs._tagup_probability(gs.away_team) == 0.35  # other team
    gs._regroup_episode["phase"] = "regroup"
    assert gs._tagup_probability(gs.home_team) == 0.35


def test_tagup_clears_without_whistle():
    gs = _stub()
    gs.TAGUP_P_RUSH = 1.0
    gs.TAGUP_P_REGROUP = 1.0
    events = []
    gs._emit_pbp = lambda ev, **kw: events.append(ev)
    carrier = object()
    result, team = gs._call_offside(carrier, gs.home_team)
    assert result == "TagUp" and team is gs.home_team
    assert gs.offsides_called == 0 and gs.tagups_called == 1
    assert events == ["delayed_offside_tagup"]
    assert gs.possession_player is carrier


def test_offside_whistle_when_no_tagup():
    gs = _stub()
    gs.TAGUP_P_RUSH = 0.0
    gs.TAGUP_P_REGROUP = 0.0
    gs._emit_pbp = lambda *a, **k: None
    gs._resolve_faceoff = lambda reason=None, offending_team=None: \
        gs.away_team
    carrier = type("C", (), {"full_name": "Carrier"})()
    result, _ = gs._call_offside(carrier, gs.home_team)
    assert result == "Offside"
    assert gs.offsides_called == 1 and gs.tagups_called == 0


# --- spatial delayed double-minor reduction (spec d) ---

class _P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos
        self.full_name = "P%d" % i
        self.overall = ovr; self.skating = ovr; self.shooting = ovr
        self.defense = ovr; self.puck_control = ovr; self.faceoffs = ovr
        self.goaltending = ovr; self.rebound_control = ovr
        self.jersey_number = i % 90 + 1
        self.hockey_iq = ovr; self.discipline = ovr


class _Team:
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


def _goal_with_delayed(kind, minutes):
    from spatial_hockey_engine import SpatialHockeySim
    sim = SpatialHockeySim(_Team("Home", 0), _Team("Away", 100),
                           seed=1000, record_stats=False)
    shooter = next(a for a in sim.agents
                   if a.side == "home" and a.role == "C")
    culprit = next(a for a in sim.agents
                   if a.side == "away" and a.role == "C")
    goalie = sim.goalies["away"]
    sim._delayed = {"side": "away", "agent": culprit, "kind": kind,
                    "minutes": minutes, "infraction": "high-sticking"}
    sim._delayed_extra = False
    sim._goal(shooter, goalie)
    return sim


def test_delayed_double_reduces_to_single():
    sim = _goal_with_delayed("double", 4)
    assert sim.home_score == 1
    pens = [q for q in sim.penalties if q["side"] == "away"]
    assert len(pens) == 1
    assert pens[0]["kind"] == "minor" and pens[0]["minutes"] == 2


def test_delayed_minor_washed_major_assessed():
    sim = _goal_with_delayed("minor", 2)
    assert [q for q in sim.penalties if q["side"] == "away"] == []
    sim = _goal_with_delayed("major", 5)
    pens = [q for q in sim.penalties if q["side"] == "away"]
    assert len(pens) == 1
    assert pens[0]["kind"] == "major" and pens[0]["minutes"] == 5
