"""After a fantasy draft every club the game runs is over the salary floor,
even the last one, when nobody well paid is left to sign."""
from types import SimpleNamespace as NS

from fantasy_draft import FantasyDraftManager as Manager


def _player(pid, pos, pay, ovr):
    return NS(id=pid, pos=pos, pay=pay, ovr=ovr, team_name="")


def _manager(*teams):
    mgr = Manager.__new__(Manager)
    mgr.teams, mgr.config = list(teams), NS(salary_cap_enabled=True)
    mgr._drafted_ids = set()
    mgr._aav = lambda p: p.pay
    mgr._overall = lambda p: p.ovr
    mgr._pos_group = lambda p: p.pos
    mgr._fit_under_cap = lambda team, cap: None
    mgr.get_available_players = lambda: []
    return mgr


def _club(name, pays, person=False):
    squad = [_player(f"{name}{i}", "G" if i < 2 else "F" if i < 15 else "D",
                     pay, 70 + i % 5) for i, pay in enumerate(pays)]
    return NS(team_name=name, roster=squad, ahl_roster=[], prospects=[],
              is_user_team=person, is_human_controlled=person)


def _payroll(team):
    return sum(p.pay for p in team.roster)


def test_the_last_club_trades_its_way_over_the_floor():
    poor = _club("Poor", [3_300_000] * 23)
    rich = _club("Rich", [4_000_000] * 23)
    mgr = _manager(poor, rich)
    assert mgr.enforce_salary_floor(floor=78_000_000) == 0
    for team in (poor, rich):
        assert 78_000_000 <= _payroll(team) <= 104_000_000
        assert len({p.id for p in team.roster}) == 23
        assert all(p.team_name in ("", team.team_name) for p in team.roster)
        assert [sum(p.pos == g for p in team.roster) for g in "GFD"] \
            == [2, 13, 8]


def test_no_swap_pushes_the_other_club_under():
    poor = _club("Poor", [3_300_000] * 23)
    thin = _club("Thin", [3_400_000] * 23)
    mgr = _manager(poor, thin)
    assert mgr.enforce_salary_floor(floor=78_000_000) >= 1
    assert _payroll(thin) >= 78_000_000
