"""Seed202 LTIR softlock regression (2032-01-15, Toronto).

Shape: healed LTIR star, raw charge over cap, relief leaving a
shortfall bigger than the one waiver-safe demotion, exactly 18+2
dressable, AHL with only unsigned bodies (no paper pair), movable
money in replacement-level depth (trade value ~10) plus healed-IR
depth parked for seasons. Old scripted compliance returned False and
the soak harness looped on it as 'blocker_loop'.

Invariants: escalation shed (waive low trade-value / buyout buried /
demote buried) activates the healed player; healed IR auto-returns
while a 23-man spot is open; shed players leave no unavailable
lineup slot; valuable contracts are still never touched.
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import Player, PlayerPosition, Contract, Team
import ir_system as irs
import roster_limits as rl
import salary_cap_system as scs

CAP = 124_800_000


def _mk(name, salary, term=1, ovr=80, age=30, pos=PlayerPosition.CENTER,
        two_way=False):
    p = Player("T", name, age, pos)
    p.overall_rating = lambda ovr=ovr: ovr
    c = Contract(salary=salary, years_remaining=term)
    c.two_way = two_way
    p.contract = c
    p.is_injured = False
    p.games_remaining_injured = 0
    p.ir_status = "None"
    p.ir_placed_date = ""
    p.on_waivers = False
    p.waiver_days = 0
    return p


def _toronto_shape():
    """18+2 dressable, healed LTIR star, ~$2.4M shortfall, depth-only
    movable money, healed-IR depth, unsigned-only AHL."""
    t = Team("Toronto Maple Leafs", "Toronto", "Div", "Conf")
    t.salary_cap = CAP
    t._cap_season_year = 2031
    star = _mk("Jones", 12_350_000, ovr=81, age=31,
               pos=PlayerPosition.LEFT_DEFENSE)
    core = [_mk(f"Core{i}", 6_000_000, ovr=84, age=30) for i in range(14)]
    depth = [_mk("DepthA", 1_590_000, term=4, ovr=55, age=29,
                 pos=PlayerPosition.LEFT_WING, two_way=True),
             _mk("DepthB", 1_480_000, ovr=59, age=32,
                 pos=PlayerPosition.RIGHT_DEFENSE),
             _mk("DepthC", 1_400_000, term=3, ovr=58, age=29, two_way=True),
             _mk("DepthD", 1_400_000, term=5, ovr=57, age=27, two_way=True)]
    goalies = [_mk("GoalieA", 3_000_000, ovr=79, pos=PlayerPosition.GOALIE),
               _mk("GoalieB", 800_000, ovr=79, pos=PlayerPosition.GOALIE)]
    healed_ir = [_mk("ParkedStar", 5_700_000, ovr=88, age=33,
                     pos=PlayerPosition.LEFT_WING),
                 _mk("ParkedDepth", 1_320_000, term=2, ovr=56, age=33,
                     pos=PlayerPosition.LEFT_WING, two_way=True)]
    for p in healed_ir:
        p.ir_status = "IR"
        p.ir_placed_date = "2030-01-01"
    # core 84 + depth 5.87 + goalies 3.8 + IR 7.02 + star 12.35 = 113.04
    # Top up core so raw = cap + 2.4M shortfall after relief removal.
    core[0].contract.salary += 14_160_000
    t.roster = core + depth + goalies + healed_ir + [star]
    t.ahl_roster = [_mk("UnsignedFarm", 0, term=0, ovr=50, age=34)]
    star.is_injured = True
    star.games_remaining_injured = 30
    ok, _ = irs.place_on_ltir(t, star, "2031-12-01")
    assert ok
    star.is_injured = False
    star.games_remaining_injured = 0
    # Stored lineup dresses a depth player who will be shed.
    t.lineup = {"Forwards": [[depth[0], core[1], core[2]]],
                "Defense": [[core[3], core[4]]],
                "Goalies": goalies}
    from quick_sim import flatten_lineup
    flatten_lineup(t.lineup)
    return t, star, depth, healed_ir


def test_seed202_shape_is_blocked_before_fix_path():
    t, star, _depth, _ir = _toronto_shape()
    assert rl.dressable_skaters(t) == 18
    assert rl.dressable_goalies(t) == 2
    blocked = irs.healed_ltir_blocked(t)
    assert len(blocked) == 1 and blocked[0][0] is star
    assert blocked[0][1] > 1_225_000, blocked  # > one burial exemption


def test_seed202_escalation_activates_healed_ltir():
    t, star, depth, healed_ir = _toronto_shape()
    core = [(p, p.contract.salary, p.contract.years_remaining)
            for p in t.roster if "Core" in p.full_name]
    assert core
    ok, msg = irs.auto_activate_healed_ltir(t, star, date(2032, 1, 15))
    assert ok, msg
    assert irs.ir_status_of(star) == "None"
    assert irs.is_compliant_with_ltir(t)
    assert scs.gate_charge(t) <= CAP
    assert rl.can_dress_lineup(t)
    # Core money untouched; shed came from depth / parked depth.
    for p, salary, years in core:
        assert p in t.roster, p.full_name
        assert (p.contract.salary, p.contract.years_remaining) \
            == (salary, years)
    # No unavailable/off-roster player left in a dressed slot.
    roster_ids = {id(p) for p in t.roster}
    for row in t.lineup.get("Forwards") or []:
        for p in row:
            if p is not None:
                assert id(p) in roster_ids and rl.is_available(p), p.full_name


def test_healed_ir_auto_returns_while_spot_open():
    from game_manager import GameManager
    t, star, _depth, healed_ir = _toronto_shape()
    gm = GameManager.__new__(GameManager)
    gm.user_team = t
    gm.news_log = []
    gm.current_date = date(2032, 1, 15)
    gm._return_healed_reserve_players()
    blocker = gm._ltir_compliance_blocker()
    # ParkedStar (88) returns first; active count never exceeds 23.
    assert irs.ir_status_of(healed_ir[0]) == "None"
    assert rl.active_roster_count(t) <= 23
    assert blocker is not None and blocker["id"] == "ltir_compliance"
    label, cb = blocker["auto_action"]
    assert cb() is True
    assert gm._ltir_compliance_blocker() is None
    assert irs.ir_status_of(star) == "None"


def test_buyout_buried_ahl_money_sheds():
    from auto_resolve import auto_fix_salary_cap, apply_cap_fix_moves
    t = Team("Buried Club", "City", "Div", "Conf")
    t.salary_cap = CAP
    t._cap_season_year = 2031
    t.roster = ([_mk(f"Core{i}", 6_000_000, ovr=84) for i in range(18)]
                + [_mk("GoalieA", 3_000_000, ovr=80,
                       pos=PlayerPosition.GOALIE),
                   _mk("GoalieB", 3_000_000, ovr=80,
                       pos=PlayerPosition.GOALIE)])
    buried = _mk("Buried", 4_000_000, term=2, ovr=58, age=33)
    t.ahl_roster = [buried]
    # Buried charge 4.0-1.225=2.775M; buyout annual 4*2*(2/3)/4=1.333M;
    # savings ~1.44M. Ask for 1.4M with no other movable money.
    moves, err = auto_fix_salary_cap(t, 1_400_000)
    assert err is None, (moves, err)
    assert any(kind == "buyout" and p is buried for kind, p, _ in moves), moves
    applied, skipped = apply_cap_fix_moves(t, moves, date(2032, 1, 15))
    assert applied and not skipped, (applied, skipped)
    assert buried not in t.ahl_roster
    assert scs.in_game_buyout_charge(t, 2031) > 0


def test_shed_player_is_scrubbed_from_lineup():
    # NOTE: on_waivers alone does NOT make a player unavailable in
    # this engine (waiver_days=0 cleared players dress until Mon/Thu
    # processing; flagging them unavailable manufactured 51
    # lineup_unavailable + 11 dress_short errors at seed202 load).
    # The slot fix is scrubbing players who actually left the roster
    # (demote/release/buyout in apply_cap_fix_moves) or became
    # unavailable (injury/IR/suspension).
    t, _star, depth, _ir = _toronto_shape()
    t.roster.remove(depth[0])
    t.ahl_roster.append(depth[0])
    rl.scrub_team_lineup(t)
    dressed = [p for row in t.lineup.get("Forwards") or [] for p in row if p]
    assert depth[0] not in dressed
    assert t.lineup.get("F1_LW") is not depth[0]
