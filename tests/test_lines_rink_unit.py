"""Lane C: NHL 14-style lines unit tab (rink formation nameplates).

Formation placement, player cards (initials/# /OVR/INJ, no green
wireframe), left unit list navigation, chemistry bar + why strip
with no duplicated player list, not-dressed rail, hover info line.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


def make_player(pid="p1", name="Test Player", pos="LW", ovr=85, num=9,
                injured=False):
    p = SimpleNamespace(
        id=pid, full_name=name,
        primary_position=SimpleNamespace(value=pos),
        position=SimpleNamespace(value=pos), age=26,
        overall=ovr / 100.0, jersey_number=num, games_played=0,
        goals=0, assists=0, points=0, plus_minus=0, avg_toi="0:00",
        morale=70, is_injured=injured, games_remaining_injured=3 if injured else 0,
        potential_grade="B",
        contract=SimpleNamespace(salary=1_000_000, years_remaining=2),
        shooting=84, passing=81, skating=88, defensive_awareness=76,
        checking=72, goaltending=90, reflexes=88, positioning=87,
        rebound_control=85)
    p.overall_rating = lambda: ovr
    return p


def make_screen(app):
    from native_ui.screens.lines import LinesScreen
    positions = ["LW", "C", "RW"] * 4 + ["LD", "RD"] * 3 + ["G", "G"] \
        + ["LW", "C", "RD"]
    players = [make_player(f"l{i}", name=f"Skater {i}", pos=pos,
                           ovr=88 - i, num=i + 1)
               for i, pos in enumerate(positions)]
    players[0].is_injured = True
    players[0].games_remaining_injured = 4
    team = SimpleNamespace(team_name="Boston Bruins", roster=players,
                           ahl_roster=[], prospects=[], staff=[],
                           scouting_reports={}, lineup={},
                           wins=0, losses=0, ot_losses=0)
    game = SimpleNamespace(user_team=team, game_manager=None)
    mw = SimpleNamespace(show_player=lambda p: None, game=game)
    scr = LinesScreen(game, mw)
    scr.resize(1600, 1000)
    scr.show()
    scr.refresh()
    app.processEvents()
    return scr, players


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def test_rink_formation_cells():
    from native_ui.screens.lines import LineEditorTab
    cell = LineEditorTab._rink_cell
    # LW-C-RW over LD-RD over goalie
    assert cell("LW1") == (0, 0, 2)
    assert cell("C1") == (0, 2, 2)
    assert cell("RW1") == (0, 4, 2)
    assert cell("D1") == (1, 1, 2)   # left D pinched in
    assert cell("D2") == (1, 3, 2)   # right D
    assert cell("D5") == (1, 1, 2) and cell("D6") == (1, 3, 2)
    assert cell("G1") == (2, 2, 2)   # starter centred on the crease
    assert cell("G2") == (2, 4, 2)
    assert cell("PP1_LW") == (0, 0, 2)
    assert cell("PP1_D2") == (1, 3, 2)
    assert cell("PK1_F1") == (0, 1, 2)  # PK forwards pinch in
    assert cell("PK1_F2") == (0, 3, 2)


def test_card_nameplate_inj_and_no_green_wireframe(app):
    from native_ui.screens.lines import LineSlot
    slot = LineSlot("LW1", "Left Wing")
    slot.show()
    hurt = make_player(name="Pavel Zacha", pos="LW", ovr=83, num=18,
                       injured=True)
    slot.set_player(hurt)
    app.processEvents()
    assert slot._disc.text() == "PZ"          # initials face
    assert "#18" in slot._sub.text()          # sweater number
    assert slot._ovr_big.text() == "83"       # big OVR
    assert "83 OVR" in slot._meta.text()
    assert "Natural" in slot._fit_pill.text()  # fit as worded pill
    assert slot._fit_pill.isVisible()
    assert "INJ" in slot._inj.text()          # red INJ marker
    assert slot._inj.isVisible()
    qss = slot.styleSheet()
    assert "2px solid" not in qss             # no wireframe box
    assert "#22c55e" not in qss               # ...and not green
    assert "border-top: 3px" in qss          # team-colour edge
    # healthy player: marker hides
    slot.set_player(make_player(name="Healthy Guy", injured=False))
    app.processEvents()
    assert not slot._inj.isVisible()
    # empty slot is a dashed pick target
    slot.clear()
    assert "dashed" in slot.styleSheet()
    assert slot._name.text() == "— empty —"


def test_unit_tab_layout_nav_chem_rail(app):
    from PySide6.QtWidgets import QLabel, QPushButton
    from native_ui.screens.lines import _ChemBar
    scr, players = make_screen(app)
    scr.tabs.setCurrentIndex(1)  # LINE 1
    app.processEvents()
    tab = scr._line_tabs["line1"]
    # left unit list: current lit, click switches tabs
    assert tab._nav_btns["line1"].isChecked()
    tab._nav_btns["pp1"].click()
    app.processEvents()
    # Goalies tab (Chris) sits between LINE 4 and PP1; assert by
    # title, not a brittle index.
    assert scr.tabs.tabText(scr.tabs.currentIndex()) == "PP1"
    scr.tabs.setCurrentIndex(1)
    app.processEvents()
    # chemistry strip: headline + bar + why, NO duplicated name list
    texts = [w.text() for w in tab._summary_frame.findChildren(QLabel)]
    joined = " | ".join(texts)
    assert "Chemistry" in joined and "Unit OVR" in joined
    assert "Proj. TOI" in joined
    assert tab._summary_frame.findChildren(_ChemBar)
    assert not tab._summary_frame.findChildren(QPushButton)
    # injured dressed is called out in the strip
    tab._slots["LW1"].set_player(players[0])
    scr._on_slots_changed()
    app.processEvents()
    texts = [w.text() for w in tab._summary_frame.findChildren(QLabel)]
    assert any("injured dressed" in t for t in texts)
    # hover info line names the hovered player with # and INJ
    tab._on_slot_hover(tab._slots["LW1"])
    assert "Skater 0" in tab._info_lbl.text()
    assert "INJ" in tab._info_lbl.text()
    # not-dressed rail exists with rows + title
    rail_texts = [w.text()
                  for w in tab._scratch_frame.findChildren(QLabel)]
    assert any("NOT DRESSED" in t for t in rail_texts)
    assert any("Skater" in t for t in rail_texts)


def test_overview_cells_carry_jersey_and_inj(app):
    from PySide6.QtWidgets import QLabel, QPushButton
    scr, players = make_screen(app)
    scr._line_tabs["line1"]._slots["LW1"].set_player(players[0])
    scr._render_overview()
    app.processEvents()
    texts = [w.text() for w in scr._overview_host.findChildren(QLabel)]
    texts += [w.text()
              for w in scr._overview_host.findChildren(QPushButton)]
    joined = " | ".join(texts)
    assert "#1" in joined            # sweater number (players[0] is #1)
    assert "INJ" in joined           # injured dressed marker
    assert "Chem" in joined
