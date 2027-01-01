"""Structural pass 4 lane D: shipped-dead caller migration + quarantine.

Pass3 ratcheted the red list; pass4 migrates the callers lane D owns
and quarantines what that frees (caller migration first, exclusion
second -- never exclude a module with a live closure importer):

1. native manager screen: analytics_hub -> native analytics ports
   (verbatim bodies; differential-tested below on fixtures).
   analytics_hub was its sole closure importer.
2. native setup screen: new_game_setup -> new_game_config (logic
   extracted verbatim, no Tk). That frees new_game_setup, and with
   it roster_import_wizard (sole importer was the Tk wizard) and
   ehm_roster_importer (sole importer was the wizard). The Tk
   wizard/EHM-db import were unreachable in the native bundle
   (tkinter/customtkinter hard-excluded); CSV import stays via
   csv_roster_importer. new_game_setup re-exports the logic.

   Update 2026-12-29 (Item 10 delete-debt, fd7a4bc): the
   quarantined legacy Tk modules (analytics_hub, new_game_setup,
   windows, settings_window, trade_deadline_center, main, ...)
   moved from the repo root to archive/legacy_tk_2026-12-29/;
   native Qt is the sole UI. Differentials below load the frozen
   originals from that quarantine by path and assert the root
   copies stay gone.

Closure 323 -> 320, allowlist updated in the same change.

Remaining red list (exact census below): every importer is now
engine/Tk-dual owned outside lane D (game_manager, quick_sim,
fantasy_draft/event_day_hubs chains, dual-use dressing_room /
draft_lottery / settings_window). coordinate_simulation is LIVE
(quick_sim coordinate_engine positions/movement), not dead --
reclassified in qa_struct4_laneD/REPORT.md; it stays ratcheted so
a second importer cannot sneak in unnoticed.

Run: python -m unittest tests.test_struct4_laneD_architecture
"""
import ast
import glob
import importlib.util
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
try:
    import pytest  # noqa: F401
except Exception:
    sys.modules.setdefault("pytest", types.ModuleType("pytest"))

from tests.test_r18_bundle_hygiene import (  # noqa: E402
    _closure, _dynamic_imports, _iter_local_modules, _resolve,
    _spec_allowlist, _static_imports)

QUARANTINED = {
    "main", "ui_components", "player_faces",
    "player_agency", "development_uncertainty",
    "advanced_stats_analytics", "rink_geometry", "bulk_ai_club",
    # Pass4, after caller migration:
    "analytics_hub", "new_game_setup", "roster_import_wizard",
    "ehm_roster_importer",
    # Pass5 lane D, after caller migration (see
    # tests/test_struct5_laneD_architecture.py):
    "windows", "staff_management_window", "trade_deadline_center",
    "player_filters", "player_view_ui", "ui_widgets",
    # Pass6 lane D, after caller migration (see
    # tests/test_struct6_laneD_architecture.py):
    "GAME_VIEWER", "settings_window", "scroll_manager",
}

RED_LIST_IMPORTERS = {
    "ctk_theme": {"draft_lottery", "dressing_room",
                  "game_manager", "manager_hub_window", "pbp_visual_sim",
                  "player_context_menu"},
    "modern_ui": {"game_manager"},
    "modern_widgets": {"pbp_visual_sim"},
    "coordinate_simulation": {"quick_sim"},
    "pbp_visual_sim": {"game_manager"},
}

_CENSUS = None

# Item 10 (2026-12-29, fd7a4bc) moved the quarantined legacy Tk
# modules from the repo root to archive/legacy_tk_2026-12-29/;
# native Qt is the sole UI and nothing shipped imports them.
# Differential tests load the frozen originals from the quarantine
# by path so the verbatim-extract identity checks keep their teeth
# without resurrecting a root import path.
LEGACY_TK_DIR = os.path.join(ROOT, "archive", "legacy_tk_2026-12-29")


