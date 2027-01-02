"""Clubs outside the NHL keep a full squad on their own."""
import random
from datetime import date
from types import SimpleNamespace as NS

import pytest

import league_market as lm
import managed_leagues as ml
import rfa_system as rfa
from game_classes import Contract, Player, PlayerPosition, Team

ORDER = [PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
         PlayerPosition.RIGHT_WING, PlayerPosition.LEFT_DEFENSE,
         PlayerPosition.RIGHT_DEFENSE, PlayerPosition.GOALIE]


@pytest.fixture(autouse=True)
def _ratings(monkeypatch):
    monkeypatch.setattr(Player, "overall_rating",
                        lambda self, *a: self.test_rating)
    random.seed(4)


def _man(i, rating=62, nation="Sweden", age=26, years=1):
    p = Player(first_name=f"A{i}", last_name=f"B{i}", age=age,
               primary_position=ORDER[i % 6])
    p.nationality, p.test_rating = nation, rating
    p.contract = Contract(salary=900_000, years_remaining=years)
    return p


def _world(men=10, pool=(), day=date(2027, 7, 10)):
    code = ml.clubs("SHL")
    teams = []
    for name, city in code[:2]:
        t = Team(team_name=name, city=city, division="", conference="")
        t.league_name = "SHL"
        for i in range(men):
            t.add_player(_man(len(teams) * 100 + i), "roster")
        teams.append(t)
    user = Team(team_name="Boston Bruins", city="Boston", division="",
                conference="")
    user.league_name = "National Hockey League"
    lg = NS(teams=teams + [user], free_agents=list(pool), season_year=2027)
    return NS(league=lg, user_team=user, current_date=day,
              add_news=lambda *a, **k: None)


def _summer(gm, days=70):
    for _ in range(days):
        lm.shop(gm)


def test_a_short_squad_fills_up_over_the_summer():
    gm = _world(pool=[_man(1000 + i) for i in range(120)])
    _summer(gm)
    for team in gm.league.teams[:2]:
        assert len(team.roster) == sum(lm.SQUAD.values())
        assert sum(lm._position(p) == "G" for p in team.roster) >= 2
        assert all(p.contract.years_remaining > 0 for p in team.roster)
    assert len(gm.league.free_agents) == 120 - 30
    assert not gm.league.teams[2].roster        # the NHL has its own GMs


def test_imports_stars_and_passengers_are_left_alone():
    pool = ([_man(1000 + i, nation="Canada") for i in range(60)]
            + [_man(2000 + i, rating=84) for i in range(60)]
            + [_man(3000 + i, rating=40) for i in range(60)])
    gm = _world(pool=pool)
    _summer(gm)
    for team in gm.league.teams[:2]:
        signed = [p for p in team.roster if p in pool]
        assert all(p.nationality == "Canada" for p in signed)
        assert 0 < len(signed) <= 8


def test_the_users_club_signs_nobody_by_itself():
    gm = _world(pool=[_man(1000 + i) for i in range(60)])
    gm.user_team = gm.league.teams[0]
    _summer(gm)
    assert len(gm.league.teams[0].roster) == 10


def test_in_season_only_a_club_short_of_men_signs():
    gm = _world(men=24, pool=[_man(1000 + i) for i in range(60)],
                day=date(2027, 12, 1))
    assert lm.shop(gm) == 0
    for p in gm.league.teams[0].roster[:5]:
        p.is_injured = True
    _summer(gm, 10)
    assert len(gm.league.teams[0].roster) > 24
    assert len(gm.league.teams[1].roster) == 24


def test_no_restricted_free_agents_outside_the_nhl():
    gm = _world()
    young = gm.league.teams[0].roster[0]
    young.age, young.contract.years_remaining = 21, 0
    assert rfa.is_ufa(young) and not rfa.is_rfa(young)
    gm.league.teams[2].add_player(young, "roster")
    assert rfa.is_rfa(young)


def test_clubs_keep_about_half_of_their_own():
    gm = _world(men=25)
    for team in gm.league.teams[:2]:
        for p in team.roster:
            p.contract.years_remaining = 0
    kept = lm.keep_own(gm.league, gm.league.teams)
    assert 12 <= kept <= 38
    assert kept == sum(p.contract.years_remaining > 0
                       for t in gm.league.teams[:2] for p in t.roster)
