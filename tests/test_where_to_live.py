# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Markets, towns, home and the flag (Chris, 2027-01-02)."""
import random
import statistics
from types import SimpleNamespace as NS

import pytest

import arena_atmosphere as aa
import player_decision as pd
import where_to_live as wl
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(8)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def clubs(game):
    return {t.team_name: t for t in game.league.teams
            if t.league_name == "National Hockey League"}


def club(name, **kw):
    return NS(team_name=name, city="", **kw)


def man(n=0, **kw):
    traits = dict(flair=65, confidence=68, determination=70, composure=70,
                  pressure_player=72, base_controversy=20, controversy=20,
                  ambition="money", age=29, birthplace="Stockholm",
                  nationality="Sweden", important_matches=70, focus=70,
                  consistency=70, team_name="", id=f"m{n}")
    traits.update(kw)
    return NS(**traits)


FLA, MTL, ANA, WPG = (club(n) for n in (
    "Florida Panthers", "Montréal Canadiens", "Anaheim Ducks",
    "Winnipeg Jets"))


def mean(call, **kw):
    return statistics.mean(call(man(n, **kw)) for n in range(150))


def test_some_just_want_the_sun_and_their_money():
    def gap(**kw):
        return mean(lambda p: wl.pull(p, FLA)[0] - wl.pull(p, WPG)[0], **kw)
    assert gap(ambition="good_life") > .4
    assert mean(wl.care, ambition="good_life") > 3 * mean(
        wl.care, ambition="cup")
    assert mean(lambda p: wl.ask_mult(p, FLA), ambition="good_life") < .93
    assert .95 < mean(lambda p: wl.ask_mult(p, FLA), ambition="cup") < 1.02


def test_no_place_is_right_for_everybody(clubs):
    men = [p for t in clubs.values() for p in t.roster][::4]
    best = {max(clubs, key=lambda n: wl.pull(p, clubs[n])[0]) for p in men}
    assert len(best) >= 12
    usual = [statistics.mean(wl.pull(p, t)[0] for p in men)
             for t in clubs.values()]
    assert .42 < statistics.mean(usual) < .55
    assert max(usual) < .72 and min(usual) > .28
    asks = [wl.ask_mult(p, t) for p in men for t in clubs.values()]
    assert .98 < statistics.mean(asks) < 1.02


def test_home_and_the_flag():
    here = dict(birthplace="Miami, FL", nationality="USA")
    assert mean(lambda p: wl.pull(p, FLA)[0], **here) > mean(
        lambda p: wl.pull(p, FLA)[0]) + .12
    flags = sorted((wl.allegiance(man(n)), n) for n in range(150))
    for who, mine, other in (("Boston, MA", FLA, MTL),
                             ("Halifax, NS", WPG, ANA)):
        keen, cool = (man(i, birthplace=who, nationality="")
                      for i in (flags[-1][1], flags[0][1]))
        assert wl._home(keen, mine)[0] > .1 and wl._home(
            keen, other)[0] < -.15
        assert abs(wl._home(cool, other)[0]) < .03
        assert "rather play in" in wl._home(keen, other)[1]
    assert wl._home(man(1), MTL) == (0.0, "")


def test_montreal_is_hard_on_losers_and_on_trouble():
    assert wl.hockey_town(MTL) == 1.0 > wl.hockey_town(ANA) + .6
    # The same men, in and out of the headlines.
    trouble, calm = (dict(controversy=c) for c in (85, 20))
    assert mean(lambda p: wl.pull(p, MTL)[0], **trouble) < mean(
        lambda p: wl.pull(p, MTL)[0], **calm) - .12
    assert any("microscope" in wl.pull(man(n, **trouble), MTL)[1]
               for n in range(60))
    from fan_sentiment import sentiment_baseline
    bad = ["L"] * 8 + ["W"] * 2
    assert sentiment_baseline(club(MTL.team_name, recent_results=bad)) < \
        sentiment_baseline(club(ANA.team_name, recent_results=bad)) - 8
    from reputation_system import record_controversy_event
    a, b = (NS(team_name=t.team_name, controversy=20, base_controversy=20,
               controversy_history=[], reputation=50) for t in (MTL, ANA))
    assert record_controversy_event(a, "outburst", 6) > \
        record_controversy_event(b, "outburst", 6)


