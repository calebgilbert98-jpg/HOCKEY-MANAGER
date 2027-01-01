"""Lane B soul/screens: roster-standard faces/pills/OVR on Contracts/
Captains/Goals/Compare, clickable compare suggestions, preseason goals,
draft-central preview (not fake event day), LS-seeded FORM, no wide
cols/hscroll, captains vacant-vs-cards + injured excluded, dressing
hierarchy not age-only, hub numbers reconcile."""
import os
import sys
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


def _player(pid, name, pos, ovr, **kw):
    return NS(id=pid, full_name=name, primary_position=pos,
              age=kw.get("age", 26), overall_rating=lambda o=ovr: o,
              overall=ovr / 100, potential_grade="B",
              leadership=kw.get("ldr", 70),
              morale=kw.get("morale", 72), jersey_number=kw.get("num", 9),
              stats=NS(games_played=0, goals=0, assists=0, wins=0,
                       save_percentage=0.0, goals_against_avg=0.0,
                       shutouts=0, shots_against=0, plus_minus=0,
                       penalties_in_minutes=0, hits=0, blocked_shots=0,
                       shots=0),
              last_season=kw.get("last"), prior_season_stats=None,
              season_history=[], season_goal=None,
              contract=NS(salary=3_000_000, cap_hit=3_000_000,
                          years_remaining=kw.get("yrs", 3),
                          no_movement_clause=False, no_trade_clause=False,
                          two_way=False),
              captaincy=kw.get("cap", ""), is_injured=kw.get("inj", False),
              ir_status="IR" if kw.get("inj") else "None",
              recent_game_grades=kw.get("grades", []), mesh_form=0.0,
              team_name="Toronto Maple Leafs")


def _game():
    roster = [
        _player("lw1", "Alpha Wing", Pos.LEFT_WING, 91, num=13, cap="C",
                ldr=88, last={"gp": 70, "g": 30, "a": 40}),
        _player("c1", "Beta Centre", Pos.CENTER, 88, num=37, ldr=80,
                last={"gp": 70, "g": 20, "a": 45}),
        _player("c2", "Young Centre", Pos.CENTER, 84, num=91, age=21,
                ldr=60, last={"gp": 60, "g": 15, "a": 25}),
        _player("rw1", "Gamma Wing", Pos.RIGHT_WING, 85, num=71, ldr=75),
        _player("ld1", "Delta Defense", Pos.LEFT_DEFENSE, 87, num=4, ldr=82),
        _player("rd1", "Old Fringe", Pos.RIGHT_DEFENSE, 68, num=2,
                age=38, ldr=55),
        _player("g1", "Zeta Goalie", Pos.GOALIE, 89, num=30, ldr=95),
        _player("x1", "Hurt Star", Pos.CENTER, 90, num=19, ldr=99,
                inj=True),
    ]
    team = NS(team_name="Toronto Maple Leafs", roster=roster, ahl_roster=[],
              division="Atlantic", conference="Eastern", wins=0,
              losses=0, ot_losses=0, cap_space=999,
              lineup={})
    league = NS(teams=[team], free_agents=[])
    gm = NS(user_team=team, league=league, current_date="2026-09-01")
    return NS(game_manager=gm, user_team=team, league=league), team, roster


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def _mw():
    return NS(show_screen=lambda *a: None, show_player=lambda p: None,
              _navigating=False)


def test_form_seeded_from_last_season(app):
    from native_ui.screens.base import form_text, last_season_line
    _g, _t, roster = _game()
    assert form_text(roster[0])[0] == "LS 70"      # not dead dash
    assert form_text(roster[3])[0] == "—"          # no LS, honest
    assert last_season_line(roster[1])["pts"] == 65
    # roster screen's own _form carries the same LS seed (not a dash)
    from native_ui.screens.roster import _form
    assert _form(roster[0])[0] == "LS 70"
    assert _form(roster[3])[0] == "—"
    goalie = _player("g9", "Seed Goalie", Pos.GOALIE, 88,
                     last={"gp": 55, "g": 0, "a": 1, "w": 31})
    assert _form(goalie)[0] == "LS 31W"


def test_no_wide_cols_no_hscroll(app):
    from native_ui.screens.base import distribute_column_widths
    from PySide6.QtCore import Qt
    widths = distribute_column_widths(
        [248, 56, 48, 64, 96, 180, 180],
        ["PLAYER", "POS", "AGE", "OVR", "POT", "GOAL", "PROGRESS"], 800)
    assert sum(widths) <= 800 and max(widths) <= 248
    narrow = distribute_column_widths([248] * 6, ["PLAYER"] * 6, 560)
    assert sum(narrow) <= 560
    from native_ui.widgets.player_table import PlayerTable
    tbl = PlayerTable()
    assert tbl.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff


