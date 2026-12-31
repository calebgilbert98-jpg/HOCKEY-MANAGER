"""Lane A third pass: NZ transit / dump retrieval mechanism tests.
Runnable under pytest or as a script."""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))), "qa_promptpack_laneB"))
from _harness_guard import require_harness
require_harness(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "qa_promptpack_laneB", "harness.py"),
    "qa_promptpack_laneB/harness.py")
from harness import T
import spatial_hockey_engine as eng


def _sim(seed=7):
    sim = eng.SpatialHockeySim(T("Home", 0), T("Away", 100), seed=seed,
                               record_stats=False)
    sim._headless = True
    return sim


def test_dump_is_soft_chip_to_short_corner():
    # Force dump decisions across seeds; every dump flight must target
    # the short-corner wall (u=73, |y|=34) at chip speed, not a rim
    # behind the net (u=86).
    seen = 0
    for seed in range(1, 40):
        sim = _sim(seed)
        for _ in range(600):
            sim.step(sim.DT)
            fl = sim._flight
            if fl and fl["kind"] == "dump":
                d = sim._dir(fl["side"])
                assert abs(d * fl["tx"] - 73.0) < 0.01, fl
                assert abs(abs(fl["ty"]) - 34.0) < 0.01, fl
                seen += 1
                break
        if seen >= 3:
            break
    assert seen >= 1, "no dump observed"


def test_wall_board_battle_lasts_longer_than_nz_loose():
    # Contested loose puck on the wall in a territorial end: gain rate
    # per step is the battle rate (0.10), NZ loose stays quick (0.40).
    # Statistical with fixed seeds, wide margins.
    def gain_rate(x, y, trials=400):
        gains = 0
        for t in range(trials):
            sim = _sim(1000 + t)
            men = [a for a in sim.agents if a.on_ice and a.role != "G"]
            home = [a for a in men if a.side == "home"][0]
            away = [a for a in men if a.side == "away"][0]
            for a in men:
                a.x, a.y = -90.0, -38.0
            home.x, home.y = x, y
            away.x, away.y = x + 4.0, y  # opponent in tight: contested
            sim.carrier = None; sim.puck_mode = "loose"; sim._flight = None
            sim.puck_x, sim.puck_y = x, y
            sim.puck_vx = sim.puck_vy = 0.0
            sim._move_puck(sim.DT)
            if sim.carrier is not None:
                gains += 1
        return gains / trials
    wall = gain_rate(70.0, 34.0)   # OZ wall battle
    nz = gain_rate(0.0, 34.0)      # NZ loose, same geometry
    assert wall < 0.22, wall
    assert nz > 0.28, nz


def test_nz_carrier_not_double_slowed_by_stand():
    # Carrier in NZ with a defender ahead: speed cap must reflect the
    # skating model (~23 ft/s), not the old 20% stand slowdown.
    sim = _sim(3)
    men = [a for a in sim.agents if a.on_ice and a.role != "G"]
    carrier = [a for a in men if a.side == "home" and a.role == "C"][0]
    for a in men:
        a.x, a.y, a.vx, a.vy = -90.0, -38.0, 0.0, 0.0
        a.tx, a.ty = a.x, a.y
    carrier.x, carrier.y = -10.0, 0.0
    carrier.tx, carrier.ty = 80.0, 0.0
    blocker = [a for a in men if a.side == "away"][0]
    blocker.x, blocker.y = 2.0, 3.0  # ahead, lane blocked
    blocker.tx, blocker.ty = blocker.x, blocker.y
    sim.carrier = carrier
    for _ in range(30):  # 3 s to reach cruise
        carrier.tx, carrier.ty = 80.0, 0.0
        blocker.x, blocker.y = carrier.x + 12.0, 3.0
        blocker.tx, blocker.ty = blocker.x, blocker.y
        sim._move_agents(sim.DT)
    assert carrier.speed > 19.0, carrier.speed


if __name__ == "__main__":
    test_dump_is_soft_chip_to_short_corner()
    test_wall_board_battle_lasts_longer_than_nz_loose()
    test_nz_carrier_not_double_slowed_by_stand()
    print("3/3 PASS")
