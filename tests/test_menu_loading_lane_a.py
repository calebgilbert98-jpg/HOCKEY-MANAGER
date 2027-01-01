"""Lane A: menu / loading / topbar.

- INBOX/SAVE/GAME hidden until a career is loaded, incl. over the
  loading screen (and on setup/settings/load pre-career).
- Loading bar: one overall fraction, determinate from zero,
  monotonic across stages, never claims 100 early.
- Cancel disabled while the saving stage writes.
- Loading rink accent in team colours + rotating tips.
- Main-menu Continue card (team/record/date) when a career exists.
- Club-strip chips clickable: setup preselected to that club
  (incl. New York Rangers -> picker "NY Rangers").
- Menu keyboard shortcuts C/N/L/S/M shown and wired, menu-scoped.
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


def _fake_main(game=None):
    shown = []
    main = NS(game=game, _shown=shown)
    main.show_screen = shown.append
    main.show_inbox = lambda: shown.append("inbox")
    main.show_section = lambda n: shown.append(n)
    main.go_back = lambda: True
    main.go_forward = lambda: True
    main.show_shortcuts_dialog = lambda: shown.append("shortcuts")
    return main


def _career_game():
    team = NS(team_name="Boston Bruins", division="Atlantic",
              wins=24, losses=11, ot_losses=4, roster=[],
              inbox=NS(messages=[]))
    game = NS(user_team=team, current_date=date(2026, 12, 29))
    game.game_manager = game
    return game


# -- topbar gating ---------------------------------------------------

def test_topbar_chrome_hidden_until_career_loaded():
    _app()
    from native_ui.main_window import TopBar
    bar = TopBar(_fake_main())
    trio = (bar.inbox_btn, bar.save_btn, bar.game_btn)
    # Fresh topbar, pre-career, main menu: hidden.
    assert all(b.isHidden() for b in trio)
    # Leaving the menu pre-career (setup/settings/load) must NOT
    # resurrect SAVE/GAME -- no career exists yet.
    bar.set_main_menu_mode(False)
    bar.refresh_gating(False)
    assert all(b.isHidden() for b in trio)
    assert all(b.isHidden() for b in bar._nav_buttons.values())
    # Career loaded, off menu: chrome appears.
    bar.refresh_gating(True)
    assert all(not b.isHidden() for b in trio)
    assert all(not b.isHidden() for b in bar._nav_buttons.values())
    # Back on the main menu it hides again (duplicates menu buttons).
    bar.set_main_menu_mode(True)
    assert all(b.isHidden() for b in trio)
    bar.set_main_menu_mode(False)
    assert all(not b.isHidden() for b in trio)


def test_topbar_chrome_hidden_over_loading_screen():
    _app()
    from native_ui.main_window import TopBar
    bar = TopBar(_fake_main())
    bar.set_main_menu_mode(False)
    bar.refresh_gating(True)  # career half-built mid-generation
    assert not bar.inbox_btn.isHidden()
    bar.set_loading(True)
    assert bar.inbox_btn.isHidden()
    assert bar.save_btn.isHidden()
    assert bar.game_btn.isHidden()
    assert all(b.isHidden() for b in bar._nav_buttons.values())
    # Gating refresh during loading cannot resurrect it.
    bar.refresh_gating(True)
    assert bar.save_btn.isHidden() and bar.game_btn.isHidden()
    # Loading ends: exactly the pre-loading state returns.
    bar.set_loading(False)
    assert not bar.inbox_btn.isHidden()
    assert not bar.save_btn.isHidden()
    assert not bar.game_btn.isHidden()


# -- loading overlay ---------------------------------------------------

def _overlay():
    _app()
    from PySide6.QtWidgets import QWidget
    from native_ui.screens.setup import CareerProgressOverlay
    host = QWidget()
    host.resize(1200, 800)
    ov = CareerProgressOverlay(host)
    ov.resize(1200, 800)
    return host, ov


def test_loading_bar_honest_from_zero_monotonic():
    _host, ov = _overlay()
    ov.start(team_name="Boston Bruins")
    assert ov._bar.minimum() == 0 and ov._bar.maximum() == 100
    assert ov._bar.value() == 0 and ov._bar.format() == "0%"
    seen = [0]
    # Generation % scales into its slice of the whole (0-70).
    ov.set_progress(50, "Generating league database", "players")
    seen.append(ov._bar.value())
    assert ov._bar.value() == 35
    ov.set_progress(100, "Generating league database")
    seen.append(ov._bar.value())
    assert ov._bar.value() == 70  # generation done != career done
    # Stages without a % hold at their floor, never reset.
    for stage, floor in (("Setting up your team", 70),
                         ("Starting game", 76)):
        ov.set_progress(None, stage)
        seen.append(ov._bar.value())
        assert ov._bar.value() == floor
    # Fast-forward % scales into 82-94; a stale low report from an
    # earlier stage cannot drag the bar backwards.
    ov.set_progress(50, "Simulating to start date", "day 5/10")
    seen.append(ov._bar.value())
    assert ov._bar.value() == 88
    ov.set_progress(10, "Generating league database")
    assert ov._bar.value() == 88
    # Saving is a monolithic write with no fraction: indeterminate,
    # never a frozen determinate 94% for the whole write.
    ov.set_progress(None, "Saving your career")
    assert ov._bar.maximum() == 0
    assert "94" not in ov._bar.format()
    assert seen == sorted(seen)
    # Chunk flush with the track's left edge (no offset/inset).
    qss = ov._bar.styleSheet()
    assert "border: none" in qss and "margin: 0px" in qss
    ov.stop()


def test_loading_cancel_disabled_while_saving():
    _host, ov = _overlay()
    ov.start(team_name="Toronto Maple Leafs")
    ov.set_progress(80, "Generating league database")
    assert ov._cancel_btn.isEnabled()
    ov.set_progress(None, "Saving your career",
                    "So Load Game always finds this career")
    assert not ov._cancel_btn.isEnabled()
    assert "Saving" in ov._cancel_btn.text()
    # Even a programmatic cancel during the write is refused.
    ov._on_cancel()
    assert ov.cancelled is False
    ov.stop()
    # Next run starts clean: cancel live again, bar back at zero.
    ov.start()
    assert ov._cancel_btn.isEnabled()
    assert ov._bar.value() == 0
    ov.stop()


def test_loading_team_colour_rink_accent_and_rotating_tips():
    import time
    _host, ov = _overlay()
    ov.start(team_name="Boston Bruins")
    from native_ui.team_colors import colors
    c = colors("Boston Bruins")
    assert ov._rink._primary == c["primary"]
    assert "BOS" in ov._rink._label
    assert "Boston Bruins" in ov._rink._label
    # Bar chunk uses the club primary when it is visible on the
    # track (BOS gold)...
    assert c["primary"] in ov._bar.styleSheet()
    # ...and falls back to the secondary for near-black primaries
    # (PIT black/gold), which would vanish on the track.
    ov._set_team_accent("Pittsburgh Penguins")
    assert colors("Pittsburgh Penguins")["secondary"] \
        in ov._bar.styleSheet()
    ov._set_team_accent("Boston Bruins")
    # Tips rotate on the tick clock.
    first = ov._tip.text()
    assert first.upper().startswith("TIP")
    ov._t0 = time.time() - (ov._TIP_EVERY_S + 0.1)
    ov._tick()
    assert ov._tip.text() != first
    assert ov._tip.text().upper().startswith("TIP")
    # Rink accent actually paints (grab forces paintEvent).
    _host.show()
    _app().processEvents()
    assert not ov._rink.grab().isNull()
    ov.stop()
    # Load path (no club known): generic accent, no stale label.
    ov.start(title="Loading your career…", show_cancel=False)
    assert ov._rink._label == ""
    assert ov._cancel_btn.isHidden()
    ov.stop()


# -- main menu ---------------------------------------------------------

def _menu(game):
    _app()
    from native_ui.screens.main_menu import MainMenuScreen
    main = _fake_main(game)
    screen = MainMenuScreen(game, main)
    screen.refresh()
    return screen, main


def test_menu_no_career_no_continue_card():
    screen, _main = _menu(NS(user_team=None))
    assert screen._buttons["Continue"].isHidden()
    assert screen._card_continue.isHidden()
    assert "NO CAREER LOADED" in screen._card_kicker.text()


def test_menu_continue_card_team_record_date():
    screen, main = _menu(_career_game())
    assert not screen._buttons["Continue"].isHidden()
    assert not screen._card_continue.isHidden()
    card = screen._card_continue.text()
    assert "Boston Bruins" in card
    assert "24-11-4" in card
    assert "Dec 29, 2026" in card
    assert "Boston Bruins" in screen._card_title.text()
    assert "24-11-4" in screen._card_body.text()
    assert "Dec 29, 2026" in screen._card_body.text()
    screen._card_continue.click()
    assert main._shown == ["hub"]


def test_menu_club_chips_clickable_quick_start():
    screen, main = _menu(NS(user_team=None))
    opened = []
    main.open_setup_with_team = opened.append
    assert len(screen._club_chips) == 32
    chip = screen._club_chips["New York Rangers"]
    assert "New York Rangers" in chip.toolTip()
    chip.click()
    assert opened == ["New York Rangers"]
    screen._club_chips["Boston Bruins"].click()
    assert opened[-1] == "Boston Bruins"


def test_menu_shortcut_hints_shown():
    screen, _main = _menu(_career_game())
    hints = {label: btn.text()
             for label, btn in screen._buttons.items()}
    assert "[C]" in hints["Continue"]
    assert "[N]" in hints["New Game"]
    assert "[L]" in hints["Load Game"]
    assert "[S]" in hints["Settings"]
    assert "[M]" in hints["Multiplayer"]
    from PySide6.QtWidgets import QLabel
    texts = [w.text() for w in screen.findChildren(QLabel)]
    assert any("Keys:" in t and "N New" in t for t in texts)


def test_setup_preselect_team_alias_and_tab():
    _app()
    from native_ui.screens.setup import SetupScreen
    game = NS(user_team=None, league=NS(teams=[]))
    screen = SetupScreen(game, _fake_main(game))
    screen.refresh()
    # Menu name vs picker name ("NY Rangers") resolves by abbr.
    assert screen.preselect_team("New York Rangers") == "NY Rangers"
    assert screen._team_combo.currentData() == "NY Rangers"
    assert screen._team_buttons["NY Rangers"].isChecked()
    assert screen._tabs.currentIndex() == 0
    assert screen._start_btn.isEnabled()
    assert screen.preselect_team("Boston Bruins") == "Boston Bruins"
    assert screen._team_combo.currentData() == "Boston Bruins"
    assert screen.preselect_team("No Such Club") is None
    assert screen._team_combo.currentData() == "Boston Bruins"


# -- wired shortcuts (real window) --------------------------------------

def test_menu_shortcut_keys_wired_and_menu_scoped():
    _app()
    from game_manager import GameManager
    from native_ui.main_window import MainWindow
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    win = MainWindow(game=GameManager())
    keys = {"hub": Qt.Key_C, "setup": Qt.Key_N, "save": Qt.Key_L,
            "settings": Qt.Key_S, "multiplayer": Qt.Key_M}

    def press(screen):
        QTest.keyClick(win, keys[screen])
        _app().processEvents()

    try:
        win.resize(1400, 860)
        win.show()
        win.activateWindow()
        _app().processEvents()
        assert win._current_screen == "main_menu"
        # Pre-career topbar on the real window: trio hidden.
        assert win.topbar.inbox_btn.isHidden()
        assert win.topbar.save_btn.isHidden()
        assert win.topbar.game_btn.isHidden()
        # C with no career: no-op (Continue button is hidden too).
        press("hub")
        assert win._current_screen == "main_menu"
        # N -> setup; still pre-career, trio stays hidden there.
        press("setup")
        assert win._current_screen == "setup"
        assert win.topbar.save_btn.isHidden()
        assert win.topbar.game_btn.isHidden()
        assert win.topbar.inbox_btn.isHidden()
        # Off-menu, menu letters refuse (S must not open Settings).
        press("settings")
        assert win._current_screen == "setup"
        # Club chip route on the real window preselects the club.
        win.open_setup_with_team("New York Islanders")
        setup = win._screens["setup"].widget()
        assert setup._team_combo.currentData() == "NY Islanders"
        # Back to menu, L/S/M land where their labels promise.
        for screen in ("save", "settings", "multiplayer"):
            win.show_screen("main_menu")
            press(screen)
            assert win._current_screen == screen, screen
            assert win.topbar.game_btn.isHidden()  # still pre-career
    finally:
        win.close()
