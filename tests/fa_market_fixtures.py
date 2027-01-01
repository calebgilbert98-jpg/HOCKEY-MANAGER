"""Light players, clubs and a league for the free-agency tests."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import PlayerPosition as PP  # noqa: E402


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
