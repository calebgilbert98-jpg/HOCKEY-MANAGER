"""Beta11 lane K regression: roster/lines/scouting tester defects 8-10.

- Roster: HEALTH fixed narrow, POT is scout band (never exact ceiling),
  MORALE is a word (seeded-constant room, no fake precision).
- Lines: human slot labels (no PP1_LW leaks), OVR/chemistry/TOI shown,
  fit is colour+symbol+word.
- Scouting: tab label has no underscore leak, assign picker is a
  searchable/paginated table (25/page) with OVR estimate ranges for
  unscouted prospects, DB table shows ranges/bands.
"""
import os
import re
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from native_ui.screens.fog_display import (
    chemistry, morale_word, ovr_estimate, pot_band, slot_label,
    slot_short, toi_display, unit_title)


def make_player(pid="p1", name=None, pos="C", age=24, ovr=72, pot=91,
                grade="B", morale=70):
    p = SimpleNamespace()
    p.id = pid
    p.full_name = name or f"Player {pid}"
    p.primary_position = SimpleNamespace(value=pos)
    p.position = SimpleNamespace(value=pos)
    p.age = age
    p.overall = ovr / 100.0
    p.overall_rating = lambda: ovr
    p.potential = pot
    p.potential_grade = grade
    p.true_potential_grade = grade
    p.potential_band = None
    p.morale = morale
    p.jersey_number = 9
    p.games_played = 0
    p.goals = 0
    p.assists = 0
    p.points = 0
    p.plus_minus = 0
    p.avg_toi = "0:00"
    p.contract = SimpleNamespace(salary=1_000_000, years_remaining=2)
    p.captaincy = None
    p.is_injured = False
    return p


def make_team(players, name="Boston Bruins"):
    t = SimpleNamespace()
    t.team_name = name
    t.roster = players
    t.ahl_roster = []
    t.prospects = []
    t.staff = []
    t.scouting_reports = {}
    t.lineup = {}
    t.wins = t.losses = t.ot_losses = 0
    return t


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


# --- fog_display units ------------------------------------------------------

def test_pot_band_is_range_not_exact_ceiling():
    p = make_player(pot=91, grade="B")
    text, sort_key, tip = pot_band(p)
    assert "91" not in text
    assert re.match(r"^B \d+–\d+$", text), text
    lo, hi = (int(x) for x in text[2:].split("–"))
    assert hi - lo >= 4  # a band, not a point
    assert "not an exact ceiling" in tip


def test_ovr_estimate_unscouted_is_range_own_is_exact():
    own = make_player("own", ovr=84)
    team = make_team([own])
    text, _b, half, exact = ovr_estimate(own, team)
    assert exact and text == "84" and half == 0
    stranger = make_player("stranger", ovr=39)
    text, belief, half, exact = ovr_estimate(stranger, team)
    assert not exact and half >= 2
    assert re.match(r"^\d+–\d+$", text), text
    assert text != "39"  # never the exact unscouted number


def test_slot_labels_are_human():
    assert slot_label("PP1_LW") == "Power Play 1 · Left Wing"
    assert slot_label("PP1_D1") == "Power Play 1 · Left Defense"
    assert slot_label("PK1_F2") == "Penalty Kill 1 · Forward 2"
    assert slot_label("LW1") == "Line 1 · Left Wing"
    assert slot_label("D3") == "Pair 2 · Left Defense"
    assert slot_label("G1") == "Starting Goalie"
    for sid in ("LW1", "C2", "RW4", "D1", "D6", "G2",
                "PP1_LW", "PP2_D2", "PK1_F1", "PK2_D2"):
        assert "_" not in slot_label(sid)
        assert "_" not in slot_short(sid)
    assert unit_title("pp1") == "Power Play 1"


def test_morale_word_and_toi_projection_labelled():
    assert morale_word(70) == "Happy"
    assert morale_word(50) == "Content"
    p = make_player()
    toi, actual = toi_display(p, "C1")
    # Preseason shows a labelled projection, more for the top line.
    assert re.fullmatch(r"\d\d:\d\d", toi) and actual is False
    assert toi > toi_display(p, "C4")[0]
    p.games_played = 10
    p.avg_toi = "21:04"
    toi, actual = toi_display(p, "C1")
    assert toi == "21:04" and actual is True


