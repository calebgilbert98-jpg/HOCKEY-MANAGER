"""Fantasy draft end-to-end regression (Chris live failures).

Real new-game path, NOT synthetic: MainWindow -> Setup (check
fantasy, switch every tab, recreate screen) -> Start Career ->
hub blocker -> Fantasy Draft screen (available list must render)
-> Begin -> user pick -> Sim Rest -> complete -> 23-man rosters,
payrolls between floor and cap, pending cleared.

Roots this guards:
1. Checkbox state only in widget (lost on rebuild/recreate).
2. property("pos") collides with QWidget.pos -> QPoint filter ->
   "No players match" on a full pool.
3. AI scoring O(pool x picks) per pick -> UI freeze on Sim Rest.
4. Post-draft contracts overwrote every deal (cap_hit==0 check)
   -> payrolls collapsed under the salary floor.
5. Fantasy pool generated on classic cheap contracts.

Run: QT_QPA_PLATFORM=offscreen python3 tests/test_fantasy_draft_e2e.py
Needs real PySide6; skips under pytest when unavailable.
"""
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def test_fantasy_draft_real_new_game_path():
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
    except Exception:
        import pytest
        pytest.skip("real PySide6 required")
    app = QApplication.instance() or QApplication([])
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root)
    from game_manager import GameManager
    from native_ui.main_window import MainWindow
    import native_ui.screens.fantasy_draft as fdmod
    from native_ui.screens.fantasy_draft import _get_manager

    game = GameManager()
    mw = MainWindow(game)
    mw.resize(1400, 900)
    mw.show()
    app.processEvents()
    mw.show_screen("setup")
    app.processEvents()
    setup = mw._screens["setup"].widget()
    setup._opt_fantasy.setChecked(True)
    for i in range(setup._tabs.count()):
        setup._tabs.setCurrentIndex(i)
        app.processEvents()
    setup._tabs.setCurrentIndex(0)
    setup.refresh()
    app.processEvents()
    assert setup._opt_fantasy.isChecked()
    assert setup._collect_config()["fantasy_draft"] is True

    setup._start_career()
    app.processEvents()
    assert game.user_team is not None
    assert game.pending_fantasy_draft is True

    mw.show_screen("fantasy_draft")
    app.processEvents()
    fd = mw._screens["fantasy_draft"].widget()
    assert fd._btn_begin.isVisible() and fd._btn_begin.isEnabled()
    fdmod.modal.question = lambda *a, **k: QMessageBox.Yes
    t0 = time.time()
    fd._btn_begin.click()
    app.processEvents()
    mgr, err = _get_manager(game)
    assert mgr is not None, err
    assert len(mgr.get_available_players()) > 1000
    # Available board actually renders players (pos-property bug).
    assert fd._avail_list.count() > 1
    assert fd._current_pos_filter() == ""

    # User pick through the real pick path when on the clock.
    cur = mgr.get_current_pick()
    if cur is not None and cur.team.team_name == game.user_team.team_name:
        avail = mgr.get_available_players()
        err = fdmod.make_fantasy_pick(game, avail[0].id)
        assert err == "", err
        fd.refresh()
        app.processEvents()

    # Sim Rest must finish promptly (was minutes / frozen UI).
    t0 = time.time()
    fd._btn_sim_rest.click()
    app.processEvents()
    assert time.time() - t0 < 60
    assert mgr.is_draft_complete()
    assert game.pending_fantasy_draft is False

    nhl = [t for t in game.league.teams
           if getattr(t, "league_name", "") == "National Hockey League"]
    assert len(nhl) == 32
    for t in nhl:
        assert len(t.roster) == 23, (t.team_name, len(t.roster))
        hit = sum(mgr._aav(p) for p in t.roster)
        assert hit >= 78_000_000, (t.team_name, hit)
        assert hit <= 106_000_000, (t.team_name, hit)
    # No salary-floor blocker after completion.
    _label, blockers = game.get_continue_state()
    assert "salary_floor" not in [b.get("id") for b in blockers]


if __name__ == "__main__":
    test_fantasy_draft_real_new_game_path()
    print("fantasy e2e OK")
