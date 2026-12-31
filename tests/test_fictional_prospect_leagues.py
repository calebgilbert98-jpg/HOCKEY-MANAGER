"""Prospect leagues: real names in the normal game, invented names in a
fictional universe (Chris, 2026-12-31). Stdlib only, no Qt."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pipeline_leagues as plg
import universe_packs as up


def _clubs(names):
    return [c for lg in names.values() for c in lg["clubs"].values()]


def test_every_league_and_club_gets_an_invented_name():
    names = up.fictional_prospect_leagues("seed|2026", plg.LEAGUES)
    assert set(names) == set(plg.LEAGUES)
    for code, spec in plg.LEAGUES.items():
        assert set(names[code]["clubs"]) == {c["id"] for c in spec["clubs"]}
    full = [c["full"] for c in _clubs(names)]
    assert len(full) == len(set(full))
    shorts = [v["short"] for v in names.values()]
    assert len(shorts) == len(set(shorts))
    assert not set(shorts) & set(plg.LEAGUES)


def test_no_real_club_city_league_or_trophy_survives():
    for seed in range(25):
        names = up.fictional_prospect_leagues(f"s{seed}", plg.LEAGUES)
        real_clubs = {c["full"] for s in plg.LEAGUES.values()
                      for c in s["clubs"]}
        real_cities = {c["city"] for s in plg.LEAGUES.values()
                       for c in s["clubs"]}
        assert not {c["full"] for c in _clubs(names)} & real_clubs
        assert not {c["city"] for c in _clubs(names)} & real_cities
        for code, spec in plg.LEAGUES.items():
            assert names[code]["name"] != spec["name"]
            assert names[code]["trophy"] != spec["trophy"]


def test_same_seed_same_names_and_game_random_untouched():
    random.seed(5)
    before = random.getstate()
    a = up.fictional_prospect_leagues("x|2026", plg.LEAGUES)
    b = up.fictional_prospect_leagues("x|2026", plg.LEAGUES)
    assert a == b
    assert a != up.fictional_prospect_leagues("y|2026", plg.LEAGUES)
    assert random.getstate() == before


def test_normal_game_keeps_real_names():
    assert up.prospect_league_names(NS(), plg.LEAGUES) is None
    assert up.prospect_league_names(NS(universe_pack=None),
                                    plg.LEAGUES) is None


def test_fictional_universe_gets_names_from_its_pack():
    pack = up.create_fictional_pack(seed=7)
    league = up.build_league(pack)
    names = up.prospect_league_names(league, plg.LEAGUES)
    assert names and set(names) == set(plg.LEAGUES)
    assert names == up.prospect_league_names(league, plg.LEAGUES)
