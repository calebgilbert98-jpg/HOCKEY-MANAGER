"""Hub Phase 1 colours + Phase 2 widgets UI integration.

Real Toronto career, real MainWindow/HubPage, Qt offscreen.
Run: ~/workspace/.pdvenv/bin/python tests/test_hub_themes_widgets_ui.py
"""
import os
import shutil
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)

_SETTINGS = "/tmp/hub_themes_ui_test_settings"
shutil.rmtree(_SETTINGS, ignore_errors=True)
os.makedirs(_SETTINGS)

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402
from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

_app = QApplication.instance() or QApplication(sys.argv)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, _SETTINGS)
_st = QSettings("Puck Dynasty", "Hub")
_st.clear(); _st.sync()

from game_manager import GameManager  # noqa: E402
from native_ui import hub_theme  # noqa: E402
from native_ui.main_window import (  # noqa: E402
    HUB_DEFAULT_VISIBLE, HUB_EXTRA_PANELS, HubPage, MainWindow)

_game = GameManager()
try:
    _game.set_user_team("Toronto Maple Leafs")
except Exception:
    _game.user_team = _game.league.teams[0]
_game.setup_new_game()
_win = MainWindow(game=_game)
_win.resize(1600, 1000)
_win.show()
_win.show_screen("hub")
for _ in range(5):
    _app.processEvents()
_hub = _win.findChild(HubPage)
assert _hub is not None


def _click(btn):
    QTest.mouseClick(btn, Qt.LeftButton)
    _app.processEvents()


def _dialog_button(dlg, text):
    for b in dlg.findChildren(QPushButton):
        if b.text() == text:
            return b
    raise AssertionError("button not found: %s" % text)


def test_default_hub_unchanged():
    assert _hub._roles() == hub_theme.default_theme()["roles"]
    assert _hub._extras() == hub_theme.default_theme()["extras"]
    for group, keys in HUB_DEFAULT_VISIBLE.items():
        assert _hub._hub_visible[group] == set(keys), group
    for key in HUB_EXTRA_PANELS:
        assert not getattr(_hub, "panel_" + key).isVisible(), key


def test_colours_preview_cancel_reverts():
    dlg = _hub._build_customize_dialog()
    dlg.resize(1280, 760); dlg.show(); _app.processEvents()
    dlg._show_category("colours"); _app.processEvents()
    state = dlg._theme_state
    _click(state["ui"]["preset_btns"]["my_team"])
    # Toronto is a blue club: My Team must not be a blue wash --
    # tiles/headers/panel/strip all distinguishable.
    roles = _hub._roles()
    assert len({roles[k] for k in
                ("tiles", "headers", "panel", "strip")}) == 4
    _click(state["ui"]["preset_btns"]["ice_light"])
    assert _hub._roles()["background"] == "#eef3f8"
    # Role hex edit with harmony on drags headers with tiles.
    assert state["set_role_hex"]("tiles", "#b91c1c")
    assert _hub._roles()["tiles"] == "#b91c1c"
    assert _hub._roles()["headers"] == "#b91c1c"
    state["undo"](); _app.processEvents()
    assert _hub._roles()["tiles"] == "#d3e3f4"
    # Bad hex / bad import code rejected plainly, theme intact.
    assert not state["set_role_hex"]("tiles", "banana")
    state["export_code"]()
    code = state["ui"]["code_edit"].text()
    assert code.startswith("PDTHEME1.")
    state["ui"]["code_edit"].setText("garbage")
    state["import_code"]()
    assert state["warnings"]
    assert _hub._roles()["background"] == "#eef3f8"
    # Cancel reverts everything to Dynasty Navy.
    _click(_dialog_button(dlg, "Cancel"))
    assert _hub._roles() == hub_theme.default_theme()["roles"]
    assert _hub._hub_theme_preset == "dynasty_navy"


def test_colours_done_commits_and_persists():
    dlg = _hub._build_customize_dialog()
    dlg.resize(1280, 760); dlg.show(); _app.processEvents()
    dlg._show_category("colours"); _app.processEvents()
    state = dlg._theme_state
    _click(state["ui"]["preset_btns"]["retro_rink"])
    _click(_dialog_button(dlg, "Done"))
    assert _hub._hub_theme_preset == "retro_rink"
    loaded = hub_theme.load_current_theme(
        QSettings("Puck Dynasty", "Hub"))
    assert loaded["roles"] == _hub._roles()
    # Reset back to default for later tests.
    dlg2 = _hub._build_customize_dialog()
    dlg2.show(); _app.processEvents()
    dlg2._show_category("colours"); _app.processEvents()
    dlg2._theme_state["reset"](); _app.processEvents()
    _click(_dialog_button(dlg2, "Done"))
    assert _hub._roles() == hub_theme.default_theme()["roles"]


