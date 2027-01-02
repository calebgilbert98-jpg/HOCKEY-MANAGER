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


def test_who_a_club_abroad_cannot_sign():
    gm = _world()
    club, nhl = gm.league.teams[0], gm.league.teams[2]
    star, canadian = _man(1, rating=84), _man(2, nation="Canada")
    assert "NHL" in lm.refusal(club, star)
    assert lm.refusal(nhl, star) == ""
    assert lm.refusal(club, canadian) == ""
    for i in range(8):
        club.add_player(_man(500 + i, nation="Canada"), "roster")
    assert "imports" in lm.refusal(club, canadian)
    assert lm.refusal(club, _man(3)) == ""


def test_a_real_league_has_no_second_copy():
    import pipeline_leagues as plg
    gm = _world()
    code = "SHL"
    gm.league.schedule = [
        {"date": date(2026, 9, 19), "home_team": gm.league.teams[0],
         "away_team": gm.league.teams[1], "league": code, "played": True,
         "home_score": 3, "away_score": 1},
        {"date": date(2027, 4, 2), "home_team": gm.league.teams[1],
         "away_team": gm.league.teams[0], "playoff": True,
         "series_id": "SHL-2026-01"}]
    assert ml.is_real(gm.league, code) and not ml.is_real(gm.league, "NL")
    assert plg.detail_for(gm.league, code) == "background"
    assert plg.detail_for(gm.league, "NL") != "background"
    view = ml.season_view(gm.league, code)
    assert [r["full"] for r in view["standings"]] and \
        len(view["standings"]) == 2
    assert view["recent"][0]["score"] == "3-1"
    assert view["upcoming"][0]["playoff"]
    assert len(view["players"]) == 20


def test_setup_offers_every_managed_league():
    import new_game_config as config
    for code in ml.RULES:
        names = config.preview_team_names(code)
        assert len(names) == config.WIZARD_LEAGUES[code]["teams"]
