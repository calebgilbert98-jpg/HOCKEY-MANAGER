"""Injuries report spice (Caleb 2026-12-29): light availability rows
on the Morale screen's Injuries tab + physio header, and the two
plainest sibling reports (Discipline, Condition) light-spiced.
Lighter than roster people-rows: portrait, club accent, severity +
return pills, recovery timeline -- no OVR/POT/form."""
import os
import sys
from datetime import date
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


def _player(i, name, pos=Pos.CENTER, **kw):
    p = NS(id=i, full_name=name, primary_position=pos,
           secondary_positions=[], age=27, jersey_number=i + 10,
           team_name="Toronto Maple Leafs", morale=70, happiness=70,
           captaincy="", is_injured=False, injury_type="None",
           last_injury="None", games_remaining_injured=0,
           career_games_missed=10, days_missed=5, ir_status="None",
           ir_placed_date="", suspension_games_remaining=0,
           suspension_reason="", controversy_history=[],
           injury_history=[], condition=88.0, game_energy=90.0,
           overall_rating=lambda: 85)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def _game(roster, schedule=None, teams=None):
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              ahl_roster=[], prospects=[], staff=[], wins=20, losses=12,
              ot_losses=3)
    league = NS(teams=teams or [team], schedule=schedule or [],
                free_agents=[], season_year=2026)
    gm = NS(user_team=team, league=league, current_date="2026-12-29")
    game = NS(game_manager=gm, user_team=team, league=league,
              current_date="2026-12-29")
    return game, team, league


def _mw():
    opened = []
    mw = NS(show_player=lambda p: opened.append(p),
            show_screen=lambda *_a: None)
    mw.opened = opened
    return mw


def _all_text(widget):
    from PySide6.QtWidgets import QLabel, QPushButton
    bits = [w.text() for w in widget.findChildren(QLabel)]
    bits += [w.text() for w in widget.findChildren(QPushButton)]
    return " | ".join(bits)


# ----------------------------------------------------------------------
# Pure helpers
# ----------------------------------------------------------------------

def test_severity_bands_and_ir():
    from native_ui.screens.availability_rows import severity_for
    assert severity_for(0)[0] == "Due back"
    assert severity_for(2)[0] == "Day-to-day"
    assert severity_for(9)[0] == "Week-to-week"
    assert severity_for(9, "IR")[0] == "Week-to-week · IR"
    assert severity_for(20)[0] == "Long-term"
    assert severity_for(3, "LTIR")[0] == "Long-term · LTIR"
    # worse band = redder pill
    assert severity_for(20)[1] != severity_for(2)[1]


def test_injury_progress_uses_recorded_total_only():
    from native_ui.screens.availability_rows import injury_progress
    p = _player(1, "Hurt Guy", is_injured=True,
                injury_type="Knee sprain", games_remaining_injured=6,
                injury_history=[{"type": "Knee sprain", "games": 10}])
    assert injury_progress(p) == (4, 10, 6)
    # no recorded total -> unknown, never faked
    p2 = _player(2, "Old Save", is_injured=True,
                 injury_type="Back spasms", games_remaining_injured=6)
    assert injury_progress(p2) == (None, None, 6)
    # history for a different injury does not count
    p3 = _player(3, "Other Hurt", is_injured=True,
                 injury_type="Wrist fracture",
                 games_remaining_injured=6,
                 injury_history=[{"type": "Knee sprain", "games": 10}])
    assert injury_progress(p3) == (None, None, 6)


def test_return_label_from_schedule():
    from native_ui.screens.availability_rows import (
        return_label, upcoming_team_dates)
    sched = [
        {"date": "2026-12-27", "home_team": "Toronto Maple Leafs",
         "away_team": "Boston Bruins"},                      # past
        {"date": "2026-12-30", "home_team": "Toronto Maple Leafs",
         "away_team": "Boston Bruins", "home_score": 3},     # played
        {"date": "2027-01-02", "home_team": "Boston Bruins",
         "away_team": "Toronto Maple Leafs"},
        (date(2027, 1, 5), "Toronto Maple Leafs", "Ottawa Senators"),
        {"date": "2027-01-08", "home_team": "Toronto Maple Leafs",
         "away_team": "Montreal Canadiens"},
        {"date": "2027-01-03", "home_team": "Boston Bruins",
         "away_team": "Ottawa Senators"},                    # not ours
    ]
    league = NS(schedule=sched)
    dates = upcoming_team_dates(league, "Toronto Maple Leafs",
                                "2026-12-29")
    assert dates == [date(2027, 1, 2), date(2027, 1, 5),
                     date(2027, 1, 8)]
    # misses 2 fixtures, back for the third
    assert return_label(2, dates) == "est. back Jan 8"
    assert return_label(0, dates) == "due back"
    # schedule runs out -> honest games count
    assert return_label(9, dates) == "back in 9 games"
    assert return_label(1, []) == "back in 1 game"


# ----------------------------------------------------------------------
# Morale Injuries tab
# ----------------------------------------------------------------------

