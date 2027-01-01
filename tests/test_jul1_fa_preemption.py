"""Jul 1 FA preemption: rollover must not drain the market.

Fresh Small seed 20261230 census (before): _start_offseason signed
149-153 pre-existing free agents before the human GM ever saw Jul 1
(best remaining FA 81), via three instant-signing passes:
  1. rfa_system._ai_backfill_roster cheap-UFAs-to-21 pool step,
  2. RFA compliance sweep ensure_legal_lineup step 5 (best FA),
  3. rollover_roster_fill emergency + salary-floor signings.
After: 0 market signings in the rollover, best FA still on the
board (~89-90), every AI club dressable 18+2 from within
(recalls/waivers/loans/fillers/own prospects), floor deferred and
healed from Jul 15 (PD-21: Jul 1-14 is bidding only).

Also pinned: instant-signing paths (emergency/floor/depth) refuse
players with a live UFA consideration bid, so compliance backstops
never sign a player out from under an open bidding window.
"""
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import PlayerPosition as PP
import roster_limits as rl

_n = [1000]


def P(pos, ovr=80, salary=1_000_000, years=2, age=27, name=None):
    _n[0] += 1
    return NS(
        id=_n[0], full_name=name or f"P{_n[0]}", primary_position=pos,
        age=age, team_name="", last_team_name="",
        is_injured=False, ir_status="None", season_ineligible=False,
        suspension_games_remaining=0, emergency_filler=False,
        on_waivers=False, retired=False, qo_extended=False,
        career_games=200, career_games_goalie=100,
        asking_salary=salary,
        contract=NS(salary=salary, years_remaining=years, two_way=False,
                    signing_bonus=0, performance_bonus=0,
                    no_trade_clause=False, no_movement_clause=False,
                    entry_level=False, ahl_salary=0),
        overall_rating=lambda o=ovr: float(o))


class FakeTeam(NS):
    def add_player(self, player, roster_type="roster", force=False):
        lst = {"roster": self.roster, "ahl": self.ahl_roster,
               "ahl_roster": self.ahl_roster,
               "prospects": self.prospects}[roster_type]
        for other in (self.roster, self.ahl_roster, self.prospects):
            while player in other:
                other.remove(player)
        lst.append(player)
        player.team_name = self.team_name
        return True

    def remove_player(self, player):
        for lst in (self.roster, self.ahl_roster, self.prospects):
            while player in lst:
                lst.remove(player)
        player.team_name = "Free Agent"


def team(name, roster, ahl=None, prospects=None, cap=104_000_000,
         floor=78_000_000, human=False):
    return FakeTeam(
        team_name=name, league_name="National Hockey League",
        roster=list(roster), ahl_roster=list(ahl or []),
        prospects=list(prospects or []),
        lineup={}, line_control="coach", salary_cap=cap,
        salary_floor=floor, is_user_team=human, is_human_managed=False,
        retained_salary=[], buyout_cap_hits={})


