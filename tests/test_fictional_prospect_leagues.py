"""Prospect leagues: real names in the normal game, invented names in a
fictional universe (Chris, 2026-12-31). Stdlib only, no Qt."""
import json
import os
import random
import sys
from datetime import date, timedelta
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
    for league in (NS(), NS(universe_pack=None)):
        assert up.prospect_league_seed(league) is None
        for code, spec in plg.LEAGUES.items():
            assert plg._label(league, code) == code
            assert plg._trophy(league, code) == spec["trophy"]
            for club in spec["clubs"]:
                assert plg._club(league, code, club["id"]) == club


def _play_season(league):
    """A full prospect season: fixtures, awards, playoffs, tables."""
    team = NS(team_name="Us", roster=[], prospects=[], staff=[])
    for n, code in enumerate(("OHL", "WHL", "QMJHL")):
        for k in range(6):
            team.prospects.append(NS(
                id=f"{code}{k}", full_name=f"Prospect {code} {k}", age=18,
                morale=70, primary_position="C",
                pipeline_state={"league": code, "route": "juniors",
                                "live": {"gp": 40, "pts": 30 + k}}))
    league.teams = [team]
    league.season_year = 2026
    news = []
    app = NS(sim_detail={c: "enhanced" for c in plg.LEAGUES}, news=news,
             add_news=news.append)
    day = date(2026, 9, 1)
    while day < date(2027, 6, 15):
        plg.advance_day(league, day, app=app)
        day += timedelta(days=1)
    return team, app


def _shown(league, team, app):
    """Everything a player could read, as text."""
    state = plg.ensure_state(league)
    out = [plg.tables_data(league, app=app), app.news,
           state["history"], [p.pipeline_state for p in team.prospects]]
    return json.dumps(out, default=str, ensure_ascii=False)


def test_fictional_season_never_shows_a_real_prospect_club():
    league = up.build_league(up.create_fictional_pack(seed=7))
    team, app = _play_season(league)
    text = _shown(league, team, app)
    assert '"champion_name": "' in text and "win the" in text
    leaked = [c["full"] for spec in plg.LEAGUES.values()
              for c in spec["clubs"] if c["full"] in text]
    # The college final is a round called "National Championship", so
    # look for trophies only where a trophy is shown.
    leaked += [spec["trophy"] for spec in plg.LEAGUES.values()
               if '"trophy": "%s"' % spec["trophy"] in text]
    assert leaked == []


def test_names_do_not_change_results():
    fictional = up.build_league(up.create_fictional_pack(seed=7))
    plain = up.build_league(up.create_fictional_pack(seed=7))
    plain.universe_pack = None
    tables = []
    for league in (fictional, plain):
        _team, app = _play_season(league)
        tables.append({
            code: [(r["club"], r["pts"], r["gf"], r["ga"])
                   for r in lg["standings"]]
            for code, lg in plg.tables_data(league, app=app)
            ["leagues"].items()})
    assert tables[0] == tables[1]


def test_older_fictional_career_drops_the_real_club_name():
    league = up.build_league(up.create_fictional_pack(seed=7))
    club = plg.LEAGUES["OHL"]["clubs"][0]
    st = {"league": "OHL", "route": "juniors", "club": club["id"],
          "club_by_league": {"OHL": club["id"]}, "club_name": club["full"]}
    plg.assign_club(league, NS(id="p"), st)
    assert st["club"] == club["id"]
    assert st["club_name"] != club["full"]
