"""HOME navigation: a visible mouse route back to the hub.

Defect: the topbar carries sections/INBOX/SAVE/GAME but no Home,
the brand is a plain label, and the GAME menu has no Hub item --
the only routes home were Esc (really Back; hub only at the
history root), the "1" key, or pressing Back repeatedly. Fix:
BaseScreen's identity band carries a career-gated ⌂ HOME button
on every screen; the player profile's custom header carries the
same shared button. Main menu / setup suppress the band and get
none (the menu's Continue is the route; pre-career there is no
hub to go home to).
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _player(name, pos, ovr):
    return NS(full_name=name, first_name=name.split()[0],
              last_name=name.split()[-1], primary_position=pos, age=27,
              is_goalie=(pos == "GOALIE"), overall_rating=lambda o=ovr: o,
              overall=ovr / 100.0,
              stats=NS(goals=3, assists=5, points=8, games_played=10),
              injury=None, is_injured=False, morale=72,
              salary=5_000_000, contract_years=3, id=name)


def _game(with_career=True):
    roster = [_player("F One", "CENTER", 88),
              _player("D One", "LEFT_DEFENSE", 86),
              _player("G One", "GOALIE", 87)]
    team = NS(team_name="Boston Bruins", division="Atlantic",
              conference="Eastern", roster=roster, lineup={},
              prospects=[], wins=7, losses=2, ot_losses=1, otl=1,
              goals_for=34, goals_against=22, cap_space=4_200_000,
              inbox=NS(messages=[]))
    game = NS(user_team=team if with_career else None,
              current_date=date(2026, 10, 21),
              league=NS(schedule=[], teams=[team]), game_results=[])
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue", [])
    game._team = team
    return game


def _window(game):
    from native_ui.main_window import MainWindow
    win = MainWindow(game=game)
    win.resize(1500, 900)
    win.show()
    _app().processEvents()
    return win


def _home_btns(win):
    from PySide6.QtWidgets import QPushButton
    return [b for b in win.findChildren(QPushButton)
            if b.objectName() == "home-btn" and b.isVisible()]


def _screen(win, name):
    scroll = win._screens[name]
    return scroll.widget() if hasattr(scroll, "widget") else scroll


def test_home_button_on_identity_band_screens_and_click_goes_hub():
    _app()
    win = _window(_game())
    for name in ("roster", "standings", "inbox"):
        win.show_screen(name)
        _app().processEvents()
        btns = _home_btns(win)
        assert len(btns) == 1, (name, [b.text() for b in btns])
        assert "HOME" in btns[0].text()
        assert btns[0].accessibleName() == "Home (hub)"
    # Click from deep in the nav: straight to hub, not one Back step.
    win.show_screen("roster")
    _app().processEvents()
    _home_btns(win)[0].click()
    _app().processEvents()
    assert win._current_screen == "hub"
    assert win.stack.currentWidget() is win._screens["hub"]
    win.close()


def test_home_button_on_player_profile_custom_header():
    _app()
    game = _game()
    win = _window(game)
    win.show_player(game._team.roster[0])
    _app().processEvents()
    btns = _home_btns(win)
    assert len(btns) == 1, [b.text() for b in btns]
    btns[0].click()
    _app().processEvents()
    assert win._current_screen == "hub"
    win.close()


def test_home_button_career_gated():
    _app()
    game = _game(with_career=False)
    win = _window(game)
    win.show_screen("settings")
    _app().processEvents()
    assert _home_btns(win) == []  # no hub-to-nowhere pre-career
    # Career arrives; next show of the same screen reveals it.
    game.user_team = game._team
    win.show_screen("hub")
    win.show_screen("settings")
    _app().processEvents()
    assert len(_home_btns(win)) == 1
    win.close()


def test_no_home_button_on_main_menu_or_setup():
    _app()
    win = _window(_game())
    for name in ("main_menu", "setup"):
        win.show_screen(name)
        _app().processEvents()
        assert _home_btns(win) == [], name
    win.close()


def test_fantasy_and_awards_inherit_identity_band():
    # Both are do-not-touch files; they get HOME purely by
    # inheriting BaseScreen's band (no _build_header override).
    from native_ui.screens.base import BaseScreen
    from native_ui.screens.fantasy_draft import FantasyDraftScreen
    from native_ui.screens.awards_ceremony import AwardsCeremonyScreen
    for cls in (FantasyDraftScreen, AwardsCeremonyScreen):
        assert issubclass(cls, BaseScreen)
        assert cls._build_header is BaseScreen._build_header
