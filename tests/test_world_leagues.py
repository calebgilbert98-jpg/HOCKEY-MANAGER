#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The world's leagues: listed in setup, followed on their own screen."""
import os
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pipeline_leagues as plg
import sim_detail_levels as sdl
import world_leagues as wl


def _league():
    return NS(teams=[], free_agents=[], draft_prospects=[],
              undrafted_pool=[], draft_reentries=[], prospect_world_pool=[],
              revolutionary_state={}, season_year=2026)


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_every_league_is_grouped_once_and_has_its_own_clubs():
    grouped = [c for _heading, codes in wl.GROUPS for c in codes]
    assert sorted(grouped) == sorted(plg.LEAGUES)
    for code, spec in plg.LEAGUES.items():
        assert wl.country_of(code), code
        for key in ("id", "full"):
            values = [c[key] for c in spec["clubs"]]
            assert len(set(values)) == len(values), code


def test_each_nation_reaches_its_home_league():
    import random

    import prospect_world as pw
    homes = {"Germany": "DNL", "Norway": "NOR", "Great Britain": "EIHL",
             "Japan": "ALIH", "Poland": "PHL", "Kazakhstan": "KAZ"}
    for nation, code in homes.items():
        kid = NS(age=18, nationality=nation, potential_grade="C",
                 world_track="depth")
        rng = random.Random(1)
        assert code in {pw.league_for(kid, rng) for _ in range(60)}, nation
    veteran = NS(age=23, nationality="Czechia", potential_grade="D",
                 world_track="depth")
    rng = random.Random(1)
    landed = {pw.league_for(veteran, rng) for _ in range(60)}
    assert not landed & pw._JUNIOR_LEAGUES, landed


def test_a_quiet_table_balances_and_its_champion_goes_in_the_book():
    league = _league()
    plg.ensure_season(league, 2026)
    rows = plg._view_only_rows(league, "OHL", 2026, date(2027, 4, 1))
    won = sum(r["w"] + r["otw"] for r in rows)
    games = sum(r["gp"] for r in rows) / 2
    assert abs(won - games) < games * 0.05
    champion = next(r["full"] for r in rows if r["champion"])
    later = plg._view_only_rows(league, "OHL", 2026, date(2027, 6, 1))
    assert next(r["full"] for r in later if r["champion"]) == champion
    plg.ensure_season(league, 2027)
    book = plg.champions_history(league, 5000)
    assert len(book) == len(plg.LEAGUES)
    assert next(h["club_name"] for h in book
                if h["league"] == "OHL") == champion


def test_full_detail_survives_a_save_for_a_league_you_manage_in():
    stored = sdl.normalize_detail({"KHL": "full", "ECHL": "quick"})
    import game_manager
    owner = next(c for c in vars(game_manager).values()
                 if isinstance(c, type) and "_league_sim_detail" in vars(c))
    app = NS(game_manager=NS(sim_detail=stored, user_league="NHL"))
    assert owner._league_sim_detail(app, "KHL") == "full"
    assert owner._league_sim_detail(app, "ECHL") == "quick"


def test_setup_offers_detail_for_every_league():
    _app()
    from native_ui.screens.setup import SetupScreen
    import new_game_config as ngc
    screen = SetupScreen(NS(league=None), NS())
    assert set(screen._world_combos) == set(plg.LEAGUES)
    screen._set_world_detail("enhanced")
    detail = screen._collect_config()["sim_detail"]
    assert {detail[c] for c in plg.LEAGUES} == {"enhanced"}
    kept = ngc.make_config(leagues=["NHL", "AHL"],
                           sim_detail=detail)["sim_detail"]
    assert kept["SHL"] == kept["KHL"] == "enhanced"
    screen._league_pills.set_selected(["NHL", "KHL"])
    screen._on_league_pills_changed()
    assert not screen._world_rows["KHL"].isEnabled()
    assert screen._collect_config()["sim_detail"]["KHL"] == "quick"


def test_the_screen_shows_a_league_and_changes_its_detail():
    _app()
    from native_ui.screens.world_leagues import WorldLeaguesScreen
    gm = NS(league=_league(), sim_detail={}, user_team=None)
    gm.game_manager = gm
    plg.ensure_season(gm.league, 2026)
    screen = WorldLeaguesScreen(gm, NS(show_player=lambda p: None))
    screen.league_combo.setCurrentIndex(screen.league_combo.findData("SHL"))
    assert screen.table.rowCount() == len(plg.LEAGUES["SHL"]["clubs"])
    assert "Enhanced" in screen.games_note.text()
    screen.detail_combo.setCurrentIndex(
        screen.detail_combo.findData("enhanced"))
    screen._set_detail()
    assert gm.sim_detail["SHL"] == "enhanced"
    assert screen.games_note.text() == ""
    assert screen.games.rowCount() > 0


def test_the_big_leagues_have_all_their_clubs():
    sizes = {"OHL": 20, "WHL": 23, "QMJHL": 18, "NCAA": 62, "KHL": 22,
             "Liiga": 17, "SHL": 14, "ECHL": 30, "NAHL": 36}
    assert {c: len(plg.LEAGUES[c]["clubs"]) for c in sizes} == sizes
    names = {c["full"] for c in plg.LEAGUES["OHL"]["clubs"]}
    assert {"London Knights", "Sarnia Sting"} <= names


def test_every_club_plays_its_season_even_with_an_odd_number():
    from collections import Counter
    for code, spec in plg.LEAGUES.items():
        played = Counter(side for f in plg.schedule(code, 2026, 1)
                         for side in (f["home"], f["away"]))
        assert set(played) == {c["id"] for c in spec["clubs"]}, code
        assert set(played.values()) <= {spec["games"], spec["games"] + 1}


def test_a_season_under_way_finishes_with_the_clubs_it_started_with():
    league = _league()
    plg.ensure_season(league, 2026)
    state = plg.ensure_state(league)
    table = state["seasons"]["2026"]["leagues"]["WHL"]["standings"]
    joined = [c["id"] for c in plg.LEAGUES["WHL"]["clubs"] if c.get("joined")]
    for cid in joined:
        del table[cid]
    state["last_advance"] = "2026-12-01"
    plg.ensure_season(league, 2026)
    assert len(table) == 16
    app = NS(game_manager=NS(sim_detail={"WHL": "enhanced"}))
    report = plg.advance_day(league, date(2027, 6, 1), app)
    assert "error" not in report
    assert len(plg.standings_table(league, "WHL", 2026, app)) == 16
    plg.advance_day(league, date(2027, 9, 20), app)
    assert len(plg.standings_table(league, "WHL", 2027, app)) == 23


def test_sixteen_go_to_the_playoffs_where_they_do():
    league = _league()
    app = NS(game_manager=NS(sim_detail={"OHL": "enhanced",
                                         "SHL": "enhanced"}))
    plg.advance_day(league, date(2027, 6, 1), app)
    rounds = plg.playoff_bracket(league, "OHL")["rounds"]
    assert [len(r["series"]) for r in rounds] == [8, 4, 2, 1]
    assert [r["name"] for r in rounds][0::3] == ["First round", "Final"]
    top = rounds[0]["series"][0]
    table = plg.standings_table(league, "OHL", 2026, app)
    assert (top["home"], top["away"]) == (table[0]["club"], table[15]["club"])
    assert len(plg.playoff_bracket(league, "SHL")["rounds"]) == 3
