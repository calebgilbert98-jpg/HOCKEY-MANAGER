"""Salary floor / board approval deadlock (Chris playtest).

Floor is a hard league rule: the day can't advance under it. A frozen
board (confidence <20) approved only league-minimum signings, so a
club $18M under the $78M floor with 3 roster spots open could neither
sign to the floor nor play games to win the board back -- softlock.
Same class at 40-69: a marquee deal needed to reach the floor was
refused outright. Floor-compliance signings (shortfall + one league
minimum of overshoot) are league-mandated and board-approved;
discretionary spending beyond that still needs the board.
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_manager import GameManager


def mk(sal=0):
    return NS(full_name="P", age=28,
              contract=NS(salary=sal, signing_bonus=0,
                          years_remaining=1 if sal else 0, two_way=False))


def gm_for(team, conf, terms):
    gm = GameManager.__new__(GameManager)
    gm.user_team = team
    gm.mp_host = None
    gm.league = None
    gm.career = NS(board=NS(confidence=conf,
                            consequence_terms=lambda: terms))
    return gm


FROZEN = {"frozen": True, "approval_required": True,
          "spending_multiplier": 0.0}
CUT = {"frozen": False, "approval_required": True,
       "spending_multiplier": 0.75}
APPROVAL = {"frozen": False, "approval_required": True,
            "spending_multiplier": 1.0}


def under_floor_team():
    # 20 x $3M = $60M payroll vs $78M floor ($104M cap): $18M short,
    # 3 roster spots -- minimum fillers cannot reach the floor.
    return NS(team_name="T", salary_cap=104_000_000,
              roster=[mk(3_000_000) for _ in range(20)],
              ahl_roster=[], prospects=[])


def test_frozen_board_approves_floor_signing():
    t = under_floor_team()
    gm = gm_for(t, 10, FROZEN)
    ok, msg = gm._validate_contract_terms(mk(), 10_000_000, 3, team=t)
    assert ok, msg
    # Full shortfall in one deal also approved.
    ok, msg = gm._validate_contract_terms(mk(), 18_000_000, 3, team=t)
    assert ok, msg


def test_frozen_board_still_blocks_beyond_floor():
    t = under_floor_team()
    gm = gm_for(t, 10, FROZEN)
    # $20M is $2M past the shortfall: discretionary, still frozen,
    # and the message names the floor-approved maximum.
    ok, msg = gm._validate_contract_terms(mk(), 20_000_000, 3, team=t)
    assert not ok
    assert "salary floor" in msg and "18,850,000" in msg


def test_marquee_floor_signing_approved_40_69():
    t = under_floor_team()
    gm = gm_for(t, 50, APPROVAL)
    ok, msg = gm._validate_contract_terms(mk(), 17_000_000, 3, team=t)
    assert ok, msg


def test_cut_budget_floor_signing_approved():
    t = under_floor_team()
    gm = gm_for(t, 30, CUT)
    ok, msg = gm._validate_contract_terms(mk(), 18_000_000, 3, team=t)
    assert ok, msg


def test_compliant_club_board_gate_unchanged():
    # At/above the floor the board keeps its teeth.
    t = NS(team_name="T", salary_cap=104_000_000,
           roster=[mk(4_000_000) for _ in range(20)],
           ahl_roster=[], prospects=[])  # $80M, over the floor
    gm = gm_for(t, 10, FROZEN)
    ok, msg = gm._validate_contract_terms(mk(), 5_000_000, 3, team=t)
    assert not ok and "frozen" in msg
    gm = gm_for(t, 50, APPROVAL)
    ok, msg = gm._validate_contract_terms(mk(), 17_000_000, 3, team=t)
    assert not ok and "marquee" in msg


def test_extension_does_not_use_floor_exemption():
    # A pending extension doesn't raise this season's payroll.
    t = under_floor_team()
    own = mk(3_000_000)
    t.roster.append(own)
    gm = gm_for(t, 10, FROZEN)
    ok, msg = gm._validate_contract_terms(own, 10_000_000, 3,
                                          extension=True, team=t)
    assert not ok