def crowd(name, wins, losses):
    return aa.pregame_crowd(club(name, wins=wins, losses=losses, ot_losses=0,
                                 games_played=wins + losses), club("X"))


def test_a_mecca_is_loud_and_demanding_and_a_fair_weather_town_is_not():
    for won, lost in ((30, 10), (10, 30)):
        assert crowd(MTL.team_name, won, lost)["energy"] > crowd(
            ANA.team_name, won, lost)["energy"]
    swing = {n: crowd(n, 30, 10)["energy"] - crowd(n, 10, 30)["energy"]
             for n in (MTL.team_name, ANA.team_name)}
    assert swing[ANA.team_name] > 5 + swing[MTL.team_name]
    bad = {n: crowd(n, 10, 30) for n in swing}
    assert bad[MTL.team_name]["mood"] < bad[ANA.team_name]["mood"] - 8
    assert "A demanding crowd" in bad[MTL.team_name]["drivers"]


def test_the_crowd_gets_to_some_men_and_not_to_others():
    sure, shaky = (dict(composure=c, pressure_player=c, focus=c,
                        confidence=c, important_matches=c) for c in (95, 40))

    def shift(traits, where, mood):
        sim = NS(home_team=NS(team_name="H"), crowd={
            "energy": 85, "mood": mood, "town": 1.0})
        return aa.crowd_shift(man(team_name=where, **traits), sim)
    assert shift(shaky, "H", 50) > 0                    # lifted at home
    assert shift(shaky, "H", -50) < -.3 < 0 < shift(sure, "H", -50)
    assert shift(shaky, "A", 60) < -.3 < 0 < shift(sure, "A", 60)
    assert abs(shift({}, "A", 60)) < .15
    assert aa.crowd_shift(man(), NS(home_team=None)) == 0.0


def test_free_agents_and_no_trade_lists_ask(clubs):
    sun = [p for t in clubs.values() for p in t.roster
           if p.age >= 27][:60]
    fla, wpg = clubs["Florida Panthers"], clubs["Winnipeg Jets"]
    from trade_engine import _place_factor
    for p in sun:
        was, p.ambition = p.ambition, "good_life"
        assert wl.ask_mult(p, fla) < wl.ask_mult(p, wpg)
        worth = pd._market_value(p)
        better = [pd.contract_appeal(p, t, worth, 4)[0] for t in (fla, wpg)]
        assert better[0] > better[1]
        assert _place_factor(p, fla)[0] < _place_factor(p, wpg)[0]
        p.ambition = was


def test_coaches_too(clubs):
    from staff_market import acceptance_chance, ask_of
    boss = next(s for t in clubs.values() for s in t.staff
                if "Head Coach" in str(s.role.value))
    pulls = {n: wl.coach_pull(boss, t)[0] for n, t in clubs.items()}
    best, worst = max(pulls, key=pulls.get), min(pulls, key=pulls.get)
    assert pulls[best] > pulls[worst] + .1
    pay = ask_of(boss)
    assert acceptance_chance(boss, clubs[best], pay) > acceptance_chance(
        boss, clubs[worst], pay)
    from reputation_system import coach_job_appeal
    assert coach_job_appeal(boss, clubs[best])["score"] > \
        coach_job_appeal(boss, clubs[worst])["score"]


def test_every_engine_knows_the_building(clubs):
    from fight_night import FightNight
    from simulation import GameSim
    a, b = clubs["Montreal Canadiens"], clubs["Anaheim Ducks"]
    assert FightNight(a, b).crowd["town"] == 1.0
    sim = GameSim(a, b, atmosphere=aa.pregame_crowd(a, b))
    assert sim.crowd["town"] == 1.0