def _injured_roster():
    return [
        _player(1, "Healthy Star"),
        _player(2, "Long Termer", Pos.LEFT_DEFENSE, is_injured=True,
                injury_type="Knee sprain", games_remaining_injured=18,
                ir_status="LTIR", ir_placed_date="2026-12-10",
                injury_history=[{"type": "Knee sprain", "games": 24}]),
        _player(3, "Day Todayer", Pos.RIGHT_WING, is_injured=True,
                injury_type="Upper-body injury",
                games_remaining_injured=2,
                injury_history=[{"type": "Upper-body injury",
                                 "games": 3}]),
        _player(4, "Ir Only", Pos.GOALIE, is_injured=False,
                injury_type="Groin strain", games_remaining_injured=9,
                ir_status="IR", ir_placed_date="2026-12-20"),
    ]


def test_morale_injuries_tab_rows_pills_timeline(app):
    from PySide6.QtWidgets import QProgressBar
    from native_ui.screens.morale import MoraleScreen
    sched = [{"date": "2027-01-%02d" % d,
              "home_team": "Toronto Maple Leafs",
              "away_team": "Boston Bruins"} for d in range(2, 28, 2)]
    game, _team, _league = _game(_injured_roster(), schedule=sched)
    mw = _mw()
    scr = MoraleScreen(game, mw)
    assert scr._tabs.tabText(1) == "Injuries (3)"
    scr._tabs.setCurrentIndex(1)
    app.processEvents()
    text = _all_text(scr._injuries_tab)
    for want in ("Long Termer", "Knee sprain", "Long-term · LTIR",
                 "Day Todayer", "Day-to-day", "Ir Only",
                 "Week-to-week · IR", "est. back",
                 "6 of 24 games served", "on LTIR since 2026-12-10"):
        assert want in text, want
    # He is fit: only the watch list has him.
    assert "Healthy Star" not in text
    assert scr._worn_table.item(0, 0).text().startswith("Healthy Star")
    bars = scr._injuries_tab.findChildren(QProgressBar)
    # Long Termer + Day Todayer have recorded totals; Ir Only doesn't
    assert sorted((b.value(), b.maximum()) for b in bars) == \
        [(1, 3), (6, 24)]
    # name click opens the profile (existing show_player pattern)
    from PySide6.QtWidgets import QPushButton
    btn = [b for b in scr._injuries_tab.findChildren(QPushButton)
           if "Long Termer" in b.text()][0]
    btn.click()
    assert [p.full_name for p in mw.opened] == ["Long Termer"]
    scr.hide()


def test_morale_injuries_tab_all_clear(app):
    from native_ui.screens.morale import MoraleScreen
    game, _t, _l = _game([_player(1, "Healthy Star")])
    scr = MoraleScreen(game, _mw())
    assert scr._tabs.tabText(1) == "Injuries"
    scr._tabs.setCurrentIndex(1)
    app.processEvents()
    assert "All clear" in _all_text(scr._injuries_tab)
    scr.hide()


# ----------------------------------------------------------------------
# Sibling reports
# ----------------------------------------------------------------------

def test_discipline_rows_have_identity_and_ban_pill(app):
    from native_ui.screens.systems_discipline import (
        SystemsDisciplineScreen)
    bad = _player(5, "Bad Actor", suspension_games_remaining=6,
                  suspension_reason="Illegal check to the head",
                  controversy_history=[{
                      "type": "suspension",
                      "description": "Illegal check to the head",
                      "date": "2026-12-27"}])
    game, team, _l = _game([bad])
    mw = _mw()
    scr = SystemsDisciplineScreen(game, mw)
    scr.refresh()
    app.processEvents()
    text = _all_text(scr)
    for want in ("Bad Actor", "Illegal check to the head", "Long ban",
                 "back in 6 games"):
        assert want in text, want
    from PySide6.QtWidgets import QPushButton
    btn = [b for b in scr.findChildren(QPushButton)
           if "Bad Actor" in b.text()][0]
    btn.click()
    assert [p.full_name for p in mw.opened] == ["Bad Actor"]
    scr.hide()


def test_condition_table_decorates_with_real_player(app):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableWidget
    from native_ui.screens.systems_condition import (
        SystemsConditionScreen)
    roster = [_player(1, "Fresh Legs"), _player(2, "Worn Down")]
    game, _t, _l = _game(roster)
    scr = SystemsConditionScreen(game, _mw())
    scr.refresh()
    app.processEvents()
    tables = scr.findChildren(QTableWidget)
    assert tables and tables[0].rowCount() == 2
    table = tables[0]
    # portrait icon + jersey number on the name cell (was player=None)
    names = [table.item(i, 0).text() for i in range(2)]
    assert any("#" in n for n in names), names
    assert all(not table.item(i, 0).icon().isNull() for i in range(2))
    # tier cell carries pill colours for the delegate
    assert table.item(0, 3).data(Qt.UserRole + 2)
    scr.hide()
