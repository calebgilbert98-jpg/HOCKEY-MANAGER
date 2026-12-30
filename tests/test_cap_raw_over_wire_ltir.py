"""Cap raw-over audit (2026-12-29 year playtest): 18-27 clubs raw-over-cap
all season, blamed on LTIR. Census proof (seed 20261229): Oct 31, 22
raw-over, 5 LTIR players league-wide, median LTIR relief $0. The gap was
waiver-wire expected-buried discount (wire men stayed on the NHL roster
list counting full hit in the raw total while the gate counted buried
charge) + September summer-ceiling spending + FA offers that each fit
the same undecremented budget. LTIR relief formula itself was correct.

Fixes pinned here:
- AI waiver placement is assignment-in-transit: roster -> AHL list, so
  raw total == gate charge + filler exemption; wire men cannot dress
  or be recalled.
- AI LTIR only when placement creates real relief; otherwise IR.
  IR -> LTIR upgrade when a cap squeeze makes relief real.
- FA evaluation decrements available_budget per offer (AAV incl bonus).
- Invariant checker mirrors the summer ceiling and splits raw-over
  cause (LTIR vs wire discount vs filler) instead of blaming LTIR.
"""
import os
import sys
from datetime import date
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import Player, PlayerPosition, Contract, Team
import ir_system as irs
import roster_limits as rl
import salary_cap_system as scs
import waiver_logic as wl
import waiver_system as ws

CAP = 104_000_000


def _mk(name, salary, ovr=78, age=27, pos=PlayerPosition.CENTER,
        two_way=False):
    p = Player("T", name, age, pos)
    p.overall_rating = lambda ovr=ovr: ovr
    c = Contract(salary=salary, years_remaining=3)
    c.two_way = two_way
    p.contract = c
    p.is_injured = False
    p.games_remaining_injured = 0
    p.ir_status = "None"
    p.ir_placed_date = ""
    p.on_waivers = False
    p.waiver_days = 0
    return p


def _team(roster, ahl=None):
    t = Team("Test Team", "Test City", "Div", "Conf")
    t.salary_cap = CAP
    t.league_name = "National Hockey League"
    t._cap_season_year = 2026
    t.roster = list(roster)
    t.ahl_roster = list(ahl or [])
    t.prospects = []
    for p in t.roster + t.ahl_roster:
        p.team_name = t.team_name
    return t


def test_ai_waive_moves_to_ahl_raw_equals_gate():
    # $103M roster incl. a $6M one-way fringe: raw under cap, gate same.
    fringe = _mk("Fringe", 6_000_000)
    t = _team([_mk(f"S{i}", 4_850_000) for i in range(20)] + [fringe])
    assert scs.total_cap_charge(t) == 103_000_000
    ok = ws.place_on_waivers(t, fringe)  # no-league fallback path
    assert ok and fringe.on_waivers
    assert fringe not in t.roster and fringe in t.ahl_roster
    # Raw now counts buried charge (hit - exemption), identical to gate:
    # no phantom raw-over from a man already demoted in transit.
    assert scs.total_cap_charge(t) == scs.gate_charge(t)
    assert scs.total_cap_charge(t) == 97_000_000 + (
        6_000_000 - scs.burial_exemption())


def test_wire_logic_place_on_wire_moves_to_ahl():
    fringe = _mk("Fringe", 6_000_000)
    t = _team([_mk(f"S{i}", 4_000_000) for i in range(20)] + [fringe])
    wire = []
    wl._place_on_wire(None, None, wire, t, fringe, "cap compliance")
    assert fringe in wire and fringe.on_waivers
    assert fringe not in t.roster and fringe in t.ahl_roster
    assert scs.total_cap_charge(t) == scs.gate_charge(t)


def test_wire_player_cannot_dress_or_be_recalled():
    fringe = _mk("Fringe", 6_000_000)
    t = _team([_mk(f"S{i}", 4_000_000) for i in range(20)] + [fringe])
    assert ws.place_on_waivers(t, fringe)
    assert not irs.dress_eligible(fringe)
    assert not rl.is_available(fringe)
    assert fringe not in rl.recall_candidates(t, need_skaters=1)


def test_ai_ltir_only_when_relief_is_real():
    # $90M club, $6M star out 30 games: space $14M > hit, relief $0.
    # IR frees the same spot without a cap-blocked activation later.
    star = _mk("Star", 6_000_000, ovr=88)
    t = _team([_mk(f"S{i}", 4_200_000) for i in range(20)] + [star])
    star.is_injured = True
    star.games_remaining_injured = 30
    assert irs.expected_ltir_relief(t, star) == 0
    done = irs.ai_manage_ir(t, date(2026, 11, 1))
    assert star.ir_status == "IR"
    assert done["ltir_placed"] == 0 and done["ir_placed"] == 1
    assert irs.ltir_relief(t) == 0


