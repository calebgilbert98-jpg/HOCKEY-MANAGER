"""The second game watched in a session starts fresh (board PD-96)."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_second_game_starts_from_nothing(monkeypatch):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from native_ui.screens import watch as W
    clubs = [NS(team_name=n, roster=[]) for n in ("Home One", "Away One")]

    def put(sim):
        for k, v in dict(sim=sim, home=clubs[0], away=clubs[1],
                         home_name="Home One", away_name="Away One",
                         home_abbr="HOM", away_abbr="AWY", events=[],
                         thread=None, done=False, error=None).items():
            monkeypatch.setitem(W._watch, k, v)

    put(NS(done=False))
    page = W.WatchScreen(NS(user_team=clubs[0]), NS())
    page._attach()
    page._pump_timer.stop()
    page._score["home"] = 4
    page._text_feed.append("GOAL")
    page._fast_forward = page._finished = True
    page._btn_pause.setEnabled(False)
    page._btn_simend.setEnabled(False)

    page._attach()              # coming back to the same game keeps it
    page._pump_timer.stop()
    assert page._score["home"] == 4 and page._finished

    put(NS(done=False))         # the next game
    page._attach()
    page._pump_timer.stop()
    assert page._score == {"home": 0, "away": 0}
    assert page._text_feed.toPlainText() == ""
    assert not page._finished and not page._fast_forward
    assert page._btn_pause.isEnabled() and page._btn_simend.isEnabled()