def _load_quarantined(name):
    """Load a quarantined legacy module from the archive by path.

    Loaded under a quarantined_* name (never the bare name); the
    archive dir is on sys.path only during exec so sibling legacy
    imports resolve, and sibling legacy modules pulled in are
    evicted from sys.modules afterwards.
    """
    path = os.path.join(LEGACY_TK_DIR, name + ".py")
    assert os.path.isfile(path), f"{name} missing from quarantine"
    assert not os.path.isfile(os.path.join(ROOT, name + ".py")), \
        f"{name} resurrected at repo root"
    spec = importlib.util.spec_from_file_location(
        f"quarantined_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    before = set(sys.modules)
    sys.path.insert(0, LEGACY_TK_DIR)
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.path.remove(LEGACY_TK_DIR)
        for key in set(sys.modules) - before:
            f = getattr(sys.modules[key], "__file__", "") or ""
            if f and os.path.dirname(os.path.abspath(f)) == LEGACY_TK_DIR:
                del sys.modules[key]
    return mod



def _census():
    global _CENSUS
    if _CENSUS is None:
        mods = _iter_local_modules()
        roots = {"puck_dynasty_native"} | {
            m for m in mods
            if m == "native_ui" or m.startswith("native_ui.")}
        closure = _closure(mods, roots)
        closure.discard("puck_dynasty_native")
        importers = {}
        for m in closure:
            targets = {_resolve(mods, i)
                       for i in (_static_imports(mods[m], m)
                                 + _dynamic_imports(mods[m]))}
            for t in targets:
                if t:
                    importers.setdefault(t, set()).add(m)
        _CENSUS = (mods, closure, importers)
    return _CENSUS


def _spec_excludes():
    with open(os.path.join(ROOT, "puck_dynasty_native.spec")) as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "excludes":
            return {e.value for e in node.value.elts
                    if isinstance(e, ast.Constant)}
    raise AssertionError("spec has no excludes list")


def _imported_names(path):
    """Top-level module names imported (static + literal dynamic)."""
    with open(path, errors="ignore") as fh:
        tree = ast.parse(fh.read())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            names.add(n.module.split(".")[0])
        elif (isinstance(n, ast.Call)
              and isinstance(n.func, ast.Attribute)
              and n.func.attr == "import_module" and n.args
              and isinstance(n.args[0], ast.Constant)):
            names.add(str(n.args[0].value).split(".")[0])
    return names


class TestBundleClosure(unittest.TestCase):
    def test_closure_equals_allowlist(self):
        _mods, closure, _imp = _census()
        allow = set(_spec_allowlist())
        self.assertEqual(
            closure, allow,
            f"missing={sorted(closure - allow)[:10]} "
            f"extra={sorted(allow - closure)[:10]}")

    def test_quarantined_stay_out_and_excluded(self):
        _mods, closure, importers = _census()
        excludes = _spec_excludes()
        for mod in sorted(QUARANTINED):
            self.assertNotIn(mod, closure,
                             f"{mod} re-entered the bundle closure")
            self.assertIn(mod, excludes,
                          f"{mod} dropped from spec excludes")
            self.assertEqual(importers.get(mod, set()), set(),
                             f"{mod} gained closure importers: "
                             f"{sorted(importers.get(mod, ()))}")

    def test_red_list_importers_exact(self):
        _mods, closure, importers = _census()
        for mod, expected in sorted(RED_LIST_IMPORTERS.items()):
            self.assertIn(mod, closure,
                          f"{mod} left closure: quarantine it in the "
                          "spec and move it to QUARANTINED here")
            self.assertEqual(
                importers.get(mod, set()), expected,
                f"{mod} importer census drifted: "
                f"now={sorted(importers.get(mod, ()))} "
                f"registry={sorted(expected)}")

    def test_no_native_ui_imports_red_or_quarantined(self):
        banned = set(RED_LIST_IMPORTERS) | QUARANTINED
        for f in glob.glob(os.path.join(ROOT, "native_ui/**/*.py"),
                           recursive=True):
            hit = _imported_names(f) & banned
            self.assertEqual(hit, set(),
                             f"{os.path.relpath(f, ROOT)} imports "
                             f"red/quarantined {sorted(hit)}")


class TestCallerMigration(unittest.TestCase):
    def test_migrated_callers_use_new_homes(self):
        mgr = _imported_names(
            os.path.join(ROOT, "native_ui/screens/manager.py"))
        self.assertNotIn("analytics_hub", mgr)
        setup = _imported_names(
            os.path.join(ROOT, "native_ui/screens/setup.py"))
        self.assertNotIn("new_game_setup", setup)
        self.assertIn("new_game_config", setup)

    def test_new_game_config_has_no_tk(self):
        names = _imported_names(os.path.join(ROOT, "new_game_config.py"))
        self.assertEqual(names & {"tkinter", "customtkinter",
                                  "modern_widgets", "modern_ui",
                                  "ctk_theme", "popup_system"}, set())

    def test_new_game_config(self):
        import new_game_config as cfg
        wiz = _load_quarantined("new_game_setup")  # frozen original
        for name in ("make_config", "build_database_config",
                     "preview_team_names", "parse_start_date",
                     "fast_forward_to_start_date"):
            self.assertIs(getattr(wiz, name), getattr(cfg, name), name)
        cases = [
            {}, {"user_team": "Boston Bruins"},
            {"database_size": "small", "leagues": ["NHL"],
             "user_league": "NHL", "user_team": "Nope"},
            {"database_size": "bogus", "leagues": ["XXX"],
             "playoff_format": "bogus", "scoring_rate": 9},
            {"leagues": ["AHL", "NHL"], "user_league": "AHL",
             "sim_detail": {"AHL": "full", "NHL": "bogus"}},
        ]
        for kw in cases:
            made = cfg.make_config(**kw)
            self.assertIn(made["database_size"], cfg.DATABASE_SIZES, kw)
            self.assertTrue(made["leagues"], kw)
            self.assertIn(made["user_league"], made["leagues"], kw)
            built = cfg.build_database_config(cfg.make_config(**kw))
            self.assertEqual(built.total_players,
                             cfg.DATABASE_SIZES[
                                 cfg.make_config(**kw)["database_size"]
                             ]["total_players"])
        self.assertEqual(len(cfg.preview_team_names("NHL")), 32)
        self.assertEqual(cfg.preview_team_names("ECHL"), [])
        self.assertEqual(str(cfg.parse_start_date("November 1, 2026")),
                         "2026-11-01")
        self.assertIsNone(cfg.parse_start_date("whenever"))
        with self.assertRaises(ValueError):
            cfg.build_database_config({"database_size": "bogus"})

    def test_analytics_ports_differential(self):
        # Native ports (manager's new source) vs Tk analytics_hub
        # originals, same fixtures, exact equality.
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        hub = _load_quarantined("analytics_hub")  # frozen original
        from native_ui.screens import analytics as nat

        class Team:
            team_name = "Boston Bruins"
            analytics_games = [
                {"home": "Boston Bruins", "away": "Toronto Maple Leafs",
                 "date": "2026-10-08", "home_score": 3, "away_score": 2,
                 "shots": [
                     {"team": "Boston Bruins", "xg": 0.20,
                      "outcome": "goal", "player": "A"},
                     {"team": "Boston Bruins", "xg": 0.05,
                      "outcome": "save", "player": "B"},
                     {"team": "Toronto Maple Leafs", "xg": 0.30,
                      "outcome": "goal", "player": "C"}],
                 "entries": [
                     {"team": "Boston Bruins", "type": "controlled"},
                     {"team": "Boston Bruins", "type": "dump_in"},
                     {"team": "Toronto Maple Leafs", "type": "carry"}],
                 "momentum": [
                     {"period": 1, "time": "10:00",
                      "value": "heavily_favoring_home"},
                     {"period": 2, "time": "05:00",
                      "value": "favoring_away"}]},
                {"home": "New York Rangers", "away": "Boston Bruins",
                 "date": "2026-10-10", "home_score": 1, "away_score": 4,
                 "shots": [], "entries": [], "momentum": []},
            ]

        team = Team()
        self.assertEqual(nat.team_games(team), hub.team_games(team))
        for rec in team.analytics_games:
            for fn in ("game_label", "shots_for", "entries_for",
                       "momentum_points"):
                self.assertEqual(getattr(nat, fn)(rec, "Boston Bruins"),
                                 getattr(hub, fn)(rec, "Boston Bruins"),
                                 fn)
            shots = hub.shots_for(rec, "Boston Bruins")
            self.assertEqual(nat.player_xg_rows(shots),
                             hub.player_xg_rows(shots))
            entries = hub.entries_for(rec, "Boston Bruins")
            self.assertEqual(nat.entry_breakdown(entries),
                             hub.entry_breakdown(entries))
        self.assertEqual(nat.team_games(object()), hub.team_games(object()))


class TestHumanBlindPrep(unittest.TestCase):
    def test_tester_packet_has_blind_protocols(self):
        with open(os.path.join(ROOT, "TESTER_PACKET.md")) as fh:
            packet = fh.read()
        for marker in ("Protocol A — Caleb PC",
                       "Protocol B — Chris first look",
                       "not**\nbeta-ready", "gate is FAIL",
                       "Load Selected", "Close", "Stop rule",
                       "EHM comparison"):
            self.assertIn(marker, packet,
                          f"TESTER_PACKET.md missing {marker!r} "
                          "(human blind prep regressed)")

    def test_ci_runs_struct4_suite(self):
        with open(os.path.join(
                ROOT, ".github/workflows/build-native.yml")) as fh:
            wf = fh.read()
        self.assertIn("tests/test_struct4_laneD_architecture.py", wf,
                      "CI does not run struct4 lane D guards "
                      "(evidence substitution)")


if __name__ == "__main__":
    unittest.main()
