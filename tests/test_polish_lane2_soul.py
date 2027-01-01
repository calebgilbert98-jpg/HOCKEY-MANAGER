"""Polish lane 2 SOUL: camp ratings/scrimmages heroes, archetype
pill (no light blue), shared rating ramp, theme cell-colour fix."""
import os
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _player(pid, name, pos, age, ovr, ratings, standout=False):
    return NS(id=pid, full_name=name, primary_position=pos, age=age,
              overall=ovr, overall_rating=lambda ovr=ovr: ovr,
              potential=ovr + 4, jersey_number=10 + pid, captaincy="",
              is_injured=False, on_waivers=False,
              camp_ratings=ratings,
              camp_avg=sum(ratings) / len(ratings),
              camp_standout=standout, archetype="Two-Way Forward")


def _game():
    roster = [_player(0, "Star Centre", "CENTER", 27, 92,
                      [9.2, 8.8], True),
              _player(1, "Bubble Wing", "LEFT_WING", 21, 76,
                      [7.8, 8.1]),
              _player(2, "Depth Centre", "CENTER", 29, 72,
                      [4.8, 4.2])]
    team = NS(team_name="Boston Bruins", division="Atlantic",
              conference="Eastern", roster=roster, ahl_roster=[],
              prospects=[], camp_roster=roster, wins=0, losses=0,
              ot_losses=0,
              camp_scrimmages=[
                  {"date": "Sep 15", "red": 4, "white": 2,
                   "stars": ["Star Centre", "Bubble Wing"]},
                  {"date": "Sep 18", "red": 1, "white": 3,
                   "stars": ["Bubble Wing"]}])
    game = NS(user_team=team,
              league=NS(teams=[team], preseason_stories=[]),
              current_date=date(2026, 9, 20))
    return game, team


def _mw(game):
    return NS(show_screen=lambda *a: None, show_player=lambda p: None,
              _navigating=False, game=game)


def test_archetype_pill_no_light_blue_everywhere(app):
    from native_ui.screens.base import ARCHETYPE_PILL
    assert ARCHETYPE_PILL == ("#334155", "#ffffff")
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    for rel in ("native_ui/screens/camp.py",
                "native_ui/screens/base.py",
                "native_ui/widgets/player_table.py",
                "native_ui/screens/roster.py",
                "native_ui/screens/spice.py"):
        text = (root / rel).read_text()
        # Pos-pill C keeps its category hue in base/roster; the
        # archetype/info pill must not use the light-blue pair.
        if "camp" in rel or "player_table" in rel or "spice" in rel:
            assert "#bfe3ff" not in text, rel


def test_roster_ovr_pill_shared_ramp():
    from native_ui.screens.roster import _ovr_pill
    assert _ovr_pill(92)[0] == "#e8b34b"   # gold 85+
    assert _ovr_pill(87)[0] == "#e8b34b"   # was green
    assert _ovr_pill(78)[0] == "#166534"   # green 75-84
    assert _ovr_pill(72)[0] == "#334155"   # white tier 60-74
    assert _ovr_pill(55)[0] == "#7f1d1d"   # red <60


def test_theme_item_colour_does_not_override_foreground():
    from native_ui.theme import theme_qss
    qss = theme_qss()
    item_block = qss.split("QTableWidget::item {")[1].split("}")[0]
    assert "color:" not in item_block


def test_camp_ratings_and_scrimmages_soul(app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    from native_ui.screens.camp import CampScreen
    game, _team = _game()
    scr = CampScreen(game, _mw(game))
    scr.refresh()
    text = " | ".join(w.text() for w in scr.findChildren(QLabel))
    for needle in ("Camp Ratings — Red vs White", "Top average",
                   "Scrimmages — Red vs White", "Red wins"):
        assert needle in text, needle
    table = scr._ratings_table
    assert table.rowCount() == 3
    # Archetype pill is the shared white-on-slate, not light blue.
    arch = table.item(0, 3)
    assert arch.data(Qt.UserRole + 2) == "#334155"
    assert arch.data(Qt.UserRole + 3) == "#ffffff"
    # Avg pill on ramp: 9.0 gold, 4.5 red.
    assert table.item(0, 7).data(Qt.UserRole + 2) == "#e8b34b"
    assert table.item(2, 7).data(Qt.UserRole + 2) == "#7f1d1d"
    # Scrimmage result pills + stars.
    st = scr._scrims_table
    assert st.columnCount() == 4 and st.rowCount() == 2
    assert st.item(0, 2).text() == "RED WIN"
    assert st.item(1, 2).text() == "WHITE WIN"
    assert "★ Star Centre" in st.item(0, 3).text()


def test_almanac_analytics_history_heroes(app):
    from PySide6.QtWidgets import QLabel
    game, _team = _game()
    for mod, cls, needle in (
            ("almanac", "AlmanacScreen", "permanent record"),
            ("analytics", "AnalyticsScreen", "Analytics"),
            ("history", "HistoryScreen", "League History")):
        m = __import__(f"native_ui.screens.{mod}", fromlist=[cls])
        scr = getattr(m, cls)(game, _mw(game))
        scr.refresh()
        text = " | ".join(w.text() for w in scr.findChildren(QLabel))
        assert needle in text, (cls, needle)
