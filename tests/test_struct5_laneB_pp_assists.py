"""Structural pass5 laneB permanent guards (REGRESSION_GUARDS.md).

Repeat classes guarded: PP neighbours (spatial held-out PP% .114
miss; goalie-pull extra attacker priced as a power play) and
allocated assists (bulk dice; spatial ledger truncating before
distinct-filter). Full distributions + Jacobian:
qa_struct5_laneB/REPORT.md (pre-registered qa_struct5_laneB/PREREG.md).
Fast CI forms: penalty-edge truth, ledger credit rules, flags-off
legacy pricing, no allocation dice in the spatial assist path.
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


def _home(sim, role="C"):
    return next(a for a in sim.agents
                if a.side == "home" and a.role == role)


def test_bundle_defaults_on():
    # Shipped = M+A only; P/S rejected by Jacobian, defaults off.
    assert SpatialHockeySim.PPAG_MANPOWER_V2 is True
    assert SpatialHockeySim.PPAG_LEDGER_V2 is True
    assert SpatialHockeySim.PPAG_PP_SETUP_V2 is False
    assert SpatialHockeySim.PPAG_SUPPORT_V2 is False


def test_penalty_edge_ignores_goalie_pull():
    sim = _mk()
    # 6v5 extra attacker: skater edge +1, penalty edge 0 (not a PP).
    sim.coach["home"]["goalie_pull"] = True
    assert sim._manpower("home") == 1
    assert sim._penalty_edge("home") == 0
    assert sim._penalty_edge("away") == 0  # facing 6v5 is not PK
    # Delayed-penalty extra attacker: same separation.
    sim.coach["home"]["goalie_pull"] = False
    # Real penalty: away man in box -> home PP, away PK.
    culprit = next(a for a in sim.agents if a.side == "away"
                   and a.role == "C")
    sim.penalties.append({"side": "away", "until": sim.t + 120.0,
                          "agent": culprit, "kind": "minor",
                          "minutes": 2, "manpower": True,
                          "infraction": "tripping"})
    assert sim._penalty_edge("home") == 1
    assert sim._penalty_edge("away") == -1
    # 6v4 (PP + pulled goalie): penalty edge still 1, not 2.
    sim.coach["home"]["goalie_pull"] = True
    assert sim._penalty_edge("home") == 1
    # Flags off = legacy conflated edge (Jacobian baseline).
    sim.PPAG_MANPOWER_V2 = False
    assert sim._penalty_edge("home") == sim._manpower("home")


def test_ledger_give_and_go_credits_distinct_secondary():
    sim = _mk()
    men = [a for a in sim.on_ice("home")]
    shooter, primary, secondary = men[0], men[1], men[2]
    # Touches X(secondary) -> shooter -> primary -> shooter scores.
    # Legacy chain[-2:] = [shooter, primary] lost the secondary.
    sim._assist_chain = [secondary, shooter, primary]
    sim._chain_side = "home"
    sim._last_touch = shooter
    sim._goal(shooter, sim.goalies["away"])
    assert sim.game_stats[primary.pid]["assists"] == 1
    assert sim.game_stats[secondary.pid]["assists"] == 1
    assert sim.game_stats[shooter.pid]["assists"] == 0
    assert sim.game_stats[shooter.pid]["goals"] == 1


def test_ledger_no_touch_no_assist_and_opponent_breaks():
    sim = _mk()
    shooter = _home(sim)
    sim._assist_chain = []
    sim._chain_side = "home"
    sim._goal(shooter, sim.goalies["away"])
    total = sum(v["assists"] for v in sim.game_stats.values())
    assert total == 0  # solo goal stays unassisted: no allocation
    # Opponent gain restarts the ledger.
    sim2 = _mk()
    home_c = _home(sim2)
    away_c = next(a for a in sim2.agents if a.side == "away"
                  and a.role == "C")
    sim2._last_touch = home_c; sim2._chain_side = "home"
    sim2._assist_chain = [home_c]
    sim2._gain(away_c, kind="interception")
    assert sim2._assist_chain == []
    assert sim2._chain_side == "away"


def test_ledger_keeps_six_touches():
    sim = _mk()
    men = [a for a in sim.on_ice("home")]
    sim._assist_chain = []
    sim._chain_side = "home"
    # Six distinct teammate gains in one possession.
    order = men[:5] + [men[0]]
    prev = men[5] if len(men) > 5 else men[4]
    sim._last_touch = prev
    for a in order:
        if a is not sim._last_touch:
            sim._gain(a, kind="pass")
    assert len(sim._assist_chain) >= 3  # not truncated to 2


def test_pp_setup_and_support_weight_directions():
    # Strength constants encode the pre-registered directions:
    # PP seam pass up, static point shot down, slot shot up;
    # support pass up / solo+loose shot down vs legacy weights.
    assert SpatialHockeySim.PP_PASS_W > 1.0
    assert SpatialHockeySim.PP_POINT_SHOOT_W < 1.0
    assert SpatialHockeySim.PP_SLOT_SHOOT_W > 1.0
    assert SpatialHockeySim.SOLO_SHOOT_W < 0.72
    assert SpatialHockeySim.SOLO_PASS_W > 1.45
    assert SpatialHockeySim.LOOSE_SHOOT_W < 0.82
    assert SpatialHockeySim.LOOSE_PASS_W > 1.35


def test_no_allocation_dice_in_spatial_assist_path():
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "spatial_hockey_engine.py"),
        encoding="utf-8").read()
    goal = src.split("def _goal(")[1].split("def _restore_strength")[0]
    assert "random" not in goal  # credit is ledger-only
    assert "secondary_chance" not in src
    assert "_award_assists" not in src


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("PASS", name)
