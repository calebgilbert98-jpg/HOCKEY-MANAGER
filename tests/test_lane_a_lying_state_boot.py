"""Lane A 2026-12-29: lying-state + approved-menu boot guards.

Boston-load/Toronto landing, Continue redirect, IR dressed L1/PP1,
career-start cap, 77-OVR salary scale, HOME reachable, and launch
landing on the approved rink-hero menu from every entry path.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace as NS


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def _player(pid, pos="LW", ovr=80, injured=False, ir="None", age=27,
            salary=1_000_000):
    return NS(id=pid, full_name=f"P{pid}", primary_position=pos,
              position=pos, age=age, is_injured=injured, ir_status=ir,
              games_remaining_injured=5 if injured else 0,
              overall=ovr, overall_rating=lambda o=ovr: float(o),
              contract=NS(salary=salary, years_remaining=3,
                          two_way=False, signing_bonus=0))


def test_ir_hard_ineligible_everywhere():
    import ir_system
    hurt = _player(1, ovr=95, injured=True, ir="IR")
    healed_ir = _player(2, ovr=94, injured=False, ir="LTIR")
    healthy = _player(3, ovr=70)
    assert not ir_system.dress_eligible(hurt)
    assert not ir_system.dress_eligible(healed_ir)  # until activated
    assert ir_system.dress_eligible(healthy)
    bad = ir_system.ineligible_dressed(
        {"LW1": hurt, "F1_LW": hurt, "PP1_LW": hurt, "C1": healthy})
    assert len(bad) == 1 and bad[0][0] is hurt

    from native_ui.screens.lines import build_auto_lineup, \
        auto_populate_team_lines
    roster = [hurt, healed_ir] + [
        _player(10 + i, pos=p, ovr=85 - i)
        for i, p in enumerate(
            ["LW", "C", "RW"] * 4 + ["LD", "RD"] * 3 + ["G", "G"])]
    auto = build_auto_lineup(roster)
    assert hurt not in auto.values() and healed_ir not in auto.values()
    # Existing lineup dressing IR on L1/PP1 is scrubbed, not labelled.
    team = NS(roster=roster, lineup=dict(auto, LW1=hurt, PP1_LW=hurt))
    assert auto_populate_team_lines(team)
    from native_ui.screens.lineup_source import injured_dressed
    assert injured_dressed(team.lineup) == []


def test_salary_band_ceiling_depth_never_star_money():
    from salary_cap_system import generation_band_ceiling as band
    assert band(77) == 6_000_000
    assert band(77) * 1.25 < 8_000_000  # max relaxed, never $16.2M
    assert band(74) * 1.25 < 6_000_000
    assert band(90) == 15_500_000 and band(99) <= 20_800_000


def test_cap_compliance_buried_money_reaches_target():
    # 21-man roster $125K+ over via buried one-way AHL money:
    # roster-only scaling could not reach the target.
    from database_generator import DatabaseGenerator
    from salary_cap_system import cap_space
    roster = [_player(i, salary=4_800_000) for i in range(21)]
    ahl = [_player(100 + i, salary=3_000_000) for i in range(4)]
    team = NS(team_name="Boston Bruins", league_name="National Hockey League",
              roster=roster, ahl_roster=ahl, salary_cap=104_000_000,
              real_buyout_cap=0, real_retained_salary=0,
              real_bonus_overage=0, buyout_cap_hits={},
              retained_salary=[])
    assert cap_space(team) < 0
    DatabaseGenerator._enforce_nhl_cap_compliance([team])
    assert cap_space(team) >= 500_000 - 25_000, cap_space(team)


def test_restore_user_team_fail_closed():
    from save_load_system import GameSaveManager
    tor = NS(team_name="Toronto Maple Leafs", is_user_team=True)
    bos = NS(team_name="Boston Bruins", is_user_team=False)
    gm = NS(league=NS(teams=[tor, bos]), user_team=tor)
    sm = GameSaveManager.__new__(GameSaveManager)
    sm.game_manager = gm
    assert sm._restore_user_team("Boston Bruins") is True
    assert gm.user_team is bos and bos.is_user_team
    assert not tor.is_user_team
    gm.user_team = None
    assert sm._restore_user_team("No Such Club") is False
    assert gm.user_team is None  # never stale Toronto


def test_boot_approved_menu_every_entry_and_home():
    _app()
    from game_manager import GameManager
    from native_ui.main_window import MainWindow
    from PySide6.QtWidgets import QLabel
    for game in (GameManager(), None):
        win = MainWindow(game=game)
        try:
            win.resize(1600, 1000); win.show(); _app().processEvents()
            assert win._current_screen == "main_menu"
            assert win.stack.currentWidget() is win._screens["main_menu"]
            assert win._nav_history[0][0] == "main_menu"
            # Approved menu content + no SAVE/GAME/INBOX pre-career.
            scr = win._screens["main_menu"].widget()
            assert len(scr._club_chips) == 32
            texts = [w.text() for w in scr.findChildren(QLabel)]
            assert any("FRANCHISE MODE" in t for t in texts)
            assert any("Your dynasty starts here" in t for t in texts)
            assert any(t.startswith("Version ") for t in texts)
            assert win.topbar.save_btn.isHidden()
            assert win.topbar.game_btn.isHidden()
            assert win.topbar.inbox_btn.isHidden()
            # HOME hidden pre-career (no hub exists yet); it appears
            # with a career -- see test_home_and_continue below.
            assert win.topbar.home_btn.isHidden()
            assert win.topbar.home_btn.text() == "HOME"
            win.show_screen("settings"); _app().processEvents()
            assert win.topbar.home_btn.isHidden()
            win.show_screen("main_menu"); _app().processEvents()
            assert win._current_screen == "main_menu"
            # Hub/Continue/Esc without career never land empty hub/setup.
            win.show_screen("hub"); assert win._current_screen == "main_menu"
            win.on_continue(); assert win._current_screen == "main_menu"
            win.refresh(); assert win._current_screen == "main_menu"
        finally:
            win.close()


def test_home_and_continue_use_inner_gm_team():
    _app()
    from native_ui.main_window import MainWindow
    bos = NS(team_name="Boston Bruins", roster=[], wins=0, losses=0,
             ot_losses=0, division="Atlantic", conference="Eastern",
             lineup={}, staff=[])
    tor = NS(team_name="Toronto Maple Leafs", roster=[], wins=0,
             losses=0, ot_losses=0, division="Atlantic",
             conference="Eastern", lineup={}, staff=[])
    inner = NS(user_team=bos, league=NS(teams=[bos, tor]),
               current_date=None)
    wrapper = NS(user_team=tor, game_manager=inner)  # stale mirror
    win = MainWindow(game=wrapper)
    try:
        win.resize(1400, 900); win.show(); _app().processEvents()
        assert win._user_team() is bos
        win.go_home(); _app().processEvents()
        assert win._current_screen == "hub"
        assert "BOSTON" in win.hub.team_label.text()
        assert win.topbar.home_btn.isVisible()
        win.show_screen("main_menu"); _app().processEvents()
        win.topbar.home_btn.click(); _app().processEvents()
        assert win._current_screen == "hub"
    finally:
        win.close()


if __name__ == "__main__":
    for _n, _f in sorted(list(globals().items())):
        if _n.startswith("test_"):
            _f(); print("PASS", _n)
