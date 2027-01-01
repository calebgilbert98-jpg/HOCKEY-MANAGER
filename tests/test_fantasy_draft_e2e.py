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


def mgr_name(mgr, pid):
    return next(p.full_name for p in mgr.get_available_players()
                if str(p.id) == str(pid))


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

    # Caleb 2026-12-29: NO auto-sim. Begin pauses on pick #1.
    assert mgr.current_pick == 0, mgr.current_pick
    st = fdmod.get_fantasy_status(game)
    assert len(st["board_cells"]) == st["total_picks"] > 1000
    assert "{" not in fd._dim_lbl.text(), fd._dim_lbl.text()
    assert "None" not in fd._dim_lbl.text()
    # Step one AI pick (or user is first), then sim to my pick.
    if mgr.get_current_pick().team.team_name != game.user_team.team_name:
        fd._btn_step.click(); app.processEvents()
        assert mgr.current_pick == 1
    fd._btn_advance.click(); app.processEvents()  # Sim to My Pick
    assert mgr.get_current_pick().team.team_name == game.user_team.team_name
    # User pick, then PAUSE (exactly one pick advances).
    before = mgr.current_pick
    avail = mgr.get_available_players()
    err = fdmod.make_fantasy_pick(game, avail[0].id)
    assert err == "", err
    assert mgr.current_pick == before + 1, (before, mgr.current_pick)
    fd.refresh(); app.processEvents()
    # Board grid rendered + projected lines have no "None ovr".
    assert fd._board_grid.count() >= 32
    proj_text = " ".join(
        fd._proj_list.itemAt(i).widget().findChildren(object)[0].text()
        if False else "" for i in range(fd._proj_list.count()))
    from PySide6.QtWidgets import QLabel as _QL
    labels = [w.text() for w in fd.findChildren(_QL)]
    assert not any("None ovr" in t for t in labels), [t for t in labels if "None" in t][:5]

    # Player card + compare (Caleb footage ask)
    st = fdmod.get_fantasy_status(game)
    recs = st.get("assistant") or st.get("available") or []
    assert len(recs) >= 2
    card = fdmod.player_card_data(game, recs[0]["id"])
    assert card and card["groups"] and card["stats"], card
    assert card["potential_grade"] and "potential" not in card
    fd._open_card(recs[0]["id"]); app.processEvents()
    assert fd._card_dialog.isVisible()
    fd._card_dialog.close()
    fd._toggle_compare(recs[0]["id"]); app.processEvents()
    fd._toggle_compare(recs[1]["id"]); app.processEvents()
    assert len(fd._compare_ids) == 2
    fd._goto_tab("Compare"); app.processEvents()  # drawn when opened
    shown = " ".join(w.text() for w in fd._compare_inner.findChildren(_QL))
    for rec in recs[:2]:
        assert mgr_name(mgr, rec["id"]) in shown, shown[:400]
    assert st["my_picks"] and st["my_picks"][0]["position"]
    assert st["projected"]["picks"] >= 1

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
        assert hit <= 104_000_000 or t is game.user_team, (t.team_name, hit)
    # No salary-floor blocker after completion.
    _label, blockers = game.get_continue_state()
    assert "salary_floor" not in [b.get("id") for b in blockers]


if __name__ == "__main__":
    test_fantasy_draft_real_new_game_path()
    print("fantasy e2e OK")
