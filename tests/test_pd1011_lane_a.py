"""PD-10/PD-11 lane A guards (2026-12-29 film proof).

PD-10: setup offers no composites option; the only switch is the
Interface setting, default hidden.
PD-11: Space must advance even when focus sits on topbar chrome
(the back arrow captured Space and navigated back instead of
advancing -- filmed on b4169d9); Space still presses a focused
button inside the current screen (keyboard completion).
"""
import os
import sys
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _src(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


def test_pd10_composites_off_chain():
    setup = _src("native_ui/screens/setup.py")
    # Setup shares the switch in Settings > Interface (Chris, 2027-01-02;
    # replaces "the only switch is Settings", Caleb, 2026-12-31).
    assert 'set_setting("ui_preferences", "show_composite_ratings"' in setup
    assert '"fantasy_draft": self._opt_fantasy.isChecked()' in setup
    profile = _src("native_ui/screens/player_profile.py")
    assert "def composites_visible(" in profile
    gate = profile.split("def composites_visible(")[1][:900]
    assert "get_show_composite_ratings() is True" in gate


def test_pd11_space_chrome_focus_advances():
    src = _src("native_ui/main_window.py")
    body = src.split("def _shortcut_continue")[1].split("def _shortcut_save")[0]
    # Chrome/hidden buttons must not capture Space.
    assert "cur.isAncestorOf(w)" in body
    assert "w.isVisible()" in body


def test_pd11_space_behavior_offscreen():
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    from native_ui.main_window import MainWindow
    from game_manager import GameManager
    win = MainWindow(game=GameManager())
    win.show()
    app.processEvents()
    advanced = []
    win.on_continue = lambda: advanced.append(True)
    # Focus a chrome button (outside the current screen): Space advances.
    chrome = QPushButton("chrome", win)
    chrome.show()
    chrome.setFocus()
    app.processEvents()
    win._shortcut_continue()
    assert advanced == [True], "chrome-focused Space must Continue"
    # Focus a button inside the current screen: Space presses it.
    cur = win.stack.currentWidget()
    inner = QPushButton("inner", cur)
    inner.show()
    clicked = []
    inner.clicked.connect(lambda: clicked.append(True))
    win.activateWindow()
    inner.setFocus()
    app.processEvents()
    assert app.focusWidget() is inner, "the button never took the focus"
    win._shortcut_continue()
    assert clicked == [True], "screen-focused Space must press button"
    assert advanced == [True], "screen button Space must not also Continue"
    win.close()