def skaters(n_f=12, n_d=6, salary=3_000_000, ovr=82):
    ros = [P(PP.CENTER, ovr, salary) for _ in range(n_f // 3)]
    ros += [P(PP.LEFT_WING, ovr, salary) for _ in range(n_f // 3)]
    ros += [P(PP.RIGHT_WING, ovr, salary)
            for _ in range(n_f - 2 * (n_f // 3))]
    ros += [P(PP.LEFT_DEFENSE, ovr, salary) for _ in range(n_d // 2)]
    ros += [P(PP.RIGHT_DEFENSE, ovr, salary)
            for _ in range(n_d - n_d // 2)]
    return ros


def short_team(name="AI Club", floor=78_000_000):
    # 14 skaters + 1 goalie: dress-short by 4 skaters + 1 goalie.
    ros = skaters(10, 4) + [P(PP.GOALIE, 84)]
    return team(name, ros, floor=floor)


def fa_pool():
    fas = [P(PP.CENTER, 90, 6_000_000, years=0, name="Star FA")]
    fas += [P(PP.LEFT_WING, 84, 5_000_000, years=0, name=f"FA F{i}")
            for i in range(5)]
    fas += [P(PP.LEFT_DEFENSE, 83, 5_000_000, years=0, name=f"FA D{i}")
            for i in range(3)]
    fas += [P(PP.GOALIE, 82, 4_000_000, years=0, name="FA G")]
    return fas


def league(teams, fas, considerations=None):
    return NS(teams=teams, free_agents=fas, season_year=2027,
              waiver_list=[], ufa_considerations=considerations or {})


def live_bid(player):
    return {player.id: {"stage": "open", "days_left": 4,
                        "offers": [{"team_name": "Human Club",
                                    "aav": 9_000_000, "years": 5,
                                    "is_user": True}]}}


def test_ensure_legal_lineup_no_fa_signings_still_dressable():
    ai = short_team()
    fas = fa_pool()
    lg = league([ai], fas)
    rep = rl.ensure_legal_lineup(ai, league=lg, allow_fa_signings=False)
    assert rep["signings"] == [], rep
    assert len(lg.free_agents) == len(fas), "FA pool was drained"
    assert fas[0] in lg.free_agents, "star FA signed pre-Jul-1"
    assert rl.can_dress_lineup(ai), "18+2 guarantee broken"


def test_ensure_legal_lineup_default_still_signs():
    ai = short_team()
    fas = fa_pool()
    lg = league([ai], fas)
    rep = rl.ensure_legal_lineup(ai, league=lg)
    assert rep["signings"], rep
    assert rl.can_dress_lineup(ai)


def test_emergency_signing_refuses_live_consideration_bid():
    ai = short_team()
    fas = fa_pool()
    lg = league([ai], fas, considerations=live_bid(fas[0]))
    rep = rl.ensure_legal_lineup(ai, league=lg)
    assert "Star FA" not in rep["signings"], rep
    assert fas[0] in lg.free_agents, "live-bid FA signed instantly"
    assert rl.can_dress_lineup(ai)


def test_ai_backfill_promotes_own_prospects_only():
    import rfa_system
    ros = skaters(10, 4) + [P(PP.GOALIE, 84)]
    prospects = [P(PP.CENTER, 78, 825_000, years=0, name="Prospect A"),
                 P(PP.LEFT_DEFENSE, 77, 825_000, years=0,
                   name="Prospect B")]
    ai = team("AI Club", ros, prospects=prospects)
    fas = fa_pool()
    lg = league([ai], fas)
    rfa_system._ai_backfill_roster(ai, lg, random.Random(1), target=21)
    assert prospects[0] in ai.roster and prospects[1] in ai.roster
    assert len(lg.free_agents) == len(fas), "backfill signed from pool"
    assert all(p not in ai.roster for p in fas)


def test_rollover_defers_floor_and_signs_nobody():
    from ai_team_management import AITeamManager
    ai = short_team()
    ai.ahl_roster = [P(PP.CENTER, 76, 900_000, name="Farm Recall")]
    fas = fa_pool()
    lg = league([ai], fas)
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = lg
    mgr._cap_system = None
    summary = mgr.rollover_roster_fill(
        [ai], lg.free_agents, date(2027, 7, 1), league=lg)
    assert summary["signings"] == 0, summary
    assert summary["floor_signings"] == 0, summary
    assert summary["floor_deferred"] == ["AI Club"], summary
    assert summary["still_short"] == [], summary
    assert rl.can_dress_lineup(ai)
    assert len(lg.free_agents) == len(fas), "rollover drained the pool"
    # Jul 1-14 is bidding only (PD-21 ruling 4): no instant $6M deals.
    mgr._player_ask = lambda p, overall=None, league=None: 6_000_000
    mgr.daily_compliance([ai], lg.free_agents, date(2027, 7, 2))
    assert len(lg.free_agents) == len(fas), "instant signing in the window"
    assert rl.can_dress_lineup(ai)
    # From Jul 15 the hard heal signs the club back over the floor.
    mgr._player_ask = lambda p, overall=None, league=None: 6_000_000
    mgr.daily_compliance([ai], lg.free_agents, date(2027, 7, 15))
    from salary_cap_system import cap_breakdown
    assert not cap_breakdown(ai).get("under_floor"), cap_breakdown(ai)
    assert rl.can_dress_lineup(ai)


def test_a_persons_club_is_left_alone():
    """Same rollover, same dates: nobody signs or moves men for a person."""
    from ai_team_management import AITeamManager
    mine = short_team("Human Club")
    mine.is_human_managed = mine.is_user_team = True
    mine.ahl_roster = [P(PP.CENTER, 76, 900_000, name="Farm Recall")]
    ai = short_team()
    before = list(mine.roster), list(mine.ahl_roster)
    lg = league([mine, ai], fa_pool())
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = lg
    mgr._cap_system = None
    mgr._player_ask = lambda p, overall=None, league=None: 6_000_000
    mgr.rollover_roster_fill([mine, ai], lg.free_agents,
                             date(2027, 7, 1), league=lg)
    for day in (2, 15):
        mgr.daily_compliance([mine, ai], lg.free_agents,
                             date(2027, 7, day))
    assert (mine.roster, mine.ahl_roster) == before


def test_floor_signing_refuses_live_consideration_bid():
    from ai_team_management import AITeamManager
    ros = skaters(12, 6, salary=3_000_000) + [P(PP.GOALIE, 84),
                                              P(PP.GOALIE, 80)]
    ai = team("AI Club", ros)  # $60M vs $78M floor, 20 active
    fas = fa_pool()
    lg = league([ai], fas, considerations=live_bid(fas[0]))
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = lg
    mgr._cap_system = None
    mgr._current_date = date(2027, 7, 2)
    mgr._player_ask = lambda p, overall=None, league=None: 6_000_000
    made = mgr._enforce_salary_floor(ai, lg.free_agents, date(2027, 7, 2))
    assert made > 0, "floor signing made no progress"
    assert fas[0] in lg.free_agents, "live-bid FA floor-signed"
    assert fas[0] not in ai.roster


def test_depth_signing_refuses_live_consideration_bid():
    from ai_team_management import AITeamManager
    ros = skaters(11, 6, salary=3_000_000) + [P(PP.GOALIE, 84),
                                              P(PP.GOALIE, 80)]
    ai = team("AI Club", ros, floor=0)  # 19 active, depth target 22
    fas = fa_pool()
    lg = league([ai], fas, considerations=live_bid(fas[0]))
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = lg
    mgr._cap_system = None
    mgr._current_date = date(2027, 7, 20)
    mgr._player_ask = lambda p, overall=None, league=None: 2_000_000
    made = mgr._ensure_roster_depth(ai, lg.free_agents, date(2027, 7, 20))
    assert made > 0, "depth signing made no progress"
    assert fas[0] in lg.free_agents, "live-bid FA depth-signed"
    assert fas[0] not in ai.roster


def test_player_ask_memo_consistent_and_reprices_on_comps():
    from ai_team_management import AITeamManager
    fas = fa_pool()
    lg = league([], fas)
    mgr = AITeamManager.__new__(AITeamManager)
    mgr._league_ref = lg
    mgr._cap_system = None
    mgr._current_date = date(2027, 7, 1)
    a1 = mgr._player_ask(fas[1], league=lg)
    a2 = mgr._player_ask(fas[1], league=lg)
    assert a1 == a2 and a1 >= 750_000
    assert len(getattr(mgr, "_ask_memo", {})) == 1


if __name__ == "__main__":
    for _name, _fn in sorted(list(globals().items())):
        if _name.startswith("test_") and callable(_fn):
            _fn()
            print(_name, "OK")