def test_paint_override_persist_and_not_stomped():
    _hub._set_hub_edit(True); _app.processEvents()
    btn = _hub.panel_next._paint_btn
    assert btn.isVisible()
    _click(btn)
    paint_dlg = _hub._paint_dialog
    assert paint_dlg.isVisible()
    green = [s for s in paint_dlg._swatches
             if s.property("paint_colour") == "#16a34a"][0]
    _click(green)
    assert _hub.panel_next._hue == "#16a34a"
    assert _hub._hub_paint["panels:next"]["body"] == "#16a34a"
    paint_dlg.accept()
    _hub._set_hub_edit(False)
    # Theme change does not stomp the explicit override.
    _hub._apply_hub_theme(hub_theme.preset_theme("midnight"),
                          preset="midnight")
    assert _hub.panel_next._hue == "#16a34a"
    _hub._apply_hub_theme(hub_theme.default_theme(),
                          preset="dynasty_navy")
    # Persisted in QSettings.
    import json
    raw = QSettings("Puck Dynasty", "Hub").value(
        "hub_theme/paint_overrides", "")
    assert json.loads(str(raw))["panels:next"]["body"] == "#16a34a"
    # Reset paint.
    _hub._set_widget_paint("panels", "next", "body", None)
    assert "panels:next" not in _hub._hub_paint
    assert _hub.panel_next._hue == _hub._roles()["panel"]


def test_extra_widgets_add_fill_and_span():
    dlg = _hub._build_customize_dialog()
    dlg.resize(1280, 760); dlg.show(); _app.processEvents()
    for cat, key in (("front_office", "cap_expiring"),
                     ("front_office", "key_dates"),
                     ("team_panels", "goalie_tandem"),
                     ("league", "league_leaders")):
        dlg._show_category(cat); _app.processEvents()
        _click(dlg._toggles[("panels", key)])
        assert key in _hub._hub_visible["panels"]
    _click(_dialog_button(dlg, "Done"))
    _hub.refresh(_game); _app.processEvents()
    for key in ("cap_expiring", "key_dates", "goalie_tandem",
                "league_leaders"):
        panel = getattr(_hub, "panel_" + key)
        assert panel.isVisible(), key
        assert panel._body.count() >= 1, key
    # Span adapts row count: wider cap panel shows more rows.
    _hub._hub_resize_widget("panels", "cap_expiring", 3)
    _hub.refresh(_game); _app.processEvents()
    wide = _hub.panel_cap_expiring._body.count()
    _hub._hub_resize_widget("panels", "cap_expiring", 1)
    _hub.refresh(_game); _app.processEvents()
    narrow = _hub.panel_cap_expiring._body.count()
    assert wide >= narrow


def test_rival_pinned_config():
    _hub._hub_widget_config["rival_name"] = "Boston Bruins"
    roster = _hub._hub_ctx[2].roster
    name = roster[0].full_name
    _hub._hub_widget_config["pinned_names"] = [name]
    _hub._save_widget_config()
    _hub._hub_visible["panels"].update(
        ["rival_watch", "pinned_players"])
    _hub.refresh(_game); _app.processEvents()
    assert _hub.panel_rival_watch._body.count() >= 1
    assert _hub.panel_pinned_players._body.count() >= 1
    import json
    raw = QSettings("Puck Dynasty", "Hub").value(
        "hub_theme/widget_config", "")
    cfg = json.loads(str(raw))
    assert cfg["rival_name"] == "Boston Bruins"
    assert cfg["pinned_names"] == [name]


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    # Order matters (shared hub): run in definition order.
    order = ["test_default_hub_unchanged",
             "test_colours_preview_cancel_reverts",
             "test_colours_done_commits_and_persists",
             "test_paint_override_persist_and_not_stomped",
             "test_extra_widgets_add_fill_and_span",
             "test_rival_pinned_config"]
    tests = [(n, globals()[n]) for n in order]
    passed = 0
    for name, fn in tests:
        fn()
        passed += 1
        print("PASS", name)
    print("%d/%d passed" % (passed, len(tests)))
