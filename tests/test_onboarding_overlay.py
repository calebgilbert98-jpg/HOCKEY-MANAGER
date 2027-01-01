"""First-career welcome overlay (polish lane 8).

Gates: hub-only, live career, zero games played, once per install
(QSettings seen-state, never in the save/MP state), suppressed in
async MP and for anyone who already used/dismissed the guide.
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class FakeSettings:
    def __init__(self, values=None):
        self.values = dict(values or {})
        self.synced = 0

    def value(self, key, default=None):
        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value

    def remove(self, key):
        self.values.pop(key, None)

    def sync(self):
        self.synced += 1


def _game(gp=0, mp=False, with_career=True):
    team = NS(team_name="Boston Bruins", division="Atlantic",
              conference="Eastern", roster=[], lineup={},
              prospects=[], wins=gp, losses=0, ot_losses=0, otl=0,
              goals_for=0, goals_against=0, cap_space=4_200_000,
              inbox=NS(messages=[]))
    league = NS(schedule=[], teams=[team],
                revolutionary_state={"async_mp": {"host": "Boston"}}
                if mp else {})
    game = NS(user_team=team if with_career else None,
              current_date=date(2026, 10, 21), league=league,
              game_results=[])
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue", [])
    return game


# -- decision gates ---------------------------------------------------

def test_first_career_shows():
    from native_ui.onboarding_overlay import should_show_overlay
    show, reason = should_show_overlay(_game(), FakeSettings())
    assert show and reason == "first-career"


def test_no_career_never_shows():
    from native_ui.onboarding_overlay import should_show_overlay
    show, reason = should_show_overlay(
        _game(with_career=False), FakeSettings())
    assert not show and reason == "no-career"


def test_veteran_career_never_shows():
    from native_ui.onboarding_overlay import should_show_overlay
    show, reason = should_show_overlay(_game(gp=3), FakeSettings())
    assert not show and reason == "veteran-career"


def test_seen_persists_and_blocks():
    from native_ui.onboarding_overlay import (
        should_show_overlay, mark_overlay_seen, overlay_state,
        OVERLAY_VERSION)
    s = FakeSettings()
    mark_overlay_seen(s)
    assert s.values["onboarding/overlay_seen_version"] == OVERLAY_VERSION
    assert s.synced >= 1
    assert overlay_state(s)["seen_version"] == OVERLAY_VERSION
    show, reason = should_show_overlay(_game(), s)
    assert not show and reason == "already-seen"


def test_legacy_guide_use_counts_as_veteran():
    from native_ui.onboarding_overlay import should_show_overlay
    for values, reason in (
            ({"onboarding/dismissed": True}, "guide-dismissed"),
            ({"onboarding/dismissed": "true"}, "guide-dismissed"),
            ({"onboarding/done": ["roster"]}, "guide-already-used")):
        show, got = should_show_overlay(_game(), FakeSettings(values))
        assert not show and got == reason, (values, got)


def test_false_string_is_not_dismissed():
    # IniFormat bool round-trip trap: bool("false") is True.
    from native_ui.onboarding_overlay import should_show_overlay
    show, _ = should_show_overlay(
        _game(), FakeSettings({"onboarding/dismissed": "false"}))
    assert show


def test_session_defer_blocks_without_persisting():
    from native_ui.onboarding_overlay import should_show_overlay
    s = FakeSettings()
    show, reason = should_show_overlay(
        _game(), s, session_deferred=True)
    assert not show and reason == "deferred-this-session"
    assert s.values == {}  # deferral writes nothing


def test_mp_suppressed_and_unmutated():
    from native_ui.onboarding_overlay import should_show_overlay, is_mp_game
    game = _game(mp=True)
    before = dict(game.league.revolutionary_state["async_mp"])
    show, reason = should_show_overlay(game, FakeSettings())
    assert not show and reason == "multiplayer"
    assert is_mp_game(game)
    # Decision must not create/mutate shared league state.
    assert game.league.revolutionary_state["async_mp"] == before
    assert not hasattr(game, "_async_mp_session")


def test_reset_rearms():
    from native_ui.onboarding_overlay import (
        mark_overlay_seen, reset_overlay_seen, should_show_overlay)
    s = FakeSettings()
    mark_overlay_seen(s)
    reset_overlay_seen(s)
    show, _ = should_show_overlay(_game(), s)
    assert show


# -- widget -----------------------------------------------------------

def test_overlay_widget_buttons_and_esc():
    _app()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    from native_ui.onboarding_overlay import OnboardingOverlay
    host = QWidget()
    host.resize(1280, 800)
    host.show()
    ov = OnboardingOverlay(host, "Boston Bruins")
    ov.show()
    _app().processEvents()
    assert ov.geometry() == host.rect()
    assert "Boston Bruins" in ov.sub.text()
    fired = []
    ov.dismissed.connect(lambda: fired.append("dismissed"))
    ov.deferred.connect(lambda: fired.append("deferred"))
    ov.open_guide.connect(lambda: fired.append("guide"))
    ov.guide_btn.click()
    ov.gotit_btn.click()
    ov.later_btn.click()
    ov.keyPressEvent(QKeyEvent(
        QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert fired == ["guide", "dismissed", "deferred", "deferred"]
    host.resize(1024, 640)
    _app().processEvents()
    assert ov.geometry() == host.rect()
    ov.deleteLater()
    host.deleteLater()


# -- main-window integration ------------------------------------------

def _window(tmp_path, game):
    _app()
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope,
                      str(tmp_path))
    st = QSettings("PuckDynasty", "PuckDynasty")
    st.clear()
    st.sync()
    from native_ui.main_window import MainWindow
    win = MainWindow(game=game)
    win.resize(1500, 900)
    win.show()
    _app().processEvents()
    return win


def test_menu_first_frame_uncovered_then_hub_greets(tmp_path):
    win = _window(tmp_path, _game())
    try:
        # Approved menu first frame: no overlay, ever.
        assert win._current_screen == "main_menu"
        assert win._onboarding_overlay is None
        win.show_screen("hub")
        # Hub paints first; card arrives next event-loop turn.
        assert (win._onboarding_overlay is None
                or not win._onboarding_overlay.isVisible())
        _app().processEvents()
        assert win._onboarding_overlay is not None
        assert win._onboarding_overlay.isVisible()
        # Dismiss persists seen; leaving/returning does not re-greet.
        win._onboarding_overlay.gotit_btn.click()
        _app().processEvents()
        assert not win._onboarding_overlay.isVisible()
        # No hub button may inherit the keys: Space plays the day.
        from PySide6.QtWidgets import QAbstractButton, QApplication
        assert not isinstance(QApplication.focusWidget(), QAbstractButton)
        from PySide6.QtCore import QSettings
        seen = QSettings("PuckDynasty", "PuckDynasty").value(
            "onboarding/overlay_seen_version", 0)
        assert int(seen) >= 1
        win.show_screen("main_menu")
        win.show_screen("hub")
        _app().processEvents()
        assert not win._onboarding_overlay.isVisible()
    finally:
        win.close()
        win.deleteLater()


def test_defer_is_session_only_and_guide_opens(tmp_path):
    win = _window(tmp_path, _game())
    try:
        win.show_screen("hub")
        _app().processEvents()
        assert win._onboarding_overlay.isVisible()
        win._onboarding_overlay.later_btn.click()
        _app().processEvents()
        assert not win._onboarding_overlay.isVisible()
        from PySide6.QtCore import QSettings
        assert QSettings("PuckDynasty", "PuckDynasty").value(
            "onboarding/overlay_seen_version", None) is None
        win.show_screen("main_menu")
        win.show_screen("hub")
        _app().processEvents()
        assert not win._onboarding_overlay.isVisible()  # same session
        # Explicit replay (Getting Started path) still works.
        win.show_onboarding_overlay(force=True)
        _app().processEvents()
        assert win._onboarding_overlay.isVisible()
        win._onboarding_overlay.guide_btn.click()
        _app().processEvents()
        assert win._current_screen == "onboarding"
        assert not win._onboarding_overlay.isVisible()
    finally:
        win.close()
        win.deleteLater()


def test_veteran_and_mp_hub_landings_uncovered(tmp_path):
    for game in (_game(gp=10), _game(mp=True)):
        win = _window(tmp_path, game)
        try:
            win.show_screen("hub")
            _app().processEvents()
            assert (win._onboarding_overlay is None
                    or not win._onboarding_overlay.isVisible())
        finally:
            win.close()
            win.deleteLater()
            _app().processEvents()
