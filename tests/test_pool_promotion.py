"""Pool promotion/retention regression (2026-12-24).

Root: AHL p90 talent (82-83) sat below a diluted NHL dressed18 (~70)
by 2031 because (1) recalls fired only on dress shortfalls / a weekly
swap gated ~81 ovr, (2) paper-down demoted two-way/cheapest first and
cap demotion exiled max-excess stars, (3) NHL-injured players demoted
to the farm never healed (countdown = roster only, pipeline required
injury_days>0), (4) SPC-full hard-blocked FA upgrades, (5) waiver
claims required roster<23.

Pinned: daily merit swap (worst-first, wire route for eligible),
margin hysteresis, cap guard, SPC room-making, worst-first compliance
demotion, stranded-injury seeding/healing, FA healing.
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import roster_limits as rl


class P:
    _n = 0

    def __init__(self, ovr, pos="C", age=24, salary=900_000, two_way=True,
                 injured=False):
        P._n += 1
        self.id = P._n
        self.full_name = f"P{P._n}"
        self._ovr = ovr
        self.primary_position = NS(value=pos)
        self.age = age
        self.contract = NS(salary=salary, years_remaining=2,
                           two_way=two_way, no_movement_clause=False)
        self.is_injured = injured
        self.games_remaining_injured = 5 if injured else 0
        self.ir_status = "None"
        self.on_waivers = False
        self.emergency_filler = False
        self.season_ineligible = False
        self.nhl_games_played = 0
        self.first_contract_age = 0
        self.pro_seasons_accrued = 0
        self.ahl_games_since_assignment = None
        self.pipeline_state = {}
        self.team_name = "T"
        self.goals = self.assists = self.games_played = 0

    def overall_rating(self):
        return self._ovr


def team(roster, ahl, prospects=None):
    return NS(team_name="T", league_name="National Hockey League",
              roster=roster, ahl_roster=ahl, prospects=prospects or [],
              salary_cap=104_000_000)


def full_roster(worst_f=58, worst_d=60, worst_age=22):
    ros = [P(75, "C") for _ in range(13)] + [P(worst_f, "LW", age=worst_age)]
    ros += [P(74, "D") for _ in range(6)] + [P(worst_d, "D", age=22)]
    ros += [P(80, "G"), P(76, "G")]
    return ros  # 23 active


def test_merit_swap_surfaces_ahl_star_worst_first():
    ros = full_roster()
    star = P(84, "C", age=27, salary=6_000_000, two_way=False)
    t = team(ros, [star, P(50, "D")])
    swaps = rl.promote_best_available(t, league=NS(free_agents=[]))
    assert swaps and swaps[0][0] is star
    assert star in t.roster
    assert swaps[0][1]._ovr == 58  # worst forward demoted
    assert swaps[0][1] in t.ahl_roster
    assert rl.active_roster_count(t) == 23


def test_merit_swap_waiver_eligible_worst_goes_on_wire():
    ros = full_roster(worst_f=57, worst_age=30)  # eligible (age>=25)
    star = P(82, "RW", age=26)
    league = NS(free_agents=[], waiver_list=[])
    t = team(ros, [star])
    swaps = rl.promote_best_available(t, league=league)
    assert swaps and star in t.roster
    worst = swaps[0][1]
    assert worst.on_waivers and worst in league.waiver_list
    assert rl.active_roster_count(t) == 23


def test_margin_hysteresis_no_churn():
    ros = full_roster(worst_f=70)
    t = team(ros, [P(72, "C")])  # +2 < margin 3
    assert rl.promote_best_available(t, league=NS(free_agents=[])) == []


def test_open_spot_recall_at_or_above_worst():
    ros = full_roster()[:-3]  # 20 active, worst F 58
    cand = P(66, "C")
    t = team(ros, [cand])
    swaps = rl.promote_best_available(t, league=NS(free_agents=[]))
    assert swaps and cand in t.roster and swaps[0][1] is None


def test_cap_guard_blocks_unaffordable_swap(monkeypatch):
    ros = full_roster()
    star = P(85, "C", salary=900_000, two_way=True)
    t = team(ros, [star])
    monkeypatch.setattr(rl, "_cap_headroom", lambda team: -5_000_000)
    assert rl.promote_best_available(t, league=NS(free_agents=[])) == []
    assert star in t.ahl_roster


def test_buried_oneway_star_recall_costs_only_burial(monkeypatch):
    # 19M one-way buried: incremental recall = burial exemption, so a
    # club with ~2M headroom can still surface him.
    ros = full_roster()
    star = P(93, "C", age=32, salary=19_000_000, two_way=False)
    t = team(ros, [star])
    monkeypatch.setattr(rl, "_cap_headroom", lambda team: 2_000_000)
    swaps = rl.promote_best_available(t, league=NS(free_agents=[]))
    assert swaps and star in t.roster


def test_compliance_demotes_worst_not_twoway_star():
    ros = full_roster()
    ros.append(P(85, "C", age=21))  # 24 active, two-way star
    t = team(ros, [])
    rl.ai_roster_compliance(t, league=NS(free_agents=[]))
    assert rl.active_roster_count(t) == 23
    assert any(p._ovr == 85 for p in t.roster)
    assert any(p._ovr == 58 for p in t.ahl_roster)


def test_make_spc_room_releases_worst_farm_contract():
    farm = [P(45 + i, "C") for i in range(27)]  # 23 + 27 = 50 SPC
    t = team(full_roster(), farm)
    league = NS(free_agents=[])
    assert rl.spc_count(t) == 50
    assert rl.make_spc_room(t, league, incoming_ovr=78)
    assert rl.spc_count(t) == 49
    assert league.free_agents and league.free_agents[0]._ovr == 45
    # Not for a marginal incoming player vs a decent victim.
    t2 = team(full_roster(), [P(70, "C") for _ in range(27)])
    assert not rl.make_spc_room(t2, NS(free_agents=[]), incoming_ovr=72)


def test_stranded_injury_seeds_and_heals():
    import pipeline_live as pl
    from datetime import date, timedelta
    hurt = P(84, "C", injured=True)
    hurt.games_remaining_injured = 2
    hurt.ir_status = "LTIR"
    t = team(full_roster(), [hurt])
    league = NS(teams=[t], free_agents=[], season_year=2031)
    d = date(2032, 4, 1)
    for i in range(10):
        pl.daily_tick(league, d + timedelta(days=i))
        if not hurt.is_injured:
            break
    assert not hurt.is_injured
    assert hurt.ir_status == "None"


def test_fa_injury_heals():
    import pipeline_live as pl
    from datetime import date, timedelta
    fa = P(78, "C", injured=True)
    fa.games_remaining_injured = 1
    t = team(full_roster(), [])
    league = NS(teams=[t], free_agents=[fa], season_year=2031)
    d = date(2032, 4, 1)
    for i in range(7):
        pl.daily_tick(league, d + timedelta(days=i))
        if not fa.is_injured:
            break
    assert not fa.is_injured
