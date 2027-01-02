"""Morale's Rivalries and Coach hiring tabs."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_injuries_report_spice import (  # noqa: E402,F401
    _all_text, _game, _mw, _player, app)


def _staff(name, role="HEAD_COACH"):
    from game_classes import StaffRole
    return NS(full_name=name, role=StaffRole[role], age=50, gm_trust=70,
              contract_years=2, salary=900000, id=name)


def _club(name, code="NHL", wins=5, losses=5):
    return NS(team_name=name, league_name=code, roster=[], wins=wins,
              losses=losses, ot_losses=0, staff=[_staff(f"{name} Coach")])


def _setup():
    game, team, league = _game([_player(1, "Our Man")])
    team.league_name = "NHL"
    team.staff = [_staff("Home Coach")]
    league.teams = [team, _club("Boston Bruins", wins=1, losses=9),
                    _club("Ottawa Senators"),
                    _club("Belleville Senators", code="AHL")]
    league.rivalries = []
    return game, team, league


def test_only_clubs_of_your_own_league_can_be_named(app):  # noqa: F811
    from native_ui.screens.morale import MoraleScreen
    game, _team, _league = _setup()
    scr = MoraleScreen(game, _mw())
    scr._load_rivalries()
    names = [scr._rival_team_pick.itemData(i)
             for i in range(scr._rival_team_pick.count())]
    assert names == ["Boston Bruins", "Ottawa Senators"]


def test_a_coach_feud_can_be_taken_back(app):  # noqa: F811
    import reputation_system as rs
    from native_ui.screens.morale import MoraleScreen
    from PySide6.QtWidgets import QPushButton
    game, team, league = _setup()
    scr = MoraleScreen(game, _mw())
    scr._declare_rivalry("coach", "Boston Bruins")
    scr._load_rivalries()
    assert rs.declared_rivalries_for(league.rivalries, team)
    back = [b for b in scr._rivalries_tab.findChildren(QPushButton)
            if b.text() == "Take it back"]
    assert back and back[0].isEnabled()
    back[0].click()
    assert not rs.declared_rivalries_for(league.rivalries, team)


def test_coach_tab_lists_the_worst_records_first(app):  # noqa: F811
    from native_ui.screens.coach_hiring_tab import hot_seats
    _g, team, league = _setup()
    assert [r[1] for r in hot_seats(league, team)] == [
        "Boston Bruins", "Ottawa Senators"]


def test_rivalry_page_is_the_same_view(app):  # noqa: F811
    from native_ui.screens.systems_rivalry import SystemsRivalryScreen
    game, _t, _l = _setup()
    assert "How heat works" in _all_text(SystemsRivalryScreen(game, _mw()))


def test_a_season_as_bars():
    from datetime import date
    from native_ui.widgets.season_strip import games_of
    us, them = NS(team_name="Us"), NS(team_name="Them")
    rows = [
        {"date": date(2026, 10, 9), "home_team": us, "away_team": them,
         "home_score": 4, "away_score": 1, "winner": us},
        {"date": date(2026, 10, 11), "home_team": them, "away_team": us,
         "home_score": 3, "away_score": 2, "winner": them, "overtime": True},
        {"date": date(2026, 10, 12), "home_team": them,
         "away_team": NS(team_name="Else"), "home_score": 1, "away_score": 0,
         "winner": them}]
    assert [(g[1], g[2]) for g in games_of("Us", rows)] == [
        (3, "W"), (-1, "OTL")]
    assert games_of("Us", rows)[1][0] == \
        "Oct 11: lost 2-3 at Them in overtime"


def test_races_are_run_by_your_own_league_only(app):  # noqa: F811
    from native_ui.screens.award_races import standings_of_races
    _g, team, league = _setup()
    team.roster = []
    assert standings_of_races(league, team, None)  # games played
    for t in league.teams:
        t.wins = t.losses = t.ot_losses = 0
    assert standings_of_races(league, team, None) == []
