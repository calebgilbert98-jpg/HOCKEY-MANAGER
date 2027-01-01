"""Jul 1 rollover: stale lines + skeleton AI rosters (year playtest).

2027-07-01 census: 156 lineup slots not on the NHL roster, 109
unavailable (107 unsigned), 19 dress-short uncoverable, 14 under the
salary floor. Roots: _start_offseason jumps to Jul 1 and returns (no
daily_compliance that day), the RFA sweep has no floor step, and
scrub_team_lineup treated expired-contract players as dressable.

Fix pinned here: scrub drops expired-contract players (contract-less
synthetic players still dress), and
AITeamManager.rollover_roster_fill fills AI clubs to dressable 18+2
from within (recalls/waivers/loans/fillers -- NO market signings,
so the human GM's Jul 1 FA pool is intact), defers the salary floor
to the Jul 2 daily tick, and rebuilds every club's lines, while
human clubs get lines only. See test_jul1_fa_preemption.py.
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import PlayerPosition as PP
import roster_limits as rl

_n = [0]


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


def team(name, roster, ahl=None, cap=104_000_000, floor=78_000_000,
         human=False):
    return FakeTeam(
        team_name=name, league_name="National Hockey League",
        roster=list(roster), ahl_roster=list(ahl or []), prospects=[],
        lineup={}, line_control="coach", salary_cap=cap,
        salary_floor=floor, is_user_team=human, is_human_managed=False,
        retained_salary=[], buyout_cap_hits={})


def skaters(n_f=12, n_d=6, salary=4_000_000, ovr=82):
    ros = [P(PP.CENTER, ovr, salary) for _ in range(n_f // 3)]
    ros += [P(PP.LEFT_WING, ovr, salary) for _ in range(n_f // 3)]
    ros += [P(PP.RIGHT_WING, ovr, salary)
            for _ in range(n_f - 2 * (n_f // 3))]
    ros += [P(PP.LEFT_DEFENSE, ovr, salary) for _ in range(n_d // 2)]
    ros += [P(PP.RIGHT_DEFENSE, ovr, salary)
            for _ in range(n_d - n_d // 2)]
    return ros


def dressed(t):
    lu = t.lineup or {}
    out = []
    for row in lu.get("Forwards") or []:
        out += [p for p in row if p]
    for row in lu.get("Defense") or []:
        out += [p for p in row if p]
    out += [p for p in (lu.get("Goalies") or []) if p]
    for u in ("PP1", "PP2", "PK1", "PK2"):
        unit = lu.get(u)
        if isinstance(unit, dict):
            out += [p for p in (unit.get("Forwards") or []) if p]
            out += [p for p in (unit.get("Defense") or []) if p]
    return out


def test_scrub_drops_unsigned_dresses_signed_scratch():
    ros = skaters() + [P(PP.GOALIE, 85, 5_000_000),
                       P(PP.GOALIE, 80, 2_000_000)]
    unsigned = P(PP.CENTER, 90, 6_000_000, years=0, age=24,
                 name="Unsigned RFA")
    scratch = P(PP.CENTER, 78, 1_000_000, name="Signed Scratch")
    ros += [unsigned, scratch]
    t = team("AI Club", ros)
    rl.ensure_team_lines_populated(t)
    # Force the stale Jul 1 shape: unsigned star dressed at 1C.
    t.lineup["Forwards"][0][1] = unsigned
    t.lineup["F1_C"] = unsigned
    lu, fixed = rl.scrub_team_lineup(t)
    assert fixed >= 1
    assert unsigned not in dressed(t), "unsigned player still dressed"
    assert all(rl.has_active_contract(p) for p in dressed(t))
    assert all(p in t.roster for p in dressed(t))
    # Idempotent: second scrub changes nothing.
    _lu2, fixed2 = rl.scrub_team_lineup(t)
    assert fixed2 == 0, fixed2


def test_contractless_synthetic_still_dresses():
    ros = skaters() + [P(PP.GOALIE, 85), P(PP.GOALIE, 80)]
    for p in ros:
        del p.contract  # synthetic roster, no contract machinery
    t = team("Synthetic", ros)
    rl.ensure_team_lines_populated(t)
    assert len([p for row in t.lineup["Forwards"] for p in row if p]) == 12
    assert t.lineup["Goalies"][0] is not None


def _league(teams, fas):
    return NS(teams=teams, free_agents=fas, season_year=2027,
              waiver_list=[])


def test_rollover_fill_ai_dress_floor_deferred_and_lines():
    from ai_team_management import AITeamManager
    # AI club: 14 signed skaters + 1 goalie at $3M = $45M, floor $78M.
    # Stale lines dress a departed player + an unsigned RFA.
    ros = skaters(10, 4, salary=3_000_000) + [P(PP.GOALIE, 84, 3_000_000)]
    unsigned = P(PP.CENTER, 88, 5_000_000, years=0, age=24,
                 name="Unsigned RFA")
    ros.append(unsigned)
    departed = P(PP.LEFT_WING, 86, 4_000_000, name="Departed UFA")
    ai = team("AI Club", ros)
    ai.lineup = {"Forwards": [[departed, unsigned, ros[0]]],
                 "Defense": [], "Goalies": [ros[-2]]}
    # Farm recall candidate + FA pool (asks cover dress + floor).
    farm = [P(PP.CENTER, 76, 900_000, name="Farm Recall")]
    ai.ahl_roster = farm
    fas = [P(PP.LEFT_WING, 84, 6_000_000, years=0, name=f"FA F{i}")
           for i in range(6)]
    fas += [P(PP.LEFT_DEFENSE, 83, 6_000_000, years=0, name=f"FA D{i}")
            for i in range(4)]
    fas += [P(PP.GOALIE, 82, 4_000_000, years=0, name="FA G")]
    league = _league([ai], fas)
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = league
    mgr._cap_system = None
    summary = mgr.rollover_roster_fill(
        [ai], league.free_agents, date(2027, 7, 1), league=league)
    assert summary["still_short"] == [], summary
    # No market signings inside the rollover: the FA pool the human
    # GM is about to bid on is intact, floor deferred to Jul 15.
    assert summary["signings"] == 0, summary
    assert summary["floor_signings"] == 0, summary
    assert summary["floor_deferred"] == ["AI Club"], summary
    assert summary["still_under_floor"] == ["AI Club"], summary
    assert len(league.free_agents) == len(fas), "rollover drained pool"
    assert rl.can_dress_lineup(ai)
    from salary_cap_system import cap_breakdown
    assert cap_breakdown(ai).get("under_floor"), cap_breakdown(ai)
    slots = dressed(ai)
    assert departed not in slots and unsigned not in slots
    assert all(p in ai.roster for p in slots)
    assert all(rl.is_available(p) for p in slots), \
        [p.full_name for p in slots if not rl.is_available(p)]
    ev = [p for row in ai.lineup["Forwards"] for p in row if p]
    assert len(ev) == 12 and len(ai.lineup["Goalies"]) == 2
    # Jul 1-14 is bidding only (PD-21 ruling 4): still nobody signed.
    mgr._player_ask = lambda p, overall=None, league=None: 6_000_000
    mgr.daily_compliance([ai], league.free_agents, date(2027, 7, 2))
    assert len(league.free_agents) == len(fas), "signed in the window"
    # From Jul 15 the deferred floor heals.
    mgr.daily_compliance([ai], league.free_agents, date(2027, 7, 15))
    assert not cap_breakdown(ai).get("under_floor"), cap_breakdown(ai)
    assert rl.can_dress_lineup(ai)


def test_rollover_human_lines_only_no_signings():
    from ai_team_management import AITeamManager
    ros = skaters(10, 4, salary=3_000_000) + [P(PP.GOALIE, 84, 3_000_000)]
    departed = P(PP.LEFT_WING, 86, 4_000_000, name="Departed UFA")
    human = team("Human Club", ros, human=True)
    human.lineup = {"Forwards": [[departed, ros[0], ros[1]]],
                    "Defense": [], "Goalies": [ros[-1]]}
    fas = [P(PP.LEFT_WING, 84, 6_000_000, years=0, name="FA F")]
    league = _league([human], fas)
    mgr = AITeamManager.__new__(AITeamManager)
    mgr.team_strategies = {}
    mgr._league_ref = league
    before = list(human.roster)
    summary = mgr.rollover_roster_fill(
        [human], league.free_agents, date(2027, 7, 1), league=league)
    assert summary["human_scrubbed"] == 1, summary
    assert human.roster == before, "human roster was filled for them"
    assert fas[0] in league.free_agents, "human club signed a FA"
    assert departed not in dressed(human)
    assert all(p in human.roster for p in dressed(human))


if __name__ == "__main__":
    test_scrub_drops_unsigned_dresses_signed_scratch()
    print("scrub unsigned OK")
    test_contractless_synthetic_still_dresses()
    print("synthetic OK")
    test_rollover_fill_ai_dress_floor_deferred_and_lines()
    print("AI fill OK")
    test_rollover_human_lines_only_no_signings()
    print("human lines-only OK")
