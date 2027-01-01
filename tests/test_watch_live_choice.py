"""Game day: the GM's choice to watch leads to the Watch screen."""
import json
import os
from datetime import date
from types import SimpleNamespace as NS

import pytest

import settings_store
import user_paths
from native_ui.main_window import MainWindow
from native_ui.screens import settings


@pytest.fixture
def window(tmp_path, monkeypatch):
    path = str(tmp_path / "settings.json")
    monkeypatch.setattr(user_paths, "settings_path", lambda: path)
    monkeypatch.setattr(user_paths, "user_data_dir", lambda: str(tmp_path))
    mine, other = NS(team_name="Mine"), NS(team_name="Other")
    day = date(2026, 11, 3)
    game = {"date": day, "home_team": mine, "away_team": other}
    gm = NS(current_date=day, user_team=mine, _game_day_resolution=None,
            league=NS(schedule=[game]), user_settings={})
    shown = []
    win = NS(game=gm, shown=shown, show_screen=shown.append,
             answer="quick", entry=game)
    win._notify_ask_game_mode = lambda home, away: win.answer
    win.go = lambda: MainWindow._watch_todays_game(win)
    return win


def test_watch_opens_the_game(window):
    settings.set_watch_mode("watch", window.game)
    assert settings.get_watch_mode() == "watch"
    assert window.game.user_settings["simulation"]["user_game_mode"] == "watch"
    assert window.go() and window.shown == ["watch"]


def test_ask_follows_the_answer(window):
    assert settings.get_watch_mode() == "ask"
    assert not window.go()
    window.answer = "watch"
    assert window.go() and window.shown == ["watch"]


@pytest.mark.parametrize("change", [
    {"watched": True}, {"preseason": True}, {"date": date(2026, 11, 4)}])
def test_days_with_nothing_to_watch_go_straight_on(window, change):
    settings.set_watch_mode("watch")
    window.entry.update(change)
    assert not window.go()


def test_quick_and_an_answered_bundle_are_not_asked_again(window):
    window.answer = "watch"
    settings.set_watch_mode("quick")
    assert not window.go()
    settings.set_watch_mode("ask")
    window.game._game_day_resolution = {"date": window.game.current_date}
    assert not window.go()


def test_a_failed_write_leaves_the_old_settings(window, tmp_path, monkeypatch):
    path = user_paths.settings_path()
    settings_store.write_settings({"a": 1}, path)
    with pytest.raises(TypeError):
        settings_store.write_settings({"a": object()}, path)
    assert json.load(open(path)) == {"a": 1}
    assert os.listdir(tmp_path) == ["settings.json"]
