"""Roster/cap guards: offer-sheet + UFA signing paths.

Audit finding: offer-sheet/UFA had no cap guards -- a $10M UFA signed
into $1M of room, below-minimum deals signed, compensation picks
transferred before any fit check. Shared guard is
salary_cap_system.signing_fits, wired into rfa_system._sign_player
(all RFA/offer-sheet/arbitration funnels), execute_offer_sheet
(pre-mutation), match propagation, and game_manager human finalize.
Arbitration awards are binding and exempt.
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import rfa_system as r
from salary_cap_system import signing_fits


def mk(sal=0, yrs=0, age=28):
    return NS(full_name="P", name="P", age=age,
              contract=NS(salary=sal, signing_bonus=0, years_remaining=yrs,
                          two_way=False, pending_extension_salary=0,
                          pending_extension_years=0,
                          pending_extension_base_salary=0))


def team(roster=(), cap=88_000_000, name="T"):
    return NS(team_name=name, salary_cap=cap, roster=list(roster),
              ahl_roster=[], prospects=[], draft_picks=[])


def test_over_cap_ufa_refused():
    t = team([mk(87_000_000, 1)])
    fa = mk()
    assert r._sign_player(t, fa, 10_000_000, 7) is False
    assert fa.contract.salary == 0  # untouched


def test_fitting_ufa_signs():
    t = team([mk(80_000_000, 1)])
    fa = mk()
    assert r._sign_player(t, fa, 5_000_000, 3) is True
    assert fa.contract.salary == 5_000_000


def test_terms_bounds():
    t = team()
    assert signing_fits(t, mk(), 100_000, 1)[0] is False      # below min
    assert signing_fits(t, mk(), 20_000_000, 1)[0] is False   # >20% cap
    assert signing_fits(t, mk(), 1_000_000, 8)[0] is False    # term
    assert signing_fits(t, mk(), 1_000_000, 0)[0] is False
    assert r._sign_player(t, mk(), 100_000, 1) is False


def test_resign_delta_not_full_aav():
    # Own man at $10M on a cap-tight club re-signs at $10M: delta 0.
    p = mk(10_000_000, 0)
    t = team([mk(78_000_000, 1), p])
    assert r._sign_player(t, p, 10_000_000, 4) is True
    # ...but a raise past the ceiling is refused.
    p2 = mk(10_000_000, 0)
    t2 = team([mk(78_000_000, 1), p2])
    assert r._sign_player(t2, p2, 11_000_000, 4) is False


def test_binding_award_exempt():
    t = team([mk(87_000_000, 1)])
    p = mk(2_000_000, 0)
    t.roster.append(p)
    assert r._sign_player(t, p, 5_000_000, 1, _binding=True) is True


def test_spc_limit():
    roster = [mk(800_000, 1) for _ in range(50)]
    t = team(roster, cap=200_000_000)
    ok, why = signing_fits(t, mk(), 1_000_000, 1)
    assert ok is False and why == "contract_limit"
    # Re-signing an already-counted contract at 50 still fits.
    assert signing_fits(t, roster[1], 1_000_000, 1)[0] is True
    own = roster[0]
    own.contract.years_remaining = 0
    t.roster[0] = mk(800_000, 1)
    t.roster.append(own)  # 51 bodies, 50 active SPCs, own unsigned
    # own is not active-counted; a new SPC would be 51st -> refused.
    assert signing_fits(t, own, 900_000, 1)[0] is False


def test_offer_sheet_over_cap_no_mutation():
    # Offering club cannot fit the sheet: no picks move, player stays.
    from datetime import date
    player = mk(1_000_000, 0, age=24)
    player.service_years = 3
    orig = team([player], name="Orig")
    offering = team([mk(87_500_000, 1)], name="Off")
    league = NS(teams=[orig, offering], free_agents=[], season_year=2026,
                rivalries=[])
    res = r.execute_offer_sheet(league, offering, orig, player,
                                5_000_000, 4, as_of=date(2026, 7, 5))
    assert res["ok"] is False and res["reason"] == "over_cap", res
    assert player in orig.roster and player not in offering.roster


def test_matched_over_cap_refused():
    player = mk(1_000_000, 0, age=24)
    orig = team([mk(85_000_000, 1), player], name="Orig")
    offering = team(name="Off")
    league = NS(teams=[orig, offering], free_agents=[], season_year=2026,
                rivalries=[])
    res = r.apply_offer_sheet_matched(league, offering, orig, player,
                                      5_000_000, 4)
    assert res["ok"] is False and res["reason"] == "cannot_fit", res
    assert player.contract.salary == 1_000_000


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("all roster/cap guard tests pass")
