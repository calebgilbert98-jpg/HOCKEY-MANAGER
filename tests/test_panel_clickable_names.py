"""Panel names are clickable (Caleb): empty-state/context panels
rendered player people-rows and team rows as dead text. Player rows
now open the card, team rows the team page, resolved via window()
at click time so detached panels work without a callback."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_panel_player_and_team_names_clickable():
    _app()
    from PySide6.QtWidgets import QMainWindow, QPushButton
    from native_ui.screens.base import make_panel
    opened = []
    win = QMainWindow()
    win.show_player = lambda p: opened.append(("player", p.full_name))
    win.open_team = lambda t: opened.append(("team", t))
    player = SimpleNamespace(full_name="Felix Holmes", id="1",
                             primary_position="LW", age=25)
    team = SimpleNamespace(team_name="Buffalo Sabres")
    panel = make_panel("Leaders", [(player, "96 PTS"),
                                   ("1. BUF Buffalo Sabres",
                                    "proj 76.8 OVR", team)])
    win.setCentralWidget(panel)
    win.show()
    btns = {b.text(): b for b in panel.findChildren(QPushButton)}
    assert "Felix Holmes" in btns and "1. BUF Buffalo Sabres" in btns
    btns["Felix Holmes"].click()
    btns["1. BUF Buffalo Sabres"].click()
    assert opened == [("player", "Felix Holmes"),
                      ("team", "Buffalo Sabres")]


def test_projected_strength_is_differentiated():
    from native_ui.screens.base import _team_strength
    def club(ovrs):
        return SimpleNamespace(roster=[
            SimpleNamespace(overall_rating=lambda o=o: o) for o in ovrs])
    assert _team_strength(club([80] * 18)) == 80.0
    assert _team_strength(club([81] + [80] * 17)) > 80.0