def test_ai_ltir_when_over_cap_and_ir_upgrade_on_squeeze():
    star = _mk("Star", 9_000_000, ovr=92)
    t = _team([_mk(f"S{i}", 4_800_000) for i in range(20)] + [star])
    # Charge $105M > cap: space $0, relief = full hit.
    star.is_injured = True
    star.games_remaining_injured = 30
    assert irs.expected_ltir_relief(t, star) == 9_000_000
    done = irs.ai_manage_ir(t, date(2026, 11, 1))
    assert star.ir_status == "LTIR" and done["ltir_placed"] == 1
    assert irs.ltir_relief(t) == 9_000_000
    assert scs.gate_charge(t) <= scs.effective_ceiling(t)

    # IR first (relief $0), then a signing squeezes the club over:
    # the IR -> LTIR upgrade fires on the next daily pass.
    star2 = _mk("Star2", 9_000_000, ovr=92)
    t2 = _team([_mk(f"S{i}", 4_000_000) for i in range(20)] + [star2])
    star2.is_injured = True
    star2.games_remaining_injured = 30
    irs.ai_manage_ir(t2, date(2026, 11, 1))
    assert star2.ir_status == "IR"
    t2.roster.append(_mk("Splash", 16_000_000, ovr=90))  # charge $105M
    done2 = irs.ai_manage_ir(t2, date(2026, 11, 2))
    assert star2.ir_status == "LTIR" and done2["ltir_placed"] == 1


def test_fa_offers_decrement_available_budget():
    from ai_team_management import AITeamManager
    mgr = AITeamManager()
    mgr._ext_plans = {}
    mgr._spendable = lambda team, strategy=None: 10_000_000
    mgr._fa_valuation_ovr = lambda p, team: 82.0
    mgr._player_ask = lambda p, ovr=None, league=None: 6_000_000
    mgr._offer_boldness = lambda *a, **k: 1.0
    mgr._analytics_offer_multiplier = lambda *a, **k: 1.0
    mgr._calculate_fa_priority = lambda *a, **k: 0.9
    mgr._determine_contract_length = lambda *a, **k: 3
    t = _team([_mk(f"S{i}", 3_000_000) for i in range(20)])
    t.player_budget_remaining = lambda: 100_000_000  # cash not binding
    strategy = SimpleNamespace(
        position_needs=[PlayerPosition.CENTER], prefer_youth=False,
        prefer_experience=False, max_roster_age=40, min_roster_age=18)
    fas = [_mk(f"FA{i}", 6_000_000, ovr=82) for i in range(3)]
    decisions = mgr._evaluate_free_agency(
        t, strategy, fas, date(2026, 9, 15))
    # $10M room, $6M offers: exactly one fits. Before the fix all
    # three fit the same undecremented $10M.
    assert len(decisions) == 1
    assert decisions[0].offer_details["salary"] == 6_000_000


def test_invariant_summer_ceiling_and_cause_split():
    import invariant_checker as ic
    # September camp payroll $110M: over hard cap, under summer
    # ceiling ($114.4M) -- legal, no cap_over error, no raw warning.
    t = _team([_mk(f"S{i}", 5_500_000) for i in range(20)])
    res = ic.check_team(t, on_date=date(2026, 9, 16), phase="preseason")
    codes = [v["code"] for v in res["violations"]]
    assert "cap_over" not in codes and "cap_over_raw_relief" not in codes
    # Same payroll in November is a real gate breach.
    res2 = ic.check_team(t, on_date=date(2026, 11, 16))
    assert "cap_over" in [v["code"] for v in res2["violations"]]

    # Raw-over via LTIR only: cause split names LTIR, wire $0.
    star = _mk("Star", 9_000_000, ovr=92)
    t2 = _team([_mk(f"S{i}", 4_800_000) for i in range(20)] + [star])
    star.is_injured = True
    star.games_remaining_injured = 30
    assert irs.place_on_ltir(t2, star, date(2026, 11, 1))[0]
    res3 = ic.check_team(t2, on_date=date(2026, 11, 16))
    raw = [v for v in res3["violations"]
           if v["code"] == "cap_over_raw_relief"]
    assert len(raw) == 1
    assert raw[0]["values"]["ltir_relief"] == 9_000_000
    assert raw[0]["values"]["wire_discount"] == 0
