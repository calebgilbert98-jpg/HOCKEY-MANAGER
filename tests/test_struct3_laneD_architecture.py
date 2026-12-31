"""Structural pass 3 lane D: architecture CI guards.

Fresh-audit2 repeat classes 9/10/11: bundle/registry drift, evidence
substitution (guards in qa_* not tests/CI), twin/god accretion with
shipped-dead modules. These guards make the current truth a ratchet:

1. Bundle closure == spec allowlist (exact, both directions).
2. Quarantined modules stay out of the closure AND in spec excludes.
3. Shipped-dead red list: exact importer census inside the closure.
   A new importer fails (growth); a removed importer fails until the
   registry is updated (stale entries cannot hide a quarantine win).
   This does NOT claim unreachable-shipped == 0: every red-list module
   still has live importers, named here with their blockers in
   qa_struct3_laneD/REPORT.md. Excluding them today would silently
   kill reachable paths (fix2 lane B census).
4. Screen registry census: every native_ui/screens module is either
   registered or a named helper; every registered screen is reachable
   (literal show_screen caller or depth-menu registration).
5. CI actually runs the guard suites (workflow text census).

Run: python -m unittest tests.test_struct3_laneD_architecture
"""
import ast
import glob
import os
import re
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
# The r18 analyzer is the single closure implementation; reuse it
# rather than forking a second definition (definition drift is the
# disease). It imports pytest at module level; stub only if absent
# so unittest runs work on rigs without pytest (CI has the real one).
try:
    import pytest  # noqa: F401
except Exception:
    sys.modules.setdefault("pytest", types.ModuleType("pytest"))

from tests.test_r18_bundle_hygiene import (  # noqa: E402
    _closure, _dynamic_imports, _iter_local_modules, _resolve,
    _spec_allowlist, _static_imports)

# Quarantined from the package: no live closure importer, spec-excluded.
QUARANTINED = {
    "main", "ui_components", "player_faces",
    "player_agency", "development_uncertainty",
    "advanced_stats_analytics", "rink_geometry", "bulk_ai_club",
    # Pass4 lane D, after caller migration (see
    # tests/test_struct4_laneD_architecture.py):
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

# Shipped-dead remainder (still in closure via these exact importers).
# Update ONLY with a census rerun + report note; see REPORT.md.
RED_LIST_IMPORTERS = {
    "ctk_theme": {"draft_lottery", "dressing_room",
                  "game_manager", "manager_hub_window", "pbp_visual_sim",
                  "player_context_menu"},
    "modern_ui": {"game_manager"},
    "modern_widgets": {"pbp_visual_sim"},
    "coordinate_simulation": {"quick_sim"},
    "pbp_visual_sim": {"game_manager"},
}

# Screen-package modules that are helpers, not screens.
# Embedded tabs / shared row+component helpers (2026-12-29 census):
# club_finances_tab is a tab inside finances, scout_synthesis_tab
# inside scouting, tactical_report_tab inside tactics, universe_packs
# is the Setup-embedded wizard tab, spice/availability_rows are
# shared component/row helpers, lineup_source is the shared
# Lines/Depth/Watch lineup normalizer. None is a registered screen;
# each is reachable only through its host screen.
SCREEN_HELPERS = {"base", "depth_common", "fog_display",
                  "season_meeting_helpers", "systems_common",
                  "spice", "club_finances_tab", "universe_packs",
                  "scout_synthesis_tab", "availability_rows",
                  "lineup_source", "tactical_report_tab"}

_CENSUS = None


def _census():
    """(mods, closure, importer_map) computed once per process."""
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
        src = fh.read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "excludes":
            return {e.value for e in node.value.elts
                    if isinstance(e, ast.Constant)}
    raise AssertionError("spec has no excludes list")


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


class TestRedListCensus(unittest.TestCase):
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


class TestScreenRegistryCensus(unittest.TestCase):
    def _registered(self):
        reg, depth = {}, set()
        for rel in ("native_ui/main_window.py",
                    "native_ui/depth_registration.py"):
            with open(os.path.join(ROOT, rel)) as fh:
                tree = ast.parse(fh.read())
            for n in ast.walk(tree):
                if isinstance(n, ast.Dict):
                    for k, v in zip(n.keys, n.values):
                        if (isinstance(k, ast.Constant)
                                and isinstance(v, ast.Tuple) and v.elts
                                and isinstance(v.elts[0], ast.Constant)
                                and str(v.elts[0].value).startswith(
                                    "native_ui.screens.")):
                            reg[k.value] = v.elts[0].value
                if (isinstance(n, ast.Tuple) and len(n.elts) >= 2
                        and all(isinstance(e, ast.Constant)
                                for e in n.elts[:2])
                        and str(n.elts[1].value).startswith(
                            "native_ui.screens.")):
                    reg[n.elts[0].value] = n.elts[1].value
                    depth.add(n.elts[0].value)
        return reg, depth

    def test_every_screen_module_registered_or_helper(self):
        reg, _depth = self._registered()
        registered_mods = {m.rsplit(".", 1)[1] for m in reg.values()}
        files = {os.path.basename(f)[:-3]
                 for f in glob.glob(os.path.join(
                     ROOT, "native_ui/screens/*.py"))} - {"__init__"}
        self.assertEqual(files - registered_mods, SCREEN_HELPERS,
                         "unregistered screen module(s) or stale "
                         "helper entry")
        self.assertEqual(registered_mods - files, set(),
                         "registered module with no file")

    def test_every_registered_screen_reachable(self):
        reg, depth = self._registered()
        called = set()
        for f in glob.glob(os.path.join(ROOT, "native_ui/**/*.py"),
                           recursive=True):
            with open(f, errors="ignore") as fh:
                called |= set(re.findall(
                    r'show_screen\(\s*["\']([a-z_]+)["\']', fh.read()))
        # Names MainWindow.show_screen redirects are reachable only if the
        # landing screen still has the page. v0.26.95 dropped this one and
        # the menu entry quietly opened Player Analytics instead.
        with open(os.path.join(ROOT, "native_ui/main_window.py")) as fh:
            window = fh.read()
        with open(os.path.join(ROOT, "native_ui/screens/analytics.py")) as fh:
            analytics = fh.read()
        if 'if name == "team_analytics":' in window \
                and "def show_team_page(self):" in analytics:
            called.add("team_analytics")
        unreachable = set(reg) - called - depth
        self.assertEqual(unreachable, set(),
                         f"registered but unreachable: {unreachable}")


class TestCiRunsGuards(unittest.TestCase):
    def test_workflow_runs_guard_suites(self):
        with open(os.path.join(
                ROOT, ".github/workflows/build-native.yml")) as fh:
            wf = fh.read()
        for suite in ("tests/test_r18_bundle_hygiene.py",
                      "tests/test_fresh_audit2_guards.py",
                      "tests/test_struct3_laneD_ui.py",
                      "tests/test_struct3_laneD_architecture.py"):
            self.assertIn(suite, wf,
                          f"CI does not run {suite} (evidence "
                          "substitution: guard exists, never executes)")


if __name__ == "__main__":
    unittest.main()
