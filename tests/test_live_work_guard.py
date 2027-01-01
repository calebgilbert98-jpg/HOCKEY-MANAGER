"""Guards for work that disappeared without a failing build.

1. Shipping code may not use names that are never defined. Broad
   except blocks hid these: the Free Agents screen was empty from
   2026-12-29 because one row helper read an undefined variable.
2. Features that stale-tree pushes already wiped once must still be
   present. Removing one on purpose means editing PROTECTED here.

Stdlib only, so CI can run it without Qt.
"""
import ast
import builtins
import os
import symtable

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"archive", ".git", "tests", "__pycache__", "ux_mockups", "qtstub",
        "build", "dist", "pyi_build"}

# Existing cases only. Delete an entry when it is fixed; never add one.
KNOWN_UNDEFINED = {
    # Unreachable or uncalled leftovers from main.py.
    ("game_classes.py", "_check_team_constraints_flexible", "nhl_teams"),
    ("game_classes.py", "_check_team_constraints_flexible",
     "scheduled_games"),
    ("game_manager.py", "_generate_players", "FIRST_NAMES"),
    ("game_manager.py", "_generate_players", "LAST_NAMES"),
    ("game_manager.py", "_generate_players",
     "POSITION_SPECIFIC_ATTRIBUTES_AVAILABLE"),
    ("game_manager.py", "_generate_players", "PlayerV2"),
    ("game_manager.py", "_generate_staff", "FIRST_NAMES"),
    ("game_manager.py", "_generate_staff", "LAST_NAMES"),
    ("game_manager.py", "_lightweight_team_stats", "result"),
    ("simulation.py", "_is_on_power_play", "attacking_team"),
    ("simulation.py", "_is_on_power_play", "defending_team"),
    # Legacy Tk-only paths.
    ("game_manager.py", "_close", "tk"),
    ("game_manager.py", "_create_awards_section", "ttk"),
    ("game_manager.py", "_create_leaders_section", "ttk"),
    ("game_manager.py", "_create_team_summary_section", "ttk"),
    ("game_manager.py", "qol_confirm", "InGamePopup"),
    ("game_manager.py", "qol_confirm", "tk"),
    ("player_browser.py", "draft_player", "talent_tier"),
    ("player_context_menu.py", "add_staff_context_menu",
     "context_menu_manager"),
    ("stats_standings_window.py", "_analytics_tab", "ct"),
}

PROTECTED = [
    # file, text, what it is
    ("native_ui/main_window.py", "Fantasy draft pending",
     "hub does not show roster numbers before a fantasy draft"),
    ("native_ui/main_window.py", "def _strength_bar",
     "hub strength bars"),
    ("native_ui/screens/analytics.py", "def show_team_page",
     "Team tab that the Team Analytics route opens"),
    ("native_ui/screens/base.py", "def _lottery_rows",
     "lottery odds listed weakest club first"),
    ("native_ui/screens/base.py", "def _proj_label",
     "no fake 'proj 0.0 OVR'"),
    ("native_ui/screens/offer_sheets.py", "_left_panels_host",
     "offer sheet panels under an empty target list"),
    ("native_ui/screens/media_center.py", "_jour_bottom_lay",
     "journalist faces panel"),
    ("native_ui/screens/standings.py", "proj",
     "preseason projected standings"),
    ("multiplayer/net_host.py", '"ready": bool(',
     "ready state in the multiplayer lobby"),
    ("condition_system.py", "def seed_day_one_condition",
     "day-one player condition variance"),
    ("reputation_system.py", "def _pair_seed",
     "regional rivalries differ on day one"),
    (".github/workflows/build-native.yml", "--workpath pyi_build",
     "without it every Windows build fails silently"),
]


def _shipping_files():
    for dp, dn, fn in os.walk(REPO):
        dn[:] = [d for d in dn if d not in SKIP
                 and not d.startswith(("qa_", "playthrough", "mp_adv"))]
        for f in fn:
            if f.endswith(".py") and not f.startswith("qa_"):
                yield os.path.join(dp, f)


def _undefined(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        src = fh.read()
    tree = ast.parse(src)
    if any(isinstance(n, ast.ImportFrom)
           and any(a.name == "*" for a in n.names)
           for n in ast.walk(tree)):
        return set()
    top = symtable.symtable(src, path, "exec")
    known = set(dir(builtins)) | {
        "__file__", "__path__", "__class__", "__module__", "__qualname__",
        "__annotations__", "__conditional_annotations__"}
    known |= {s.get_name() for s in top.get_symbols()
              if s.is_assigned() or s.is_imported() or s.is_namespace()}

    def scopes(t):
        yield t
        for c in t.get_children():
            yield from scopes(c)

    all_scopes = list(scopes(top))
    for t in all_scopes[1:]:
        known |= {s.get_name() for s in t.get_symbols()
                  if s.is_declared_global() and s.is_assigned()}
    rel = os.path.relpath(path, REPO).replace(os.sep, "/")
    return {(rel, t.get_name(), s.get_name())
            for t in all_scopes for s in t.get_symbols()
            if s.is_referenced() and s.get_name() not in known
            and not s.get_name().startswith(".")
            and (s.is_global() or t is top)}


def test_no_new_undefined_names():
    found = set()
    for path in _shipping_files():
        found |= _undefined(path)
    new = sorted(found - KNOWN_UNDEFINED)
    assert not new, "undefined names (these crash when reached): %s" % new


def test_known_list_only_shrinks():
    found = set()
    for path in {os.path.join(REPO, *k[0].split("/"))
                 for k in KNOWN_UNDEFINED}:
        if os.path.exists(path):
            found |= _undefined(path)
    fixed = sorted(k for k in KNOWN_UNDEFINED - found
                   if os.path.exists(os.path.join(REPO, *k[0].split("/"))))
    assert not fixed, "fixed, so remove from KNOWN_UNDEFINED: %s" % fixed


def test_restored_work_still_present():
    missing = []
    for rel, text, what in PROTECTED:
        with open(os.path.join(REPO, *rel.split("/")),
                  encoding="utf-8") as fh:
            if text not in fh.read():
                missing.append(f"{rel}: {what}")
    assert not missing, (
        "live work was overwritten (stale tree pushed?): %s" % missing)


def test_no_retired_file_is_back_in_the_root():
    """Old-copy pushes bring these back; the release build checks too."""
    import importlib.util
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "packaging", "check_legacy_root.py")
    spec = importlib.util.spec_from_file_location("check_legacy_root", path)
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert guard.returned() == []
