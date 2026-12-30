"""PD-12/13: human-managed (MP-claimed) clubs are exempt from sim
compliance/market roster moves during host advance.

Incident: MP round 3, Toronto (human-managed) went roster 24->20 and
cap -$1.946M -> +$5.563M during a host advance -- compliance moved
players off a human club. daily_compliance / trade_market /
process_ai_waivers already skip human clubs, but the LTIR scripted
compliance path (ir_system.ai_manage_ir, called for every non-host-user
club in _process_injury_recovery) and the roster_limits AI backstops
(ai_roster_compliance / promote_best_available) had no human guard of
their own, so a healed-LTIR activation shed waiver-safe salary off the
MP club exactly as it would off an AI club.

Invariant pinned here: a human-managed club's roster and cap charge are
untouched by advance compliance, while an identical AI club still
complies (demotes to 23 / activates healed LTIR by shedding).
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import Player, PlayerPosition, Contract, Team
import ir_system as irs
import roster_limits as rl
import salary_cap_system as scs

CAP = 104_000_000


def _mk(name, salary, term=3, ovr=78, age=20, pos=PlayerPosition.CENTER,
        two_way=True):
    p = Player("T", name, age, pos)
    p.overall_rating = lambda: ovr
    c = Contract(salary=salary, years_remaining=term)
    c.two_way = two_way
    c.ahl_salary = 900_000
    p.contract = c
    p.is_injured = False
    p.games_remaining_injured = 0
    p.ir_status = "None"
    p.ir_placed_date = ""
    return p


def _over_cap_24_with_parked_star(human):
    """24-man club over the cap with a healed $9M star parked on LTIR --
    the Toronto shape (over 23, over cap, scripted shed available)."""
    t = Team("Toronto Maple Leafs", "Toronto", "Div", "Conf")
    t.salary_cap = CAP
    t.is_human_managed = human
    star = _mk("Star", 9_000_000, term=5, ovr=92, age=27, two_way=False)
    t.roster = ([_mk(f"Skater{i}", 4_800_000) for i in range(21)]
                + [_mk("GoalieA", 3_000_000, ovr=80,
                       pos=PlayerPosition.GOALIE),
                   _mk("GoalieB", 3_000_000, ovr=80,
                       pos=PlayerPosition.GOALIE)]
                + [star])
    assert len(t.roster) == 24
    t.ahl_roster = [_mk(f"Farm{i}", 900_000, term=2, ovr=70)
                    for i in range(6)]
    star.is_injured = True
    star.games_remaining_injured = 30
    ok, _ = irs.place_on_ltir(t, star, "2026-10-01")
    assert ok, "setup: LTIR placement must succeed"
    star.is_injured = False
    star.games_remaining_injured = 0
    return t, star


def _snapshot(team):
    return ([id(p) for p in team.roster],
            [id(p) for p in team.ahl_roster],
            scs.compliance_charge(team))


def test_human_club_untouched_by_ltir_scripted_compliance():
    t, star = _over_cap_24_with_parked_star(human=True)
    before = _snapshot(t)
    done = irs.ai_manage_ir(t, date(2026, 11, 1))
    assert done["activated"] == 0, f"human club must not auto-activate: {done}"
    assert irs.ir_status_of(star) == "LTIR"
    assert _snapshot(t) == before, \
        "human roster/cap must be untouched by advance compliance"


def test_ai_club_still_complies_via_ltir_scripted_compliance():
    t, star = _over_cap_24_with_parked_star(human=False)
    done = irs.ai_manage_ir(t, date(2026, 11, 1))
    assert done["activated"] == 1, f"AI club must still comply: {done}"
    assert irs.ir_status_of(star) == "None"
    assert len(t.roster) < 24, "AI shed must actually move players"


def test_human_club_untouched_by_ai_roster_compliance():
    t, star = _over_cap_24_with_parked_star(human=True)
    star.ir_status = "None"  # 24 ACTIVE, over the 23-man limit
    before = _snapshot(t)
    done = rl.ai_roster_compliance(t, league=None)
    assert not any(done.values()), f"human club must not be trimmed: {done}"
    assert _snapshot(t) == before


def test_ai_club_still_trimmed_by_ai_roster_compliance():
    t, star = _over_cap_24_with_parked_star(human=False)
    star.ir_status = "None"
    done = rl.ai_roster_compliance(t, league=None)
    assert done["demoted"] >= 1, f"AI club must still trim to 23: {done}"
    assert rl.active_roster_count(t) <= 23


def test_human_club_untouched_by_merit_promotion():
    t, _star = _over_cap_24_with_parked_star(human=True)
    # Farm star clearly better than the worst NHLer: AI merit swap bait.
    t.ahl_roster.append(_mk("FarmStar", 900_000, term=2, ovr=95))
    before = _snapshot(t)
    swaps = rl.promote_best_available(t, league=None)
    assert swaps == []
    assert _snapshot(t) == before


def test_bulk_ai_run_user_club_still_ai_compliant():
    # Bulk/auto-advance: the local user club is AI-run for the day
    # (_bulk_ai_run) and must keep complying -- the human exemption is
    # for clubs a person is actually managing that day.
    t, star = _over_cap_24_with_parked_star(human=True)
    t.is_user_team = True
    t._bulk_ai_run = True
    done = irs.ai_manage_ir(t, date(2026, 11, 1))
    assert done["activated"] == 1, f"bulk AI-run club must comply: {done}"
