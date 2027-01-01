"""The sidebar, the page header and the search box."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import contextlib
import datetime
import io
from types import SimpleNamespace as NS

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from native_ui import icons
from native_ui.wording import sentence


def _player(name):
    return NS(full_name=name, is_goalie=False, age=25)


@pytest.fixture(scope="module")
def win():
    app = QApplication.instance() or QApplication([])
    QSettings("Puck Dynasty", "Sidebar").clear()
    mine = NS(team_name="Testville Bears", wins=3, losses=1, ot_losses=2,
              roster=[_player("Oskar Lindqvist")], ahl_roster=[],
              prospects=[])
    other = NS(team_name="Harbour Gulls", roster=[_player("Ben Oskarsson")],
               ahl_roster=[], prospects=[])
    game = NS(league=NS(teams=[mine, other], schedule=[]), user_team=mine,
              current_date=datetime.date(2026, 11, 3))
    from native_ui.main_window import MainWindow
    with contextlib.redirect_stdout(io.StringIO()):
        w = MainWindow(game)
        w.resize(1600, 900)
        w.show()
        w.topbar.set_main_menu_mode(False)
        w.topbar.refresh_gating(True)
        w.topbar.set_page("roster", "Roster")
        w.sidebar.go_to("CLUB", "roster")
        app.processEvents()
    yield w
    w.hide()
    w.deleteLater()


def test_words_keep_the_short_forms():
    assert sentence("NHL ROSTER") == "NHL roster"
    assert sentence("TEAM LEADERS") == "Team leaders"
    assert sentence("McDavid's line") == "McDavid's line"
    assert sentence("") == ""


def test_every_section_has_an_icon():
    QApplication.instance() or QApplication([])
    from native_ui.widgets.shell import _ICONS
    assert set(_ICONS.values()) <= set(icons.names())
    for name in icons.names():
        image = icons.pixmap(name, "#ffffff", 20).toImage()
        assert any(image.pixelColor(x, y).alpha()
                   for x in range(image.width())
                   for y in range(image.height())), name


def test_sidebar_lists_the_open_section_and_marks_the_page(win):
    bar = win.sidebar
    assert bar.isVisible() and not bar.slim
    marked = [b.text() for b in bar.findChildren(QPushButton, "rail-link")
              if b.isVisible() and b.isChecked()]
    assert marked == ["Roster"]


def test_every_menu_page_is_in_the_sidebar(win):
    for section in win.topbar._nav_buttons:
        menu = win._nav_menus[section]
        win.sidebar.go_to(section, None)
        shown = {link._action for link in win.sidebar._links[section]}
        assert shown == {a for a in menu.actions()
                         if not a.isSeparator() and a.data() != "inbox"}
        assert all(a.data() for a in shown), section
    win.sidebar.go_to("CLUB", "roster")


def test_header_says_record_day_and_page(win):
    assert win.topbar.page_title.text() == "Roster"
    assert "3-1-2" in win.topbar.day_label.text()
    assert "Nov 3, 2026" in win.topbar.day_label.text()
    assert win.topbar.continue_btn.isVisible()


def test_folding_is_remembered(win):
    bar = win.sidebar
    bar.fit(1280)
    assert bar.slim
    bar.fit(1600)
    assert not bar.slim
    bar._fold()
    assert bar.slim
    bar.fit(1920)
    assert bar.slim, "the player's choice beats the window's width"
    bar._fold()
    assert not bar.slim
    QSettings("Puck Dynasty", "Sidebar").clear()


def test_search_finds_pages_clubs_and_players(win):
    box = win.topbar.jump
    assert box.matches("o") == []
    assert [r[0] for r in box.matches("osk")] == [
        "Oskar Lindqvist", "Ben Oskarsson"]
    assert box.matches("harbour")[0][:2] == ("Harbour Gulls", "Club")
    assert box.matches("tactics")[0][0] == "Tactics"


def test_search_says_nothing_hidden(win):
    for title, note, _go in win.topbar.jump.matches("osk"):
        assert not any(c.isdigit() for c in title + note)


def test_enter_opens_the_first_match_and_escape_puts_it_away(win):
    opened = []
    win.show_player = opened.append
    box = win.topbar.jump
    QTest.keyClicks(box, "oskar l")
    assert box.list.isVisible()
    QTest.keyClick(box, Qt.Key_Return)
    assert [p.full_name for p in opened] == ["Oskar Lindqvist"]
    assert box.text() == "" and not box.list.isVisible()
    QTest.keyClicks(box, "gulls")
    QTest.keyClick(box, Qt.Key_Escape)
    assert box.text() == "" and not box.list.isVisible()
    del win.show_player


def test_a_club_loses_its_city_before_it_is_cut():
    from PySide6.QtGui import QPainter, QPixmap
    from native_ui.widgets.matchup import Matchup
    QApplication.instance() or QApplication([])
    canvas = QPixmap(10, 10)
    p = QPainter(canvas)
    try:
        assert Matchup._fitting(p, "San Jose Sharks", 900) \
            == "San Jose Sharks"
        assert Matchup._fitting(p, "San Jose Sharks", 90) == "Sharks"
        assert Matchup._fitting(p, "Toronto Maple Leafs", 110) \
            == "Maple Leafs"
    finally:
        p.end()


def test_a_tall_home_keeps_its_second_row_while_it_is_edited(win):
    from native_ui.main_window import HUB_DEFAULT_VISIBLE, HUB_SECOND_ROW
    hub = win.hub
    base = set(HUB_DEFAULT_VISIBLE["panels"])
    hub._save_widget_prefs = lambda: None
    hub._has_form = True
    hub._hub_visible["panels"] = set(base)
    hub.set_view_height(600)
    assert hub._spare_panels() == ()
    hub.set_view_height(900)
    assert hub._spare_panels() == HUB_SECOND_ROW
    hub._set_hub_edit(True)
    assert hub._hub_visible["panels"] == base | set(HUB_SECOND_ROW)
    hub._set_hub_edit(False)
    assert hub._hub_visible["panels"] == base, "nothing was changed"
    hub._set_hub_edit(True)
    hub._hub_sizes["panels"]["inbox"] = 2
    hub._set_hub_edit(False)
    assert hub._hub_visible["panels"] == base | set(HUB_SECOND_ROW)
    hub._hub_sizes["panels"].pop("inbox")
    hub._hub_visible["panels"] = set(base)


def test_the_menu_goes_where_the_theme_puts_it(win, monkeypatch):
    from PySide6.QtCore import Qt
    from native_ui import skin
    monkeypatch.setattr(skin._State, "app", skin.clean({}))
    monkeypatch.setattr(skin._State, "pages", {})
    main = win
    bar = main.sidebar
    for place, area in (("top", Qt.TopToolBarArea),
                        ("right", Qt.RightToolBarArea),
                        ("left", Qt.LeftToolBarArea)):
        skin._State.app = skin.clean({**skin.app(), "menu": place})
        main.place_menu()
        assert main.toolBarArea(bar.holder) == area
        bar.holder.setVisible(True)
        for width in (1024, 1280, 1600):
            main.resize(width, 1000)    # the side menu scrolls if short
            for _ in range(4):
                QApplication.processEvents()
            spots = [b.mapTo(bar, b.rect().topLeft()) for b in bar._buttons()]
            along = [p.x() if place == "top" else p.y() for p in spots]
            assert along == sorted(set(along)), (place, width, along)
        if place == "top":
            last = bar._buttons()[-1]
            assert last.mapTo(bar, last.rect().topRight()).x() <= bar.width()
