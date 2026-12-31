"""Lane A 4th pass: OZ retention / recycle / stoppage mechanism tests.
Runnable under pytest or as a script."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))), "qa_promptpack_laneB"))
from _harness_guard import require_harness
require_harness(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "qa_promptpack_laneB", "harness.py"),
    "qa_promptpack_laneB/harness.py")
from harness import T
import spatial_hockey_engine as eng
import positional_rules as pr


def _sim(seed=7):
    sim = eng.SpatialHockeySim(T("Home", 0), T("Away", 100), seed=seed,
                               record_stats=False)
    sim._headless = True
    return sim


def test_wall_seal_requires_sealer_in_reach():
    # Chip exit on the wall with no attacking skater in stick reach:
    # no seal, exit proceeds. Sealer on the puck: seal fires often
    # (gain / loose keep-in / over glass), never a free exit.
    def seal_rate(sealer_x, trials=300):
        fired = 0
        for t in range(trials):
            sim = _sim(2000 + t)
            men = [a for a in sim.agents if a.on_ice and a.role != "G"]
            for a in men:
                a.x, a.y = -90.0, -38.0
            sealer = [a for a in men if a.side == "home"][0]
            sealer.x, sealer.y = sealer_x, 34.0
            sim.carrier = None; sim.puck_mode = "flight"
            sim.puck_x, sim.puck_y = 30.0, 34.0  # home OZ wall, away chip
            fl = {"receiver": None, "kind": "chip", "tx": 2.0, "ty": 35.0,
                  "t": 0.5, "side": "away", "puck_u0": -60.0,
                  "recv_u0": None, "pk": False}
            sim._flight = fl
            if sim._wall_seal(fl):
                fired += 1
        return fired / trials
    assert seal_rate(-90.0) == 0.0
    assert seal_rate(30.0) > 0.35


def test_regroup_only_vs_closing_stand():
    # Carrier in NZ, 3+ ahead: regroup read exists under pressure,
    # disappears with time/space (the recycle loop itself).
    def opts(pressure_dist):
        carrier = pr.SkaterView(0, "C", -6, 0,
                                attrs={"skating": 80, "hockey_iq": 80})
        mates = [pr.SkaterView(1, "LW", 10, 30), pr.SkaterView(2, "RW", 8, -30),
                 pr.SkaterView(3, "LD", -34, 14), pr.SkaterView(4, "RD", -34, -14)]
        opps = [pr.SkaterView(10, "C", -6 + pressure_dist, 0),
                pr.SkaterView(11, "LW", 16, 20), pr.SkaterView(12, "RW", 16, -20),
                pr.SkaterView(13, "LD", 24, 12), pr.SkaterView(14, "RD", 24, -12)]
        return [o.name for o in pr.carrier_options(1, carrier, mates, opps)]
    assert "regroup" in opts(6)
    assert "regroup" not in opts(22)


def test_cycle_support_and_point_wall_anchors():
    # Puck low-wide established OZ: F2 cycle support close on the
    # half-wall, strong point deep on the wall (seal), not at 27.
    roles = [("LW", 70, 28), ("C", 62, 6), ("RW", 80, -6),
             ("LD", 34, 30), ("RD", 32, -14), ("G", -89, 0)]
    team = [pr.SkaterView(i, r, x, y, attrs={"skating": 80, "hockey_iq": 80})
            for i, (r, x, y) in enumerate(roles)]
    plan = pr.plan_team(1, team, pr.PuckView(78, 30, possession="us",
                                             carrier_pid=0,
                                             possession_age=20))
    jobs = {a.job: a for a in plan.assignments.values()}
    assert "slot_support" in jobs and jobs["slot_support"].u >= 58
    assert abs(jobs["slot_support"].v) > 18  # half-wall, not slot centre
    assert jobs["point_strong"].u >= 33
    assert abs(jobs["point_strong"].v) >= 28  # wall seal


def test_net_dislodged_only_in_crease_pile():
    # Loose puck in crease with 4+ bodies: net-dislodged stoppage
    # occurs over trials; with no pile it never does.
    def rate(bodies, trials=400):
        hits = 0
        for t in range(trials):
            sim = _sim(3000 + t)
            men = [a for a in sim.agents if a.on_ice and a.role != "G"]
            for i, a in enumerate(men):
                a.x, a.y = (86.0, float(i - 2)) if i < bodies else (-90.0, -38.0)
            sim.carrier = None; sim.puck_mode = "loose"; sim._flight = None
            sim.puck_x, sim.puck_y = 86.0, 0.0
            sim.puck_vx = sim.puck_vy = 0.0
            sim._move_puck(sim.DT)
            hits += sim.stoppages["net_dislodged"]
        return hits / trials
    assert rate(0) == 0.0
    assert rate(6) > 0.002


if __name__ == "__main__":
    test_wall_seal_requires_sealer_in_reach()
    test_regroup_only_vs_closing_stand()
    test_cycle_support_and_point_wall_anchors()
    test_net_dislodged_only_in_crease_pile()
    print("4/4 PASS")
