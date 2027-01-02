"""Next game and Discipline: full pages from real results."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_injuries_report_spice import (  # noqa: E402,F401
    _all_text, _mw, _player, app)


def _league():
    from datetime import date
    us = NS(team_name="Toronto Maple Leafs", roster=[_player(1, "Our Man")],
            wins=1, losses=1, ot_losses=0)
    them = NS(team_name="Boston Bruins", roster=[_player(2, "Their Man")],
              wins=1, losses=1, ot_losses=0)
    league = NS(teams=[us, them], free_agents=[], season_year=2026,
                rivalries=[], schedule=[
                    {"date": date(2026, 12, 30), "home_team": us,
                     "away_team": them}])

    def result(day, home, away, hs, as_):
        return {"date": day, "home_team": home, "away_team": away,
                "home_score": hs, "away_score": as_,
                "winner": home if hs > as_ else away,
                "team_stats": {
                    home.team_name: {"shots_on_goal": 30},
                    away.team_name: {"shots_on_goal": 20}}}
    gm = NS(user_team=us, league=league, current_date=date(2026, 12, 29),
            game_results=[result(date(2026, 12, 26), them, us, 2, 5),
                          result(date(2026, 12, 29), us, them, 1, 3)])
    return NS(game_manager=gm, user_team=us, league=league,
              current_date=gm.current_date)


def test_next_game_compares_the_clubs_from_results(app):  # noqa: F811
    from native_ui.screens.systems_circumstance import (
        CompareBars, SystemsCircumstanceScreen)
    scr = SystemsCircumstanceScreen(_league(), _mw())
    rows = {r[0]: r[1:3] for r in scr.findChildren(CompareBars)[0].rows}
    # Visitors (Boston) on the left, us on the right.
    assert rows["Goals a game"] == (2.5, 3.0)
    assert rows["Goals against"] == (3.0, 2.5)
    assert rows["Shots a game"] == (25, 25)
    text = _all_text(scr)
    for want in ("1 won, 1 lost", "Lost 1-3", "Back-to-back", "Going in"):
        assert want in text, want
    scr.hide()


def test_next_game_without_a_schedule_still_has_the_room(app):  # noqa: F811
    from native_ui.screens.systems_circumstance import (
        SystemsCircumstanceScreen)
    game = _league()
    game.league.schedule = []
    text = _all_text(SystemsCircumstanceScreen(game, _mw()))
    assert "No game on the schedule" in text
    assert "If it's close in the third" in text


def test_discipline_ranks_men_and_clubs(app):  # noqa: F811
    from PySide6.QtWidgets import QTableWidget
    from native_ui.screens.systems_discipline import SystemsDisciplineScreen
    game = _league()
    for club, pim in zip(game.league.teams, (4, 10)):
        club.roster[0].stats = NS(penalty_minutes=pim, games_played=2)
    scr = SystemsDisciplineScreen(game, _mw())
    assert "You are 2nd of 2" in _all_text(scr)
    men, clubs = scr.findChildren(QTableWidget)
    assert [men.item(0, c).text() for c in (3, 4)] == ["4", "2.0"]
    assert clubs.item(0, 1).text() == "Boston Bruins"
    scr.hide()