def test_chemistry_real_and_bounded():
    unit = [make_player(f"u{i}", pos=pos, ovr=80)
            for i, pos in enumerate(("LW", "C", "RW"))]
    score, hook, why = chemistry(unit, "ev", make_team(unit))
    assert score is not None and 0 <= score <= 100
    assert hook and why
    assert chemistry([], "ev")[0] is None


# --- roster table -----------------------------------------------------------

def test_roster_table_columns_and_cells(app):
    from native_ui.screens.roster import RosterTable
    players = [make_player(f"r{i}", ovr=70 + i, morale=70)
               for i in range(5)]
    tbl = RosterTable()
    tbl.role_map = {"r4": "Line 1 + PP1"}
    tbl.set_players(players)
    headers = [tbl.horizontalHeaderItem(c).text()
               for c in range(tbl.columnCount())]
    assert "HEALTH" in headers and "MORALE" in headers
    health_col = headers.index("HEALTH")
    assert tbl.columnWidth(health_col) <= 140  # icon+word, was ~25%
    pot_col = headers.index("POT")
    mor_col = headers.index("MORALE")
    role_col = headers.index("ROLE")
    for r in range(tbl.rowCount()):
        if tbl.row_player(r) is None:
            continue  # FORWARDS/DEFENCE/GOALIES group header
        assert re.match(r"^[A-F] \d+–\d+$", tbl.item(r, pot_col).text())
        assert tbl.item(r, mor_col).text() in (
            "Elated", "Happy", "Content", "Unhappy", "Angry")
        assert tbl.item(r, health_col).text() == "Healthy"
    assert tbl._morale_unvaried is True
    assert any(tbl.item(r, role_col).text() == "Line 1 + PP1"
               for r in range(tbl.rowCount()))
    # sorting by POT uses band lean, name identity survives sort
    tbl.sortByColumn(pot_col, __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.DescendingOrder)
    assert tbl.row_player(0) is None  # group header stays on top
    assert tbl.row_player(1) is not None


# --- lines ------------------------------------------------------------------

def test_line_slot_shows_ovr_fit_word_toi(app):
    from native_ui.screens.lines import LineSlot
    slot = LineSlot("PP1_LW", "Left Wing")
    slot.set_player(make_player(pos="LW", ovr=85))
    assert "85 OVR" in slot._meta.text()
    assert "Natural" in slot._meta.text()  # word, not colour alone
    assert "Proj. TOI" in slot._meta2.text()
    assert "PP1_LW" not in slot._label.text()
    slot2 = LineSlot("C1", "Center")
    slot2.set_player(make_player(pos="G", ovr=80))
    assert "Out of position" in slot2._meta.text()


def test_lines_overview_no_slot_codes(app):
    from native_ui.screens.lines import LinesScreen
    players = []
    positions = ["LW", "C", "RW"] * 4 + ["LD", "RD"] * 3 + ["G", "G"]
    for i, pos in enumerate(positions):
        players.append(make_player(f"l{i}", name=f"Skater {i}",
                                   pos=pos, ovr=84 - i))
    team = make_team(players)
    game = SimpleNamespace(user_team=team, game_manager=None)
    mw = SimpleNamespace(show_player=lambda p: None, game=game)
    scr = LinesScreen(game, mw)
    scr.refresh()
    from PySide6.QtWidgets import QLabel, QPushButton
    texts = [w.text() for w in scr._overview_host.findChildren(QLabel)]
    texts += [w.text() for w in scr._overview_host.findChildren(QPushButton)]
    html = " | ".join(texts)
    assert "PP1_LW" not in html and "PK1_F1" not in html
    assert "Power Play 1" in html and "Penalty Kill 1" in html
    assert "OVR" in html and "Chem" in html and "Proj. TOI" in html
    assert "Natural" in html
    # name routing: player name buttons exist in overview cells
    assert any("Skater" in t for t in texts)
    # editor tab summary fills bottom: chemistry + scratches present
    tab = scr._line_tabs["pp1"]
    tab.refresh_summary()
    texts = []
    for lay in (tab._summary_lay, tab._scratch_lay):
        for i in range(lay.count()):
            w = lay.itemAt(i).widget()
            if w is not None and hasattr(w, "text"):
                texts.append(w.text())
    joined = " | ".join(texts)
    assert "Chemistry" in joined
    assert "Not dressed" in joined


