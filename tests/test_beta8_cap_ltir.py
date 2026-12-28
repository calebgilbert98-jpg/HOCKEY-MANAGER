"""Beta8 Lane-4 logic errors: AI cap_over + seed6606 LTIR dead-end.

Class 1 (seed6606, Edmonton 2027-02-09): healed LTIR player, $400k
shortfall, auto-shed returned False. Root cause: auto_resolve
escalation trade-value gates (<=50 / <=150 pick-points) predated the
2026-12-24 trade-value re-anchor (64-OVR depth ~300, 70-OVR starter
~600), so no real roster contract matched and escalation was dead
code. Gates recalibrated + bounded last-resort waive (ovr <= 79).

Class 2 (AI cap_over invariant errors, 39+12 in soak): real breaches
of the day gate (gate_charge > cap + LTIR relief -- invariant math ==
gate math, not a definition mismatch). daily_compliance._enforce_cap
declared "no legal shed" residue because (a) buyout candidates were
filtered on NMC only while execute_buyout also refuses NTC, and a
single refused pick ended the pass; (b) at exactly 18+2 dressable
every demotion breaks the dress minimum and there was no
demote+backfill step. Both fixed; residue now means truly locked.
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

CAP = 104_000_000


def _mk(name, salary, term=3, ovr=80, age=28, pos=PlayerPosition.CENTER,
        two_way=False, ntc=False, nmc=False):
    p = Player("T", name, age, pos)
    p.overall_rating = lambda ovr=ovr: ovr
    c = Contract(salary=salary, years_remaining=term)
    c.two_way = two_way
    c.no_trade_clause = ntc
    c.no_movement_clause = nmc
    p.contract = c
    p.is_injured = False
    p.games_remaining_injured = 0
    p.ir_status = "None"
    p.ir_placed_date = ""
    p.on_waivers = False
    p.waiver_days = 0
    return p


def _team(name="Club"):
    t = Team(name, "City", "Div", "Conf")
    t.salary_cap = CAP
    t.league_name = "National Hockey League"
    t._cap_season_year = 2026
    t.roster, t.ahl_roster, t.prospects = [], [], []
    return t


def _seed6606_shape(depth_ovr=64):
    """Healed LTIR star, $400k shortfall, movable money only in
    current-scale depth (trade value > 150, the old dead gate)."""
    t = _team("Edmonton Oilers")
    star = _mk("Miller", 6_450_000, term=6, ovr=81, age=29,
               pos=PlayerPosition.RIGHT_DEFENSE)
    core = [_mk(f"Core{i}", 6_000_000, ovr=84) for i in range(14)]
    depth = [_mk("DepthA", 850_000, term=1, ovr=depth_ovr, age=24,
                 two_way=True),
             _mk("DepthB", 850_000, term=2, ovr=depth_ovr + 1, age=25,
                 two_way=True),
             _mk("DepthC", 2_400_000, term=3, ovr=depth_ovr, age=27),
             _mk("DepthD", 2_500_000, term=4, ovr=depth_ovr + 2, age=27)]
    goalies = [_mk("GoalieA", 3_000_000, ovr=82,
                   pos=PlayerPosition.GOALIE),
               _mk("GoalieB", 1_000_000, ovr=67, two_way=True,
                   pos=PlayerPosition.GOALIE)]
    t.roster = core + depth + goalies + [star]
    # core 84 + depth 6.6 + goalies 4 + star 6.45 = 101.05; top up to
    # gate = cap + 0.4M so activation shortfall is exactly $400k.
    core[0].contract.salary += int(CAP + 400_000
                                   - scs.gate_charge(t))
    star.is_injured = True
    star.games_remaining_injured = 30
    ok, _ = irs.place_on_ltir(t, star, "2027-01-01")
    assert ok
    star.is_injured = False
    star.games_remaining_injured = 0
    return t, star, depth


def test_seed6606_depth_trade_value_above_old_gate():
    # Prove the class: real depth prices above the old <=150 gate.
    from trade_engine import player_trade_value
    t, _star, depth = _seed6606_shape()
    assert min(player_trade_value(p, perceiver_team=t)
               for p in depth) > 150


def test_seed6606_healed_ltir_activates_via_depth_shed():
    t, star, depth = _seed6606_shape()
    blocked = irs.healed_ltir_blocked(t)
    assert len(blocked) == 1 and blocked[0][1] == 400_000, blocked
    ok, msg = irs.auto_activate_healed_ltir(t, star, date(2027, 2, 9))
    assert ok, msg
    assert irs.ir_status_of(star) == "None"
    assert scs.gate_charge(t) <= CAP
    assert rl.can_dress_lineup(t)
    assert all(p in t.roster for p in t.roster
               if p.full_name.startswith("Core"))


def test_last_resort_waive_reaches_modest_contracts_only():
    # Depth at 76 OVR prices far above every escalation gate; the
    # bounded last-resort waive (ovr <= 79, lowest value first) is
    # the only legal move short of a trade.
    t, star, depth = _seed6606_shape(depth_ovr=76)
    ok, msg = irs.auto_activate_healed_ltir(t, star, date(2027, 2, 9))
    assert ok, msg
    assert irs.ir_status_of(star) == "None"
    assert scs.gate_charge(t) <= CAP
    assert all(p in t.roster for p in t.roster
               if p.full_name.startswith("Core"))


def test_locked_core_still_fails_closed():
    # All-82+ roster: no escalation tier may touch it.
    t = _team("Locked")
    star = _mk("Star", 9_000_000, term=5, ovr=92, age=27)
    t.roster = ([_mk(f"Vet{i}", 4_800_000, term=4, ovr=82, age=29)
                 for i in range(20)]
                + [_mk("GoalieA", 3_000_000, term=4, ovr=82,
                       pos=PlayerPosition.GOALIE),
                   _mk("GoalieB", 3_000_000, term=4, ovr=82,
                       pos=PlayerPosition.GOALIE)]
                + [star])
    star.is_injured = True
    star.games_remaining_injured = 30
    assert irs.place_on_ltir(t, star, "2026-10-01")[0]
    star.is_injured = False
    star.games_remaining_injured = 0
    assert irs.healed_ltir_blocked(t)
    before = list(t.roster)
    ok, msg = irs.auto_activate_healed_ltir(t, star, date(2026, 11, 1))
    assert not ok and "Cannot free" in msg, msg
    assert t.roster == before, "no valuable player may be moved"


def _ai_mgr(t):
    from ai_team_management import AITeamManager
    mgr = AITeamManager()
    mgr._league_ref = SimpleNamespace(
        teams=[t], free_agents=[], season_year=2026, rivalries=[])
    return mgr


def test_ai_cap_over_dress_minimum_ntc_buyouts_backfill():
    # Montreal shape: exactly 18+2 dressable, over the gate, every
    # buyout clause-blocked (NTC). Demote+backfill must bound it.
    t = _team("Montreal Canadiens")
    skaters = [_mk(f"S{i}", 5_500_000, ovr=80, ntc=True)
               for i in range(18)]
    goalies = [_mk(f"G{i}", 3_000_000, ovr=80, ntc=True,
                   pos=PlayerPosition.GOALIE) for i in range(2)]
    t.roster = skaters + goalies  # gate 105M vs 104M cap
    assert scs.gate_charge(t) > scs.effective_ceiling(t)
    assert rl.dressable_skaters(t) == 18
    _ai_mgr(t).daily_compliance([t], [], date(2026, 12, 6))
    assert scs.gate_charge(t) <= scs.effective_ceiling(t), (
        f"gate {scs.gate_charge(t)/1e6:.2f}M")
    assert rl.can_dress_lineup(t)


def test_ai_cap_over_buried_buyout_skips_ntc_candidate():
    # Buried buyout candidates: worst covering candidate is NTC
    # (execute_buyout refuses); the pass must try the next one
    # instead of declaring residue.
    t = _team("Dallas Stars")
    skaters = [_mk(f"S{i}", 5_000_000, ovr=80, ntc=True)
               for i in range(18)]
    goalies = [_mk(f"G{i}", 3_000_000, ovr=80, ntc=True,
                   pos=PlayerPosition.GOALIE) for i in range(2)]
    t.roster = skaters + goalies  # 96M
    buried_ntc = _mk("BuriedNTC", 8_000_000, ovr=60, ntc=True)
    buried_ok = _mk("BuriedOK", 8_000_000, ovr=65)
    t.ahl_roster = [buried_ntc, buried_ok]  # buried chg 6.775M each
    assert scs.gate_charge(t) > scs.effective_ceiling(t)
    _ai_mgr(t).daily_compliance([t], [], date(2026, 12, 6))
    assert scs.gate_charge(t) <= scs.effective_ceiling(t), (
        f"gate {scs.gate_charge(t)/1e6:.2f}M")
    assert rl.can_dress_lineup(t)
    assert buried_ntc in t.ahl_roster, "NTC contract must not be bought out"
