"""Chris queue lane A regressions (2026-12-29).

Composites showing while OFF, right-click extend, contract estimate,
season meeting re-arm/seal, coach ambition/tendency chips, top-5
attributes. Pure/AST level: no Qt binding available headless here.
Run: python3 tests/test_chris_queue_lane_a.py
"""
import ast
import os
import sys
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def _src(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


def _exec_fn(rel, name, globs):
    tree = ast.parse(_src(rel))
    node = next(n for n in tree.body
                if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), rel, "exec"),
         globs)
    return globs[name]


def test_composites_off_gate():
    # 2026-12-31 ruling: default hidden, display-only opt-in via
    # settings.json pref only. Legacy per-career flags (incl.
    # hand-edited True) never show composites; with no pref set
    # (empty user dir) the gate is False for every legacy shape.
    import tempfile
    old = os.environ.get("PD_USER_DATA")
    os.environ["PD_USER_DATA"] = tempfile.mkdtemp()
    try:
        vis = _exec_fn("native_ui/screens/player_profile.py",
                       "composites_visible", {})
        assert vis(NS(show_composite_ratings=False)) is False
        assert vis(NS(show_composite_ratings=True)) is False
        assert vis(NS(game_manager=NS(
            show_composite_ratings=True))) is False
        assert vis(NS(startup_settings={
            "show_composite_ratings": True})) is False
        assert vis(NS()) is False  # old saves
    finally:
        if old is None:
            os.environ.pop("PD_USER_DATA", None)
        else:
            os.environ["PD_USER_DATA"] = old
    src = _src("native_ui/screens/player_profile.py")
    assert "if composites_visible():" in src


def test_top5_attributes():
    src = _src("native_ui/screens/player_profile.py")
    assert "ranked[:5]" in src and "ranked[-5:]" in src
    assert "ranked[:4]" not in src


def test_contract_estimate_matches_engine():
    from salary_cap_system import base_ask_dollars
    est = _exec_fn(
        "native_ui/screens/contracts.py", "_extension_estimate",
        {"_player_ovr": lambda p, t=None: 80,
         "safe_call": lambda fn, d=None, context="": fn()})
    p = NS(age=27, primary_position=NS(value="C"), contract=NS(entry_level=False))
    ask = base_ask_dollars(80, 27, False, "C")
    e1 = est(p, 104_000_000, None, years=1)
    assert e1["aav_estimate"] == ask, e1
    assert e1["accept_low"] == int(ask * 0.9)
    assert e1["accept_high"] is None  # no upper bound in engine
    e5 = est(p, 104_000_000, None, years=5)
    assert e5["accept_low"] == int(ask * 0.9 * 1.08)  # term priced
    # old curve quoted ~$13.7M for this player; ask is far below
    assert ask < 9_000_000


def test_right_click_extend_paths():
    contracts = _src("native_ui/screens/contracts.py")
    assert "_open_pending" in contracts and "QTimer.singleShot(0" in contracts
    assert contracts.count("ahl_roster") >= 4  # lookup+kind+tables
    for rel in ("native_ui/widgets/player_table.py",
                "native_ui/screens/camp.py"):
        assert "ahl_roster" in _src(rel), rel  # own AHL gets menu items
    roster = _src("native_ui/screens/roster.py")
    assert 'getattr(player, "contract", None) is not None' in roster


def test_coach_ambition_tendency_chips():
    from native_ui.screens.season_meeting_helpers import _personality_chips
    coach = NS(ambition="stanley_cup", control_need=80,
               working_with_youngsters=40, morale=60,
               attacking_coaching=85, defensive_coaching=60,
               first_nhl_chair=False)
    chips = dict(_personality_chips(coach))
    assert chips["Ambition"] == "Cup-or-bust"
    assert chips["Tendency"] == "Attack-first"
    meeting = _src("native_ui/screens/season_meeting.py")
    assert "_personality_chips" in meeting and "_render_chips" in meeting


def test_meeting_rearm_and_seal():
    meeting = _src("native_ui/screens/season_meeting.py")
    assert "is_meeting_pending" in meeting  # refresh re-arm check
    assert "Sealing failed" in meeting     # failed seal stays open
    assert "Do NOT _persist() the done draft" in meeting


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("ALL PASS")
