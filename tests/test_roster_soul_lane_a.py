"""Lane A roster soul: identity band, grouped rows, pills/avatars,
form/morale/health icons, preseason last-season (LS) stats, fill."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt


def _player(pid, name, pos, ovr, **kw):
    p = NS(id=pid, full_name=name, primary_position=pos, age=kw.get("age", 26),
           overall_rating=lambda o=ovr: o, overall=ovr / 100,
           potential=ovr + 4, potential_grade="B", potential_band=None,
           morale=kw.get("morale", 72), jersey_number=kw.get("num", 9),
           games_played=kw.get("gp", 0), goals=kw.get("g", 0),
           assists=kw.get("a", 0), points=kw.get("g", 0) + kw.get("a", 0),
           plus_minus=kw.get("pm", 0), wins=0, losses=0,
           save_percentage=0.0, goals_against_avg=0.0,
           prior_season_stats=kw.get("prior"), season_history=kw.get("hist", []),
           last_season=kw.get("last"),
           contract=NS(salary=3_000_000, years_remaining=3),
           captaincy=None, is_injured=kw.get("injured", False),
           ir_status="IR" if kw.get("injured") else "None",
           recent_game_grades=kw.get("grades", []),
           mesh_form=kw.get("mesh", 0.0), playing_where="NHL")
    return p


def _prior(gp=70, g=25, a=40, pm=12, w=0, l=0, sv=0.0):
    return NS(games_played=gp, goals=g, assists=a, plus_minus=pm,
              wins=w, losses=l, save_percentage=sv,
              goals_against_avg=2.6, shutouts=2)


def _roster():
    return [
        _player("f1", "Alpha Wing", "LW", 91, num=13, prior=_prior(),
                grades=[80, 85, 90], morale=88),
        _player("f2", "Beta Centre", "C", 84, num=37, prior=_prior(60, 10, 20, -3),
                grades=[30, 35, 40], morale=30),
        _player("d1", "Gamma Defense", "LD", 87, num=4, prior=_prior(75, 8, 30, 20)),
        _player("g1", "Delta Goalie", "G", 89, num=30,
                prior=_prior(55, 0, 0, 0, w=32, l=15, sv=0.918)),
        _player("f3", "Epsilon Wing", "RW", 76, num=71, injured=True,
                prior=_prior(50, 5, 5, -9)),
    ]


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def _col(tbl, label):
    return [tbl.horizontalHeaderItem(c).text()
            for c in range(tbl.columnCount())].index(label)


def test_grouped_rows_ls_stats_pills_icons(app):
    from native_ui.screens.roster import RosterTable
    tbl = RosterTable()
    tbl.resize(1570, 744)
    tbl.set_players(_roster())
    # 3 group headers + 5 players, in F/D/G order
    assert tbl.rowCount() == 8
    headers = [tbl.item(r, 0).text() for r in range(tbl.rowCount())
               if tbl.row_player(r) is None]
    assert [h.split("·")[0].strip() for h in headers] == \
        ["Forwards", "Defence", "Goalies"]
    assert "avg" in headers[0] and "Alpha Wing" in headers[0]
    # Preseason: LS headers + last-season numbers, not zeros
    assert tbl.stats_ls is True
    gp, pts = _col(tbl, "GP LS"), _col(tbl, "PTS/SV% LS")
    assert tbl.item(1, gp).text() == "70"
    assert tbl.item(1, pts).text() == "65"
    # Goalie G/W, A/L, PTS/SV% carry W/L/SV% (header says so)
    assert tbl.item(7, _col(tbl, "G/W LS")).text() == "32"
    assert tbl.item(7, pts).text() == ".918"
    # Pills: jersey/pos/ovr carry bg+fg for the delegate
    for label in ("#", "POS", "OVR"):
        item = tbl.item(1, _col(tbl, label))
        assert item.data(Qt.UserRole + 2) and item.data(Qt.UserRole + 3)
    assert tbl.item(1, 0).text() == "#13"
    # Avatar face/initials icon + morale/health icons present
    assert not tbl.item(1, _col(tbl, "PLAYER")).icon().isNull()
    assert not tbl.item(1, _col(tbl, "MORALE")).icon().isNull()
    assert not tbl.item(1, _col(tbl, "HEALTH")).icon().isNull()
    # Form (PD-14): simple avg of last-5 game ratings /10 with a
    # star -- Alpha (8.0+8.5+9.0)/3=8.5, Beta (3.0+3.5+4.0)/3=3.5
    assert tbl.item(1, _col(tbl, "FORM")).text() == "8.5 \u2605"
    assert tbl.item(2, _col(tbl, "FORM")).text() == "3.5 \u2605"
    assert tbl.item(3, _col(tbl, "HEALTH")).text() == "IR"
    # PLAYER sane, columns fill the viewport
    assert tbl.columnWidth(_col(tbl, "PLAYER")) <= 270
    total = sum(tbl.columnWidth(c) for c in range(tbl.columnCount()))
    assert total >= tbl.viewport().width() - 24


def test_current_season_stats_not_ls_and_sort_within_groups(app):
    from native_ui.screens.roster import RosterTable
    players = _roster()
    for p in players:
        p.games_played, p.goals, p.assists = 10, 3, 4
    tbl = RosterTable()
    tbl.set_players(players)
    assert tbl.stats_ls is False
    assert tbl.item(1, _col(tbl, "GP")).text() == "10"
    # Sorting by OVR desc reorders inside groups; headers stay first
    tbl.sortByColumn(_col(tbl, "OVR"), Qt.DescendingOrder)
    assert tbl.row_player(0) is None
    assert tbl.row_player(1).full_name == "Alpha Wing"
    assert tbl.row_player(4) is None  # DEFENCE header after 3 forwards
    assert tbl.row_player(5).full_name == "Gamma Defense"
    tbl.sortByColumn(_col(tbl, "OVR"), Qt.AscendingOrder)
    assert tbl.row_player(1).full_name == "Epsilon Wing"
    assert tbl.row_player(4) is None


def test_last_season_sources(app):
    from native_ui.screens.roster import _display_stats
    hist = _player("h", "Hist Player", "C", 80, hist=[
        {"season": 2024, "gp": 80, "g": 1, "a": 1},
        {"season": 2025, "gp": 40, "g": 10, "a": 10},
        {"season": 2025, "gp": 30, "g": 5, "a": 5}])
    line, is_ls = _display_stats(hist)
    assert is_ls and line["gp"] == 70 and line["g"] == 15
    rookie = _player("r", "Rookie", "C", 70)
    line, is_ls = _display_stats(rookie)
    assert not is_ls and line["gp"] == 0  # no invented history


def test_screen_identity_band_filters_click(app):
    from PySide6.QtWidgets import QLabel
    from native_ui.screens.roster import RosterScreen
    roster = _roster()
    team = NS(team_name="Boston Bruins", division="Atlantic",
              conference="Eastern", roster=roster, ahl_roster=[],
              prospects=[], lineup={"LW1": roster[0], "G1": roster[3]},
              wins=0, losses=0, ot_losses=0, salary_cap=104_000_000)
    game = NS(user_team=team)
    game.game_manager = game
    opened = []
    mw = NS(game=game, show_player=opened.append,
            show_screen=lambda n: None)
    scr = RosterScreen(game, mw)
    scr.resize(1600, 1000)
    scr.show()
    scr.refresh()
    app.processEvents()
    texts = " | ".join(w.text() for w in scr.findChildren(QLabel))
    assert "Boston Bruins" in texts and "Preseason" in texts
    assert "Cap space" in texts and "5/23 NHL" in texts
    assert "last season (LS)" in scr._views["nhl"]["summary"].text()
    # Rows fill the table height (no black void) at 23-man scale:
    # here 8 rows cap at 34px, so just assert growth beyond 22px base.
    tbl = scr._views["nhl"]["table"]
    assert tbl.rowHeight(1) >= 30
    # Filter to defence: header + the one defenceman only
    scr._set_filter("nhl", "pos", "D")
    assert tbl.rowCount() == 2
    assert tbl.row_player(1).full_name == "Gamma Defense"
    scr._set_filter("nhl", "pos", "All")
    # Click profile: name cell routes the player object
    scr._on_cell_clicked("nhl", 1, 1)
    assert opened and opened[-1].full_name == "Alpha Wing"
    # Group header click is inert
    scr._on_cell_clicked("nhl", 0, 1)
    assert len(opened) == 1
