"""The record book's chase, and a club's place on the league's numbers."""
import os
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from native_ui.screens.history_book import chase, chase_words, this_season
from native_ui.screens.team_analytics import best_and_worst
from native_ui.widgets.league_dots import ordinal, standing
from native_ui.widgets.rolling_goals import rolling


def _man(name, goals, playoffs=0, games=40, pos="C"):
    zero = dict(assists=0, wins=0, shutouts=0)
    return NS(id=name, full_name=name, primary_position=NS(value=pos),
              stats=NS(goals=goals, games_played=games, **zero),
              playoff_stats=NS(goals=playoffs, games_played=0, **zero))


def test_playoff_goals_do_not_break_a_season_record():
    a, b = _man("A", 50, playoffs=15), _man("B", 40)
    assert this_season(a, "goals") == 35
    team = NS(team_name="Us", roster=[a, b])
    book = NS(season_records={"Us": {"goals": {"value": 41}}},
              career_records={"Us": {"goals": {"value": 100}}},
              franchise_career={"Us": {"A": {"goals": 30}}})
    record, man, now = chase(book, team, "season_records", "goals", False)
    assert (man, now) == (b, 40)
    _r, man, now = chase(book, team, "career_records", "goals", False)
    assert (man, now) == (a, 65)
    assert chase_words(record, b, 42, 4)[0] == "Has broken it, by 1"
    assert chase_words(record, b, 41, 4)[0] == "Level with the record"
    assert "on pace to break it" in chase_words(record, b, 40, 4)[0]
    assert chase_words(record, b, 30, 1)[0] == "11 short with 1 game left"
    assert chase_words(record, b, 30, 0)[0] == "Finished 11 short"


def test_places_and_words():
    v = {"Us": 2.0, "A": 3.0, "B": 2.0, "C": 1.0}
    assert standing(v, "Us", True) == 2
    assert standing(v, "Us", False) == 2
    assert standing(v, "Nobody", True) is None
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 22, 31)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "22nd", "31st"]
    numbers = {k: {} for k in "gf ga sf sa sh sv pp pk".split()}
    numbers["gf"] = {"Us": 4, "A": 3, "B": 2, "C": 1}
    numbers["ga"] = {"Us": 4, "A": 3, "B": 2, "C": 1}
    assert best_and_worst(numbers, "Us") == (
        "Best at scoring, 1st of 4. Worst at keeping goals out, 4th.")


def test_rolling_goals():
    assert rolling([]) == []
    assert rolling([(4, 2)]) == [(4.0, 2.0)]
    assert rolling([(1, 0), (3, 2), (5, 4)], span=2) == [(2, 1), (4, 3)]


def test_every_club_has_its_own_place_in_history(monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from tests.test_lane_c_voids import _game, _mw, _texts
    from native_ui.screens.history import TABS, HistoryScreen
    game, _t, _r = _game()
    scr = HistoryScreen(game, _mw())
    scr.refresh()
    for i in range(len(TABS)):
        scr._tabs.setCurrentIndex(i)
    assert "Your first season is being written" in _texts(scr)