# --- scouting ---------------------------------------------------------------

def _scouting_game(n_prospects=60):
    prospects = [make_player(f"pr{i}", name=f"Prospect {i:03d}",
                             pos=("C", "LW", "LD", "G")[i % 4],
                             age=17 + i % 4, ovr=39 + i % 30)
                 for i in range(n_prospects)]
    team = make_team([make_player("own1", ovr=84)])
    scout = SimpleNamespace(
        full_name="Kevin Mitchell", name="Kevin Mitchell",
        role=SimpleNamespace(value="Scout"),
        judging_player_ability=72, judging_player_potential=68,
        region=None, beat=None, age=45, experience=10)
    team.staff = [scout]
    league = SimpleNamespace(draft_prospects=prospects,
                             draft_reentries=[], teams=[team],
                             free_agents=[])
    gm = SimpleNamespace(user_team=team, league=league)
    game = SimpleNamespace(user_team=team, game_manager=gm,
                           league=league, scouting_assignments={})
    return game, prospects


def test_assign_dialog_table_paginates_and_fogs(app):
    from native_ui.screens.scouting import AssignDialog, ASSIGNMENT_PAGE_SIZE
    game, prospects = _scouting_game(60)
    dlg = AssignDialog(game)
    assert ASSIGNMENT_PAGE_SIZE == 25
    assert dlg._prospect_table.rowCount() == 25
    assert "Page 1 of 3" in dlg._pick_page_label.text()
    first = [dlg._prospect_table.item(0, c).text() for c in range(6)]
    assert first[1] in ("C", "LW", "LD", "G")  # not "?"
    assert re.match(r"^\d+–\d+$", first[3]), first  # OVR range
    assert re.match(r"^[A-F] \d+–\d+$", first[4]), first  # POT band
    dlg._pick_next_page()
    assert dlg._prospect_table.rowCount() == 25
    dlg._search_edit.setText("Prospect 007")
    assert dlg._prospect_table.rowCount() == 1
    assert dlg.get_selection()[0].full_name == "Prospect 007"
    assert dlg.get_selection()[1].full_name == "Kevin Mitchell"
    dlg.close()


def test_scouting_screen_tab_label_and_db_fog(app):
    from native_ui.screens.scouting import ScoutingScreen
    game, _prospects = _scouting_game(30)
    mw = SimpleNamespace(show_player=lambda p: None, game=game)
    scr = ScoutingScreen(game, mw)
    labels = [scr.tabs.tabText(i) for i in range(scr.tabs.count())]
    # tabText() returns the raw string; "&&" is the Qt escape that
    # RENDERS as "Assignments & Reports" (single & rendered the
    # underscore mnemonic leak "Assignments_Reports").
    assert labels[0] == "Assignments && Reports", labels
    assert "_" not in labels[0]
    scr.refresh()
    assert "scouting department" in scr._dept_strip.text()
    # empty assignments carry guidance + estimates, not a blank box
    items = [scr._assign_list.item(i).text()
             for i in range(scr._assign_list.count())]
    assert len(items) >= 3 and any("OVR est." in t for t in items)
    # DB table fog columns
    headers = [scr._db_table.horizontalHeaderItem(c).text()
               for c in range(scr._db_table.columnCount())]
    assert "OVR EST." in headers and "POT BAND" in headers
    ovr_col = headers.index("OVR EST.")
    texts = [scr._db_table.item(r, ovr_col).text()
             for r in range(scr._db_table.rowCount())]
    assert any(re.match(r"^\d+–\d+$", t) for t in texts), texts[:5]
    # staff table real JPA/JPP
    staff_headers = [scr._staff_table.horizontalHeaderItem(c).text()
                     for c in range(scr._staff_table.columnCount())]
    assert any("JPA" in h for h in staff_headers)
    assert scr._staff_table.item(0, 2).text() == "72"
