"""Tour-2 lane 1: records widths, AHL affiliates/preseason, NHL
Leaders preseason, team roster fill, media journalists."""
import os
import random
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QTableWidget

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _player(name, pos, prior=None, hist=None):
    return SimpleNamespace(full_name=name, primary_position=pos,
                           prior_season_stats=prior,
                           season_history=hist or [])


def _prior(gp, g=0, a=0, w=0, sv=0, sa=0, svp=0.0, gaa=0.0, so=0):
    return SimpleNamespace(games_played=gp, goals=g, assists=a, wins=w,
                           saves=sv, shots_against=sa,
                           save_percentage=svp, goals_against_avg=gaa,
                           shutouts=so, plus_minus=3,
                           penalties_in_minutes=20)


# --- records / shared width fitting ------------------------------------

def test_fit_table_weights_fills_and_right_sizes_value(app):
    from native_ui.screens.stats import fit_table_weights
    t = QTableWidget(2, 3)
    t.setHorizontalHeaderLabels(["Category", "Holder", "Value"])
    t.resize(1500, 200)
    t.show()
    app.processEvents()
    fit_table_weights(t, [4.5, 4.5, 1.1])
    app.processEvents()
    widths = [t.columnWidth(c) for c in range(3)]
    assert sum(widths) >= 0.97 * t.viewport().width()
    assert widths[1] > 400          # Holder full names, not 'Ryan...'
    assert widths[2] < 220          # Value right-sized, not ~1300
    t.resize(900, 200)              # refits on table resize
    app.processEvents()
    assert sum(t.columnWidth(c) for c in range(3)) >= \
        0.97 * t.viewport().width()


# --- NHL Leaders preseason ---------------------------------------------

def test_last_season_leaders_from_prior_stats():
    from native_ui.screens.stats import last_season_leaders
    pairs = [
        (_player("Top Scorer", "C", _prior(82, 40, 60)), "Boston Bruins"),
        (_player("Goal Man", "RW", _prior(80, 55, 20)), "Boston Bruins"),
        (_player("Wall", "G", _prior(60, w=35, svp=0.925, gaa=2.2,
                                     so=5)), "Boston Bruins"),
        (_player("Cameo", "G", _prior(2, w=2, svp=0.990, gaa=0.5)),
         "Boston Bruins"),
        (_player("No Prior", "LW"), "Boston Bruins"),
    ]
    scorers, goals, goalies = last_season_leaders(pairs)
    assert [r["name"] for r in scorers] == ["Top Scorer", "Goal Man"]
    assert scorers[0]["pts"] == 100
    assert goals[0]["name"] == "Goal Man"
    assert [r["name"] for r in goalies] == ["Wall"]  # cameo excluded


def test_last_season_leaders_season_history_fallback():
    from native_ui.screens.stats import last_season_leaders
    p = _player("Traded", "C", None, hist=[
        {"season": 2024, "gp": 82, "g": 10, "a": 10},
        {"season": 2025, "gp": 40, "g": 20, "a": 25},
        {"season": 2025, "gp": 30, "g": 10, "a": 15},
    ])
    scorers, _, _ = last_season_leaders([(p, "Boston Bruins")])
    assert scorers[0]["gp"] == 70 and scorers[0]["pts"] == 70


# --- AHL affiliates ------------------------------------------------------

def test_ahl_affiliate_map_complete_and_resolved():
    from native_ui.screens.ahl import AHL_AFFILIATES, affiliate_name
    assert len(AHL_AFFILIATES) == 32
    prov = SimpleNamespace(team_name="Providence Bruins",
                           parent_team=None)
    assert affiliate_name(prov) == "Boston Bruins"
    # Resolved to the actual league club name (NY / Montreal variants).
    league = SimpleNamespace(teams=[
        SimpleNamespace(team_name="NY Rangers"),
        SimpleNamespace(team_name="Montréal Canadiens"),
        SimpleNamespace(team_name="Hartford Wolf Pack"),
        SimpleNamespace(team_name="Laval Rocket"),
    ])
    hartford = SimpleNamespace(team_name="Hartford Wolf Pack",
                               parent_team=None)
    laval = SimpleNamespace(team_name="Laval Rocket", parent_team=None)
    # farm shells are not NHL teams; without league_level both lists
    # overlap, but name resolution still finds the NHL club.
    assert affiliate_name(hartford, league) == "NY Rangers"
    assert affiliate_name(laval, league) == "Montréal Canadiens"
    # Live parent link wins over the map.
    parent = SimpleNamespace(team_name="Custom Club")
    farm = SimpleNamespace(team_name="Providence Bruins",
                           parent_team=parent)
    assert affiliate_name(farm, league) == "Custom Club"


# --- media journalists ---------------------------------------------------