def test_contracts_faces_pills_ovr(app):
    from native_ui.screens.contracts import ContractsScreen
    from PySide6.QtCore import Qt
    game, _t, _r = _game()
    scr = ContractsScreen(game, _mw())
    scr.refresh()
    tbl = scr._table_all
    assert tbl.rowCount() == 8
    assert not tbl.item(0, 0).icon().isNull()          # face
    assert tbl.item(0, 1).data(Qt.UserRole + 2)        # pos pill
    assert tbl.item(0, 3).data(Qt.UserRole + 2)        # OVR colour
    assert "Cap charge" in scr._cap_line.text()
    assert "space" in scr._cap_line.text()


def test_captains_vacant_agrees_and_injured_excluded(app):
    from native_ui.screens.captains import CaptainsScreen
    game, _t, roster = _game()
    roster[0].captaincy = ""                            # no letters at all
    scr = CaptainsScreen(game, _mw())
    scr.refresh()
    # Cards vacant AND picker vacant (no fake prefill).
    assert scr._current_slots["c"][0].text() == "Vacant"
    assert all(c.currentData() is None for c in scr._combos.values())
    names = [scr._cand_table.item(r, 0).text()
             for r in range(scr._cand_table.rowCount())]
    assert not any("Hurt Star" in n for n in names)     # injured out
    assert not any("Zeta Goalie" in n for n in names)   # goalie out
    # Click candidate fills first vacant slot.
    scr._on_candidate_click(0, 0)
    assert scr._combos["c"].currentData() is not None


def test_goals_preseason_usable(app):
    from native_ui.screens.season_goals import (SeasonGoalsScreen,
                                                suggested_target)
    game, _t, roster = _game()
    scr = SeasonGoalsScreen(game, _mw())
    scr.refresh()
    assert scr._selected_player() is not None           # selection ready
    assert scr._set_btn.isEnabled()
    headers = [scr._table.horizontalHeaderItem(c).text()
               for c in range(scr._table.columnCount())]
    assert "Age" in headers and "Last Season" in headers
    assert "Form" not in headers                        # dead col gone
    target, basis = suggested_target(roster[0], "points")
    assert target > 70 and "last season" in basis       # 70pts/70GP -> stretch
    target2, basis2 = suggested_target(roster[3], "points")
    assert target2 > 0 and "projected" in basis2


def test_compare_clickable_suggestions_and_ls(app):
    from native_ui.screens.compare import CompareScreen
    from PySide6.QtWidgets import QPushButton
    game, _t, _r = _game()
    scr = CompareScreen(game, _mw())
    scr.refresh()
    btns = [b for b in scr._empty_panels.findChildren(QPushButton)
            if " vs " in b.text()]
    assert btns, "suggestions must be clickable buttons"
    btns[0].click()
    assert len(scr._players) == 2
    assert not scr._table.isHidden()
    texts = []
    for r in range(scr._table.rowCount()):
        it = scr._table.item(r, 0)
        if it:
            texts.append(it.text())
    assert any("LAST SEASON" in t for t in texts)       # not dead zeros
    total = sum(scr._table.columnWidth(c)
                for c in range(scr._table.columnCount()))
    assert total <= max(560, scr.width()) + 60


def test_draft_central_preseason_not_event_day(app):
    from native_ui.screens.draft_central import DraftCentralScreen
    game, _t, _r = _game()
    scr = DraftCentralScreen(game, _mw())
    scr.refresh()
    assert scr._draft_active() is False
    assert "PREVIEW" in scr._kicker.text().upper()
    assert not scr._btn_trade.isEnabled()
    assert not any("buzz" in line.lower() for line in scr._wire_lines())


def test_dressing_hierarchy_not_age_only(app):
    from native_ui.screens.dressing_room import DressingRoomScreen
    game, _t, _r = _game()
    scr = DressingRoomScreen(game, _mw())
    scr.refresh()
    names = [scr._hier_table.item(r, 0).text()
             for r in range(scr._hier_table.rowCount())]
    old = next(i for i, n in enumerate(names) if "Old Fringe" in n)
    young = next(i for i, n in enumerate(names) if "Young Centre" in n)
    assert young < old                                  # 38yo fringe last-ish
    from PySide6.QtWidgets import QPushButton
    labels = [b.text() for b in scr.findChildren(QPushButton)]
    assert not any("numbers & crises" in t for t in labels)


def test_hub_numbers_reconcile(app):
    from native_ui.screens.base import club_snapshot_rows
    from native_ui.screens.team import TeamScreen
    from PySide6.QtWidgets import QLabel
    game, team, _r = _game()
    team.wins, team.losses, team.ot_losses = 10, 5, 2
    rows = dict(club_snapshot_rows(game)[0])
    assert "22 pts" in rows["Toronto Maple Leafs"]      # 2*10+2
    assert any(k.startswith("Team OVR (top") for k in rows)
    scr = TeamScreen(game, _mw())
    scr.refresh()
    texts = [lab.text() for lab in scr.findChildren(QLabel)]
    assert any("10-5-2" in t and "22 PTS" in t for t in texts)
