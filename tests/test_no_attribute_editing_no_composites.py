"""No attribute editing; composite ratings hidden by default.

2026-12-30 removals (Player Editor, live-league CSV export, comp:
view columns, circumstance debug) stand. Composite display was
re-ruled 2026-12-31: opt-in toggle, default hidden. The toggle is
display only; the composites themselves run every engine (PD-61)
-- see test_composites_toggle_display_only.py for the full guard.
Run: python3 tests/test_no_attribute_editing_no_composites.py
"""
import os
import sys
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def _src(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


def test_no_live_attribute_editor():
    src = _src("native_ui/screens/player_editor.py")
    assert "QSpinBox" not in src
    assert "_attr_spins" not in src
    assert "Apply edits" not in src
    assert "Export current league" not in src
    assert 'title = "CSV Roster Import"' in src
    reg = _src("native_ui/depth_registration.py")
    assert "Player Editor" not in reg
    assert "CSV Roster Import" in reg
    import csv_roster_importer
    assert not hasattr(csv_roster_importer, "export_league_to_csv")


def test_no_staff_attribute_editor():
    for rel in ("native_ui/screens/staff.py",
                "native_ui/screens/staff_detail.py"):
        src = _src(rel)
        assert "Edit Attributes" not in src
        assert "_attr_spins" not in src


def test_composites_default_hidden():
    # Default hidden; legacy per-career flags never opt in. The
    # only opt-in is the settings.json display pref (isolated in
    # test_composites_toggle_display_only.py).
    src = _src("native_ui/screens/player_profile.py")
    assert "def composites_visible(game=None):" in src
    assert "get_show_composite_ratings" in src
    from native_ui.screens.player_profile import composites_visible
    # Point settings at an empty user dir: default must be hidden.
    import tempfile
    old = os.environ.get("PD_USER_DATA")
    os.environ["PD_USER_DATA"] = tempfile.mkdtemp()
    try:
        for game in (None, NS(), NS(show_composite_ratings=True),
                     NS(startup_settings={
                         "show_composite_ratings": True}),
                     NS(game_manager=NS(show_composite_ratings=True))):
            assert composites_visible(game) is False
    finally:
        if old is None:
            os.environ.pop("PD_USER_DATA", None)
        else:
            os.environ["PD_USER_DATA"] = old


def test_composite_setting_forced_off():
    setup = _src("native_ui/screens/setup.py")
    # The switch is back in setup (Chris, 2027-01-02), display only.
    assert 'set_setting("ui_preferences", "show_composite_ratings"' in setup
    assert "Composite ratings — show" not in setup
    gm = _src("game_manager.py")
    assert "self.show_composite_ratings = False" in gm
    assert "settings.get('show_composite_ratings', True)" not in gm
    uni = _src("universe_packs.py")
    assert "game.show_composite_ratings = False" in uni


def test_no_composite_columns_or_views():
    import player_views as pv
    assert not [k for k in pv.COLUMN_DEFS if k.startswith("comp:")]
    assert "Composites" not in pv.VIEWS
    for cols in pv.VIEWS.values():
        assert not [c for c in cols if c.startswith("comp:")]
    ctx = pv.ViewContext()
    assert ctx.composite(object(), "finishing") is None
    assert pv.column_text("comp:finishing", object(), ctx) == "--"
    assert pv.column_sort("comp:finishing", object(), ctx) is None


def test_persisted_custom_view_comp_columns_stripped(tmp_path):
    import json
    import player_views as pv
    orig = pv._CUSTOM_PATH
    path = str(tmp_path / "player_views.json")
    try:
        with open(path, "w") as f:
            json.dump({"views": {"Mine": ["name", "comp:finishing"],
                                 "OnlyComp": ["comp:skating"]}}, f)
        pv._CUSTOM_PATH = path
        views = pv.load_custom_views()
        assert views == {"Mine": ["name"]}, views
    finally:
        pv._CUSTOM_PATH = orig


def test_circumstance_screen_no_composite_debug():
    src = _src("native_ui/screens/systems_circumstance.py")
    assert "circumstance_shift" not in src
    assert "_COMPOSITE_LABELS" not in src
    assert "Composite:" not in src
    assert "Applied shifts" not in src


def test_profile_composite_panel_gated_display_only():
    src = _src("native_ui/screens/player_profile.py")
    # Panel exists only behind the default-hidden toggle, fog-safe.
    assert "if composites_visible():" in src
    assert "perceived_composites_for_team" in src
    assert "get_composite_ratings" not in src


def test_save_fingerprint_binds_attributes():
    import copy
    import save_load_system as sl
    sd = {"user_team": "A", "current_date": "2026-09-01",
          "league": {"season_year": 2026, "teams": [
              {"team_name": "A",
               "roster": [{"id": 1, "shooting": 70, "potential": 80,
                           "age": 25, "morale": 50,
                           "contract": {"salary": 1000000,
                                        "years_remaining": 2}}],
               "ahl_roster": [], "prospects": [],
               "staff": [{"id": 9, "coaching": 70}]}]},
          "free_agents": []}
    sd["integrity"] = sl._pool_fingerprint(sd)
    assert sd["integrity"]["version"] == 4  # v4 binds draft picks
    assert sl.validate_save_data(sd)[0] is True
    for mutate in (
            lambda d: d["league"]["teams"][0]["roster"][0]
            .update(shooting=99),
            lambda d: d["league"]["teams"][0]["roster"][0]
            .update(potential=99),
            lambda d: d["league"]["teams"][0]["roster"][0]
            ["contract"].update(salary=1),
            lambda d: d["league"]["teams"][0]["staff"][0]
            .update(coaching=99)):
        bad = copy.deepcopy(sd)
        mutate(bad)
        assert sl.validate_save_data(bad)[0] is False
    # Volatile morale is not bound; legacy v2 still verifies.
    ok = copy.deepcopy(sd)
    ok["league"]["teams"][0]["roster"][0]["morale"] = 99
    assert sl.validate_save_data(ok)[0] is True
    v2 = copy.deepcopy(sd)
    v2["integrity"] = sl._pool_fingerprint_v2(v2)
    assert sl.validate_save_data(v2)[0] is True


def test_speech_and_backing_once_per_day():
    import reputation_system as rs
    team = NS(roster=[], dynamics_log=[])
    roster = [NS(happiness=50, morale=50)
              for _ in range(5)]
    team.roster = roster
    coach = NS(motivating=90, leadership=90,
                                  full_name="Coach")
    rs.apply_inspiring_speech(team, coach, roster)
    after_first = [p.happiness for p in roster]
    for _ in range(10):
        rs.apply_inspiring_speech(team, coach, roster)
    assert [p.happiness for p in roster] == after_first
    import media_engine as me
    league = NS(media_narratives=[])
    r1 = me.gm_public_backing(league, team, target="room")
    after_backing = [(p.happiness, p.morale) for p in roster]
    for _ in range(10):
        r = me.gm_public_backing(league, team, target="room")
        assert r["ok"] is False
    assert [(p.happiness, p.morale) for p in roster] == after_backing
    assert r1["ok"] is True


def test_season_goal_window_and_floor():
    from datetime import date
    import season_goals as sg
    p = NS(full_name="Star", age=22,
                              primary_position="LW",
                              season_history=[], season_goal=None)
    # April: outcomes known -> rejected
    ok, _ = sg.set_season_goal(p, "goals", 40, on_date=date(2027, 4, 1))
    assert not ok
    # Preseason but trivial target -> rejected
    ok, msg = sg.set_season_goal(p, "goals", 1, on_date=date(2026, 9, 15))
    assert not ok and "too easy" in msg
    # Preseason credible target -> ok; clear locked in April
    ok, _ = sg.set_season_goal(p, "goals", 30, on_date=date(2026, 9, 15))
    assert ok
    assert sg.clear_season_goal(p, on_date=date(2027, 4, 1)) is False
    assert sg.get_season_goal(p) is not None
    assert sg.clear_season_goal(p, on_date=date(2026, 9, 20)) is True


def test_captaincy_resolution_one_shot():
    src = _src("dressing_room.py")
    assert "captaincy_crisis_resolved" in src
    assert '_dr["captaincy_crisis"] = False' in src


def test_a_second_talk_cannot_reroll_the_first():
    import random
    import dressing_room as dr
    team = NS(team_name="T", roster=[], staff=[])
    now = {"situation": "pregame", "score_state": "tied"}
    first = dr.give_talk(team, "calm", now, rng=random.Random(1), day_key="d1")
    for seed in range(20):
        again = dr.give_talk(team, "fired-up", now,
                             rng=random.Random(seed), day_key="d1")
        assert again["repeat"]
        assert (again["boost"], again["outcome"]) == (
            first["boost"], first["outcome"])
    assert not dr.give_talk(team, "calm", now, rng=random.Random(1),
                            day_key="d2")["repeat"]


def test_practice_one_session_and_familiarity_cap():
    src = _src("enhanced_practice_system.py")
    assert "already_practiced" in src
    assert "_fam_gain_amt" in src
    assert "min(95.0" in src


def test_press_morale_scales_not_flat_five():
    # PD-30: presser handlers extracted to game_manager_inbox verbatim.
    src = _src("game_manager_inbox.py")
    assert "_delta = max(-3, min(3, total_morale))" in src


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_")]
    for fn in fns:
        fn()
        print("PASS", fn.__name__)
    print(f"{len(fns)}/{len(fns)} pass")
