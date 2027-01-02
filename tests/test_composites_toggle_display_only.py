"""Composites show/hide toggle: default hidden, and only a display.

Chris and Caleb, 2026-12-31 (PD-61): composites are the core of every
game engine, always on. This toggle only shows or hides the ratings, so
no engine may read it. test_composites_drive_every_engine.py guards the
engines; this file guards the toggle. The no-attribute-editing and
no-category-average rules stand.

Canonical pref: settings.json ui_preferences.show_composite_ratings
(Settings > Interface). Legacy per-career flags are not consulted.

Run: python3 tests/test_composites_toggle_display_only.py
(Qt needed for player_profile import; source checks run without.)
"""
import json
import os
import sys
import tempfile
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Isolate settings.json before any settings read.
_TMP = tempfile.mkdtemp(prefix="pd_composites_test_")
os.environ["PD_USER_DATA"] = _TMP


def _src(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


def test_default_hidden_everywhere():
    import settings_store
    assert settings_store.default_settings(
    )["ui_preferences"]["show_composite_ratings"] is False
    from native_ui.screens import settings as st
    assert st._defaults()["ui_preferences"][
        "show_composite_ratings"] is False
    assert st._local_defaults()["ui_preferences"][
        "show_composite_ratings"] is False
    fields = {f[1]: f for f in st._FIELDS["ui_preferences"]}
    assert fields["show_composite_ratings"][2] == "bool"
    # Fresh user dir, no settings.json: hidden.
    assert st.get_show_composite_ratings() is False


def test_toggle_persists_and_gates():
    from native_ui.screens import settings as st
    from native_ui.screens.player_profile import composites_visible
    # Legacy per-career opt-ins never show composites by themselves.
    for game in (None, NS(), NS(show_composite_ratings=True),
                 NS(startup_settings={
                     "show_composite_ratings": True}),
                 NS(game_manager=NS(show_composite_ratings=True))):
        assert composites_visible(game) is False
    ok, msg = st.set_setting("ui_preferences",
                             "show_composite_ratings", True)
    assert ok, msg
    assert st.get_show_composite_ratings() is True
    with open(os.path.join(_TMP, "settings.json")) as f:
        raw = json.load(f)
    assert raw["ui_preferences"]["show_composite_ratings"] is True
    assert composites_visible() is True
    # Even a legacy career flag False does not override the pref.
    assert composites_visible(
        NS(show_composite_ratings=False)) is True
    ok, msg = st.set_setting("ui_preferences",
                             "show_composite_ratings", False)
    assert ok, msg
    assert st.get_show_composite_ratings() is False
    assert composites_visible() is False
    # Reset to defaults returns to hidden.
    st.set_setting("ui_preferences", "show_composite_ratings", True)
    ok, failures = st.reset_to_defaults()
    assert ok, failures
    assert st.get_show_composite_ratings() is False


def test_setup_has_the_same_switch_as_settings():
    """New game setup, under Fog of war: one saved choice, both places."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.screens import settings as st
    from native_ui.screens.setup import SetupScreen
    st.set_setting("ui_preferences", "show_composite_ratings", False)
    page = SetupScreen(None, NS(show_screen=lambda *_a: None))
    assert not page._opt_composites.isChecked()
    page._opt_composites.click()
    assert st.get_show_composite_ratings() is True
    page._opt_composites.click()
    assert st.get_show_composite_ratings() is False
    st.set_setting("ui_preferences", "show_composite_ratings", True)
    page.refresh()
    assert page._opt_composites.isChecked()
    st.set_setting("ui_preferences", "show_composite_ratings", False)
    page.deleteLater()
    app.processEvents()


def test_no_consumer_outside_display():
    """No sim/AI/scouting (or any other) module reads the toggle.

    Every production .py mentioning the pref/gate must be on the
    allowlist: the settings screen + store and new game setup
    (persist), the player profile (display), and legacy per-career
    False records that nothing reads (game_manager/universe_packs)."""
    allow = {
        "native_ui/screens/settings.py",
        "native_ui/screens/player_profile.py",
        "settings_store.py",
        "game_manager.py",          # legacy record, unread
        "universe_packs.py",        # legacy record, unread
        "native_ui/screens/setup.py",  # the same switch
    }
    needles = ("show_composite_ratings", "composites_visible",
               "get_show_composite_ratings")
    hits = set()
    for root, dirs, files in os.walk(REPO):
        dirs[:] = [d for d in dirs
                   if d not in ("archive", "tests", "__pycache__",
                                ".git", "dist", "build")
                   and not d.startswith("qa_")
                   and not d.startswith("playthrough")]
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            rel = os.path.relpath(path, REPO)
            with open(path, errors="ignore") as f:
                text = f.read()
            if any(n in text for n in needles):
                hits.add(rel)
    assert hits <= allow, sorted(hits - allow)
    # Named sim/AI/scouting surfaces, explicitly clean.
    for rel in ("simulation.py", "quick_sim.py",
                "spatial_hockey_engine.py", "ai_team_management.py",
                "ai_extension_planning.py", "scouting_profiles.py",
                "scout_perception.py", "trade_logic.py"):
        if os.path.exists(os.path.join(REPO, rel)):
            assert not any(n in _src(rel) for n in needles), rel


def test_panel_fog_safe_and_gated():
    src = _src("native_ui/screens/player_profile.py")
    assert "if composites_visible():" in src
    panel = src.split("def _composite_panel")[1].split(
        "\n    def ")[0]
    # Fog-safe scout-belief values, fail closed; never true blends.
    assert "perceived_composites_for_team" in panel
    assert "get_composite_ratings" not in panel
    assert "raw_composite" not in panel
    assert "display only" in panel.lower()
    # No attribute editing sneaks in with the panel.
    assert "QSpinBox" not in panel


if __name__ == "__main__":
    test_default_hidden_everywhere()
    test_toggle_persists_and_gates()
    test_no_consumer_outside_display()
    test_panel_fog_safe_and_gated()
    print("PASS test_composites_toggle_display_only")
