"""PD-13: AI compliance never mutates human-managed (MP) clubs.

Toronto round3: roster 24 cap -$1.946M -> 20 / +$5.563M on host advance
despite human flag. Every AI compliance entry point must no-op for
human clubs; AI clubs still comply (control)."""
import os, sys
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from game_classes import Player, PlayerPosition, Contract, Team
import ir_system as irs, roster_limits as rl, rfa_system as rfa

def _mk(name, salary=5_000_000, ovr=78, pos=PlayerPosition.CENTER):
    p=Player("T",name,25,pos); p.overall_rating=lambda: ovr
    c=Contract(salary=salary,years_remaining=3); c.two_way=True; c.ahl_salary=900_000
    p.contract=c; p.is_injured=False; p.games_remaining_injured=0; p.ir_status="None"; p.ir_placed_date=""
    return p

def _illegal(human):
    t=Team("Toronto Maple Leafs","Toronto","Atlantic","Eastern"); t.salary_cap=104_000_000
    t.is_human_managed=human
    t.roster=[_mk(f"S{i}") for i in range(22)]+[_mk("G1",3_000_000,80,PlayerPosition.GOALIE),_mk("G2",3_000_000,80,PlayerPosition.GOALIE)]
    t.ahl_roster=[_mk(f"F{i}",900_000,85) for i in range(30)]  # SPC over + merit bait
    hurt=t.roster[0]; hurt.is_injured=True; hurt.games_remaining_injured=30
    return t

def _state(t): return ([p.id for p in t.roster],[p.id for p in t.ahl_roster],
                        [p.ir_status for p in t.roster])

def test_human_club_untouched_by_all_ai_compliance():
    t=_illegal(True); before=_state(t)
    assert not any(rl.ai_roster_compliance(t).values())
    assert rl.promote_best_available(t)==[]
    assert rl.trim_spc_to_limit(t)==0
    assert rl.make_spc_room(t,incoming_ovr=90) is False
    assert rfa._ai_cap_compliance_sweep(t)==0
    assert not any(irs.ai_manage_ir(t,date(2026,10,20)).values())
    assert _state(t)==before and len(t.roster)==24

def test_ai_club_still_complies_control():
    t=_illegal(False)
    done=irs.ai_manage_ir(t,date(2026,10,20))
    assert done["ltir_placed"]+done["ir_placed"]>=1
    rl.ai_roster_compliance(t)
    assert rl.active_roster_count(t)<=23

def test_ai_waiver_paths_refuse_human_club():
    import waiver_system as ws
    t=_illegal(True); before=_state(t)
    assert ws.place_on_waivers(t,t.roster[5]) is False
    assert ws.demote_or_waive(t,t.roster[5]) is False
    assert _state(t)==before
