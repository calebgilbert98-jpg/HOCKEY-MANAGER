"""What the shipped bundle may and may not contain: one copy of the lists
and of the census, shared by the test_struct*_laneD_architecture files.

Update the lists only with a census rerun and a note in the change.
"""
import ast
import importlib.util
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
try:
    import pytest  # noqa: F401
except Exception:
    sys.modules.setdefault("pytest", types.ModuleType("pytest"))

from tests.test_r18_bundle_hygiene import (  # noqa: E402
    _closure, _dynamic_imports, _iter_local_modules, _resolve,
    _spec_allowlist, _static_imports)  # noqa: F401

# Left out of the package: no importer in the bundle, and spec-excluded.
QUARANTINED = {
    "main", "ui_components", "player_faces",
    "player_agency", "development_uncertainty",
    "advanced_stats_analytics", "rink_geometry", "bulk_ai_club",
    "analytics_hub", "new_game_setup", "roster_import_wizard",
    "ehm_roster_importer",
    "windows", "staff_management_window", "trade_deadline_center",
    "player_filters", "player_view_ui", "ui_widgets",
    "GAME_VIEWER", "settings_window", "scroll_manager",
}

# Still shipped although unused, and only through these importers.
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