def test_journalist_row_real_style_and_relationship():
    from enum import Enum
    from native_ui.screens.media_center import journalist_row

    class JT(Enum):
        CRITICAL = "Critical"

    j = SimpleNamespace(name="Jennifer Walsh", outlet="Sportsnet",
                        type=JT.CRITICAL, specialty="Prospects",
                        beat="National", relationship=-1)
    assert journalist_row(j) == ("Jennifer Walsh", "Sportsnet",
                                 "Critical", "Prospects", "Neutral (-1)")
    j.relationship = 6
    assert journalist_row(j)[4] == "Friendly (+6)"
    j.relationship = -8
    assert journalist_row(j)[4] == "Hostile (-8)"


def test_journalist_row_beat_reporter_fallback():
    from native_ui.screens.media_center import journalist_row
    r = SimpleNamespace(name="Katie Matheson", market="Boston Bruins",
                        archetype="stirrer", credibility=60.0,
                        fan_approval=50.0)
    row = journalist_row(r)
    assert row[2] == "Stirrer"
    assert row[4].startswith("Adversarial")


# --- integration: Boston save, all five screens --------------------------

@pytest.fixture(scope="module")
def window(app):
    os.chdir(REPO)
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    from game_manager import GameManager
    random.seed(20)
    gm = GameManager()
    gm.apply_startup_settings({
        "database_size": "Default", "fantasy_draft": False,
        "fog_of_war": True, "user_league": "NHL", "gm_name": "Tour"})
    gm.set_user_team("Boston Bruins")
    gm.setup_new_game()
    from native_ui.main_window import MainWindow
    w = MainWindow(game=gm)
    w.resize(1600, 950)
    w.show()
    app.processEvents()
    yield w
    w.close()


def _screen(app, window, name):
    window.show_screen(name)
    for _ in range(4):
        app.processEvents()
    scroll = window._screens[name]
    return scroll.widget() if hasattr(scroll, "widget") else scroll


def _visible_tables(screen):
    return [t for t in screen.findChildren(QTableWidget)
            if t.isVisible() and t.columnCount()]


def _assert_fills(t):
    total = sum(t.columnWidth(c) for c in range(t.columnCount()))
    assert total >= 0.92 * t.viewport().width(), (
        [t.horizontalHeaderItem(c).text()
         for c in range(t.columnCount())], total, t.viewport().width())


def test_boston_save_lane1_screens(app, window):
    # NHL Leaders preseason: last-season leaders, labelled, filled.
    stats = _screen(app, window, "stats")
    tables = _visible_tables(stats)
    assert tables and all(t.rowCount() > 0 for t in tables)
    for t in tables:
        _assert_fills(t)
    from PySide6.QtWidgets import QLabel
    texts = [lbl.text() for lbl in stats.findChildren(QLabel)]
    assert any("Preseason" in x and "last season" in x for x in texts)

    # Records tab: Holder readable, Value right-sized.
    for i in range(stats.tabs.count()):
        if stats.tabs.tabText(i) == "Records":
            stats.tabs.setCurrentIndex(i)
    for _ in range(4):
        app.processEvents()
    rec = [t for t in _visible_tables(stats)
           if t.columnCount() == 3
           and t.horizontalHeaderItem(1).text() == "Holder"]
    assert rec
    for t in rec:
        _assert_fills(t)
        assert t.columnWidth(1) > 300
        assert t.columnWidth(2) < 260

    # AHL preseason: affiliate for all 32, strength not zeros.
    ahl = _screen(app, window, "ahl")
    stand = ahl._stand_table
    headers = [stand.horizontalHeaderItem(c).text()
               for c in range(stand.columnCount())]
    assert "NHL Affiliate" in headers and "Farm Strength" in headers
    assert stand.rowCount() == 32
    aff_col = headers.index("NHL Affiliate")
    affiliates = [stand.item(r, aff_col).text()
                  for r in range(stand.rowCount())]
    assert all(affiliates)
    farm_col = headers.index("Farm Club")
    by_farm = {stand.item(r, farm_col).text(): affiliates[r]
               for r in range(stand.rowCount())}
    assert by_farm["Providence Bruins"] == "Boston Bruins"
    _assert_fills(stand)
    assert "Preseason" in ahl._stand_note.text()

    # Team: roster + leaders fill width, names full.
    team = _screen(app, window, "team")
    tables = _visible_tables(team)
    assert len(tables) >= 2
    for t in tables:
        _assert_fills(t)
    roster = max(tables, key=lambda t: t.rowCount())
    assert roster.columnWidth(0) > 300

    # Media: real styles, differentiated relationships, filled.
    media = _screen(app, window, "media_center")
    jt = media._journalist_table
    assert jt.rowCount() > 0
    styles = [jt.item(r, 2).text() for r in range(jt.rowCount())]
    rels = [jt.item(r, 4).text() for r in range(jt.rowCount())]
    assert all(s and s != "—" for s in styles)
    assert len(set(rels)) > 1, rels
    _assert_fills(jt)
