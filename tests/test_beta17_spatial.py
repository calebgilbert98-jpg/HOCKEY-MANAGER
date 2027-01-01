"""Beta17 spatial: positional integration, rules, coaching, Lane F P0s.

Fast constructed-state tests + one short distribution sanity game.
Full paired distributions live in qa_beta17_laneA/REPORT.md (pool harness),
not pytest, because a game is ~36k steps.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spatial_hockey_engine import SpatialHockeySim, _attr, _overall

class P:
    def __init__(self, i, pos, ovr=78):
        self.id = i; self.primary_position = pos; self.full_name = f"P{i}"
        self.overall = ovr; self.skating = ovr; self.shooting = ovr
        self.defense = ovr; self.puck_control = ovr; self.faceoffs = ovr
        self.goaltending = ovr; self.jersey_number = i % 90 + 1
        self.hockey_iq = ovr; self.discipline = ovr
class T:
    def __init__(self, name, base, tactics=None):
        self.team_name = name; self.roster = []; self.lineup = {}
        self.tactics = tactics or {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = P(i, role, 84 - ln * 2); i += 1; self.roster.append(p)
                self.lineup[f"F{ln}_{role}"] = p
        for ln in range(1, 4):
            for role, key in (("LD", f"D{ln}_L"), ("RD", f"D{ln}_R")):
                p = P(i, role, 82 - ln * 2); i += 1; self.roster.append(p)
                self.lineup[key] = p
        g = P(i, "G", 85); self.roster.append(g); self.lineup["G1"] = g

def mk(seed=1, **kw):
    return SpatialHockeySim(T("Home", 0), T("Away", 100), seed=seed,
                            record_stats=False, **kw)

def _carrier(sim, side, x, y=0.0):
    a = next(a for a in sim.on_ice(side) if a.role == "C")
    a.x, a.y = x, y
    sim.carrier = a; sim.puck_mode = "carrier"
    sim.puck_x, sim.puck_y = x, y; sim.puck_vx = sim.puck_vy = 0.0
    sim._stoppage_t = 0.0; sim._flight = None
    sim._possession_since = sim.t - 10.0; sim._poss_side = side
    sim._prev_puck_u = {s: sim._dir(s) * x for s in ("home", "away")}
    return a

# --- Lane D P0: defensive phases not inverted ---
def test_dz_coverage_protects_house():
    sim = mk(3)
    _carrier(sim, "away", -70, 20)      # away puck deep in home DZ (P1)
    sim._refresh_plans(force=True)
    plan = sim._plans["home"]
    assert plan.phase == "dz_coverage", plan.phase
    d_anchors = [a.u for a in plan.assignments.values()
                 if a.role in ("LD", "RD")]
    assert min(d_anchors) < -62, d_anchors   # net-front, not blue line
    assert sim._phase("home") == "dz_coverage"

def test_forecheck_d_at_points_not_goal_line():
    sim = mk(3)
    _carrier(sim, "away", 70, 20)       # away puck in own DZ, home forecheck
    sim._refresh_plans(force=True)
    plan = sim._plans["home"]
    assert plan.phase == "forecheck", plan.phase
    d_anchors = [a.u for a in plan.assignments.values()
                 if a.role in ("LD", "RD")]
    assert max(d_anchors) < 55, d_anchors
    assert any(a.job == "F3_high" for a in plan.assignments.values())

def test_systems_change_shape():
    trap = SpatialHockeySim(
        T("Home", 0, {"neutral_zone": "nz_trap_131"}), T("Away", 100),
        seed=3, record_stats=False)
    _carrier(trap, "away", 0, 10)
    trap._refresh_plans(force=True)
    jobs = {a.job for a in trap._plans["home"].assignments.values()}
    assert any(j.startswith("wall_") for j in jobs), jobs

# --- attack direction flips, benches fixed ---
def test_attack_direction_flips_by_period():
    sim = mk(5)
    assert sim._dir("home") == 1.0 and sim._dir("away") == -1.0
    sim.period = 2
    assert sim._dir("home") == -1.0 and sim._dir("away") == 1.0
    sim.period = 3
    assert sim._dir("home") == 1.0
    assert sim._bench_gate("home") == (-8.0, 38.0)

# --- offside / icing ---
def test_offside_entry_whistle():
    sim = mk(7)
    c = _carrier(sim, "home", 24, 0)
    winger = next(a for a in sim.on_ice("home") if a.role == "LW")
    winger.x, winger.y, winger.vx = 45, 10, 5.0   # deep, not tagging up
    for _ in range(40):
        sim.puck_x = 26.0
        sim._check_rules()
        if sim.stoppages["offside"]:
            break
        sim._prev_puck_u["home"] = 24.0
    assert sim.stoppages["offside"] >= 1
    assert any(e["type"] == "offside" for e in sim.event_log)

def test_icing_whistle_and_no_change():
    sim = mk(7)
    c = _carrier(sim, "home", -60, 25)
    sim._start_flight(None, "clear", speed=90.0, target=(96.0, 27.0),
                      origin_side="home")
    for a in sim.on_ice("away"):
        a.x, a.y = 86, 2           # opponent wins hybrid race, no touch
    for a in sim.on_ice("home"):
        a.x, a.y = -60, -20
    for _ in range(30):
        sim.step(0.1)
        if sim.stoppages["icing"]:
            break
    assert sim.stoppages["icing"] == 1
    assert sim.set_line("home", f_line=2) is False   # no-change enforced
    assert sim.call_timeout("home") is False         # no timeout after icing

def test_pk_clear_not_icing():
    sim = mk(7)
    culprit = sim.on_ice("home")[0]
    sim._apply_penalty({"side": "home", "agent": culprit, "kind": "minor",
                        "minutes": 2, "infraction": "tripping"})
    sim._stoppage_t = 0.0
    c = _carrier(sim, "home", -60, 25)
    sim._start_flight(None, "clear", speed=90.0, target=(96.0, 27.0),
                      origin_side="home")
    assert sim._flight["pk"] is True
    for _ in range(30):
        sim.step(0.1)
    assert sim.stoppages["icing"] == 0

# --- Lane F: multiple penalties, delayed, PP termination, +/- ---
def test_multiple_penalties_5v3():
    sim = mk(9)
    for _ in range(2):
        culprit = sim.on_ice("home")[0]
        sim._apply_penalty({"side": "home", "agent": culprit,
                            "kind": "minor", "minutes": 2,
                            "infraction": "hooking"})
        sim._stoppage_t = 0.0
    assert len(sim._active_pens("home")) == 2
    assert sim._target_skaters("home") == 3
    assert sim._manpower("away") == 2
    assert len(sim.on_ice("home")) == 3

def test_pp_goal_terminates_one_minor_and_no_plus_minus():
    sim = mk(9)
    for _ in range(2):
        culprit = sim.on_ice("home")[0]
        sim._apply_penalty({"side": "home", "agent": culprit,
                            "kind": "minor", "minutes": 2,
                            "infraction": "hooking"})
        sim._stoppage_t = 0.0
    shooter = next(a for a in sim.on_ice("away") if a.role == "C")
    before = {a.pid: sim.game_stats[a.pid]["plus_minus"]
              for a in sim.agents if a.on_ice}
    sim._goal(shooter, sim.goalies["home"])
    assert len(sim._active_pens("home")) == 1      # one terminated, not both
    for pid, pm in before.items():
        assert sim.game_stats[pid]["plus_minus"] == pm  # no +/- on PP goal

def test_delayed_penalty_extra_attacker_and_wash():
    sim = mk(9)
    _carrier(sim, "away", 40, 0)
    culprit = sim.on_ice("home")[0]
    sim._delayed = {"side": "home", "agent": culprit, "kind": "minor",
                    "minutes": 2, "infraction": "tripping"}
    sim._delayed_extra = True
    sim.pull_goalie("away", True)
    assert len(sim.on_ice("away")) == 6
    shooter = next(a for a in sim.on_ice("away") if a.role == "C")
    sim._goal(shooter, sim.goalies["home"])       # goal washes the minor
    assert sim._delayed is None
    assert len(sim._active_pens("home")) == 0
    assert sim.goalies["away"].on_ice             # extra attacker restored

# --- Lane F: OT 3v3, shootout, playoff OT ---
def test_reg_ot_is_3v3():
    sim = mk(11)
    sim.period = 3; sim.clock = 0.05
    sim.home_score = sim.away_score = 2
    sim.step(0.1)
    assert sim.period == 4
    assert len(sim.on_ice("home")) == 3 and len(sim.on_ice("away")) == 3
    assert sim._dir("home") == -1.0               # OT long change

def test_playoff_ot_continuous_no_shootout():
    sim = mk(11, is_playoff=True)
    sim.period = 4; sim.clock = 0.05
    sim.home_score = sim.away_score = 1
    sim.step(0.1)
    assert sim.period == 5 and not sim.done
    assert len(sim.on_ice("home")) == 5

def test_shootout_decides_with_attempts():
    sim = mk(13)
    sim.home_score = sim.away_score = 3
    before = {pid: gs.get("goals", 0)
              for pid, gs in sim.game_stats.items()}
    sim._shootout()
    assert sim.home_score != sim.away_score
    assert before == {pid: gs.get("goals", 0)
                      for pid, gs in sim.game_stats.items()}
    attempts = [e for e in sim.event_log if e["type"] == "shootout_attempt"]
    assert len(attempts) >= 4
    # SO winner gets exactly +1 team goal, no player goal credited
    assert abs(sim.home_score - sim.away_score) == 1

# --- Lane F: attribute aliases / overall ---
def test_overall_rating_and_aliases():
    class Real:
        shooting_accuracy = 91; puck_protection = 88
        defensive_awareness = 84
        def overall_rating(self): return 89
    p = Real()
    assert _overall(p) == 89
    assert _attr(p, "overall") == 89
    assert _attr(p, "shot_accuracy", "overall") == 91
    assert _attr(p, "puck_control", "overall") == 88
    assert _attr(p, "defense", "overall") == 84

# --- coaching measurable hooks ---
def test_coaching_line_forecheck_timeout_pull():
    sim = mk(5)
    for _ in range(100):
        sim.step(0.1)
    assert sim.set_line("home", f_line=3) is True
    on = [a for a in sim.on_ice("home") if a.role in ("LW", "C", "RW")]
    assert on and all(a.line == 3 for a in on)
    assert sim.coach["home"]["line"] == 3          # sticky match
    sim.set_forecheck("home", 1.6)
    assert sim.coach["home"]["forecheck"] == 1.6
    for a in sim.on_ice("home"):
        a.fatigue = 0.8
    assert sim.call_timeout("home") and not sim.call_timeout("home")
    assert all(a.fatigue < 0.3 for a in sim.on_ice("home"))
    sim.pull_goalie("home", True)
    assert not sim.goalies["home"].on_ice
    assert len(sim.on_ice("home")) == 6
    sim.pull_goalie("home", False)
    assert sim.goalies["home"].on_ice
    assert len(sim.on_ice("home")) == 5

def test_spacing_metrics_present():
    sim = mk(7)
    for _ in range(2000):
        sim.step(0.1)
    sp = sim.spacing()
    assert sp["nn_ft"] > 8, sp
    assert sp["teammate_nn_ft"] > sp["nn_ft"], sp
    assert sp["spread_x_ft"] > 8 and sp["spread_y_ft"] > 5, sp

def test_determinism_short():
    a, b = mk(21), mk(21)
    for _ in range(1500):
        a.step(0.1); b.step(0.1)
    assert (a.home_score, a.away_score, a.shots) == \
           (b.home_score, b.away_score, b.shots)

if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"):
            f(); print("PASS", n)
