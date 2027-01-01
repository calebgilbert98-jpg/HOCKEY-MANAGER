# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Item 10 delete-debt guards (2026-12-29).

Native Qt is the sole UI. These guards keep the debt deleted:
1. Legacy Tk cluster stays quarantined in archive/legacy_tk_2026-12-29/
   (not back in the repo root, not in the native closure).
2. GameManager's multiplayer handlers live in game_manager_mp
   (MultiplayerMixin) and GameManager still exposes all of them.
3. No silent except-pass in the extracted modules (MP + captaincy)
   or in game_manager.py itself; no duplicate module-level
   function definitions in game_manager.py.
4. _mp_is_goalie is a working staticmethod (the port had lost the
   decorator; every MP set_lines/set_captaincy raised TypeError).
5. game_manager.py size ratchet: extraction must not creep back.
   (Crept to 18,707 by 2026-12-31; fixed by extracting the 13-method
   captaincy cluster to game_manager_captaincy, NOT by loosening
   the 18,500 ratchet.)

Run: python -m pytest tests/test_item10_delete_debt.py
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

QUARANTINED = [
    "main", "windows", "GAME_VIEWER", "settings_window",
    "staff_management_window", "trade_deadline_center",
    "ui_components", "analytics_hub", "new_game_setup",
    "checkpoint_manager", "player_agency", "development_uncertainty",
]
ARCHIVE = os.path.join(ROOT, "archive", "legacy_tk_2026-12-29")


def _except_pass_count(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    # Silent in any dress: pass, `...`, or only a docstring.
    return sum(
        1 for n in ast.walk(tree)
        if isinstance(n, ast.ExceptHandler)
        and all(isinstance(s, ast.Pass)
                or (isinstance(s, ast.Expr)
                    and isinstance(s.value, ast.Constant))
                for s in n.body))


class TestQuarantine(unittest.TestCase):
    def test_legacy_tk_not_in_root(self):
        for mod in QUARANTINED:
            self.assertFalse(
                os.path.exists(os.path.join(ROOT, mod + ".py")),
                f"{mod}.py back in repo root; native is sole UI")
            self.assertTrue(
                os.path.exists(os.path.join(ARCHIVE, mod + ".py")),
                f"{mod}.py missing from quarantine archive")

    def test_no_shipping_module_imports_quarantined(self):
        banned = set(QUARANTINED)
        tree_dirs = [os.path.join(ROOT, d) for d in
                     ("native_ui", "multiplayer", "season_goals")]
        walk = [(ROOT, [], os.listdir(ROOT))]
        for d in tree_dirs:
            walk += list(os.walk(d))
        for dirpath, _dirs, files in walk:
            for f in files:
                if f.startswith("qa_") or f.startswith("test_"):
                    continue
                # Not shipped and can't run; waits on a yes to delete it.
                if f == "validate_scoring_season.py":
                    continue
                if not f.endswith(".py"):
                    continue
                tree = ast.parse(open(os.path.join(dirpath, f),
                                      encoding="utf-8").read())
                for n in ast.walk(tree):
                    names = []
                    if isinstance(n, ast.Import):
                        names = [a.name.split(".")[0] for a in n.names]
                    elif isinstance(n, ast.ImportFrom) and n.module:
                        names = [n.module.split(".")[0]]
                    hit = banned & set(names)
                    self.assertEqual(
                        hit, set(),
                        f"{f} imports quarantined {sorted(hit)}")


class TestGameManagerSplit(unittest.TestCase):
    def test_mp_handlers_on_game_manager(self):
        from game_manager import GameManager
        from game_manager_mp import MultiplayerMixin
        self.assertTrue(issubclass(GameManager, MultiplayerMixin))
        mp = [m for m in dir(GameManager) if m.startswith("_mp_")]
        # 92 extracted + _mp_is_claimed ported from legacy GUI.
        self.assertGreaterEqual(len(mp), 93)

    def test_mp_is_goalie_static(self):
        from game_manager import GameManager
        from types import SimpleNamespace
        gm = GameManager.__new__(GameManager)
        goalie = SimpleNamespace(primary_position="G")
        skater = SimpleNamespace(primary_position="C")
        self.assertTrue(gm._mp_is_goalie(goalie))
        self.assertFalse(gm._mp_is_goalie(skater))
        self.assertFalse(gm._mp_is_claimed(
            SimpleNamespace(is_user_team=False)))
        self.assertTrue(gm._mp_is_claimed(
            SimpleNamespace(is_user_team=False, is_human_managed=True)))

    def test_no_except_pass_in_extracted_module(self):
        # PD-30 (2026-12-31): inbox extract + silent-except sweep of
        # bulk_event_model/media_system/main_window/lines/inbox screen.
        # Tranche 2 (2026-12-31): fantasy_draft core + extracted
        # fantasy_draft_view swept (56 sites -> debug_print).
        for mod in ("game_manager_mp.py", "multiplayer/host_contracts.py",
                    "multiplayer/host_drafts.py",
                    "multiplayer/host_roster.py",
                    "multiplayer/host_staff.py",
                    "multiplayer/host_trades.py",
                    "game_manager_captaincy.py",
                    "game_manager_inbox.py", "game_manager.py",
                    "bulk_event_model.py", "media_system.py",
                    "fantasy_draft.py", "fantasy_draft_view.py",
                    "save_load_view.py",
                    "native_ui/main_window.py",
                    "native_ui/screens/lines.py",
                    "native_ui/screens/inbox.py"):
            self.assertEqual(
                _except_pass_count(os.path.join(ROOT, mod)), 0, mod)

    def test_inbox_handlers_on_game_manager(self):
        from game_manager import GameManager
        from game_manager_inbox import InboxMixin
        self.assertTrue(issubclass(GameManager, InboxMixin))
        for name in ("_inbox_identity", "_inbox_copies",
                     "_sync_inbox_copies", "retire_inbox_duplicates",
                     "_claim_inbox_card", "_career_apply_press_answers",
                     "_presser_route_mp", "_answer_bundle_presser",
                     "_sync_presser_copies", "_skip_bundle_presser",
                     "_auto_answer_index", "_auto_bundle_presser",
                     "_auto_postmatch_presser",
                     "_answer_bundle_team_talk",
                     "_sync_bundle_choice_copies",
                     "_answer_bundle_instruction",
                     "_answer_postmatch_presser"):
            self.assertTrue(callable(getattr(GameManager, name)), name)
        # staticmethods kept their decorator in the verbatim move
        self.assertIsInstance(
            InboxMixin.__dict__["_inbox_identity"], staticmethod)
        self.assertIsInstance(
            InboxMixin.__dict__["_auto_answer_index"], staticmethod)

    def test_no_shadowed_duplicate_defs_pd30(self):
        # PD-30 removed 14 shadowed first definitions (dead code: the
        # second def always won). Property/setter pairs and the
        # aliased contract_loyalty wrapper are deliberate, named here.
        allowed = {
            # draft_paused property/setter pair; moved with the view
            # to fantasy_draft_view.py in tranche 2.
            ("fantasy_draft_view.py", "FantasyDraftView",
             "draft_paused"),
            ("game_classes.py", "PlayerStats", "penalty_minutes"),
            ("game_classes.py", "Player", "salary"),
            ("game_manager.py", "GameManager", "free_agents"),
            ("reputation_system.py", None, "contract_loyalty"),
            ("save_load_system.py", "GameSaveManager",
             "save_directory"),
        }
        # Tranche 2 census (2026-12-31): the six allowed pairs above
        # are the ONLY duplicate defs in shipped code, so the guard
        # now covers every root/native_ui/multiplayer module instead
        # of the original 11-file list (parse cost ~3s).
        import glob
        files = sorted(
            os.path.relpath(p, ROOT)
            for pat in ("*.py", "native_ui/**/*.py",
                        "multiplayer/**/*.py")
            for p in glob.glob(os.path.join(ROOT, pat),
                               recursive=True)
            if "__pycache__" not in p)
        offenders = []
        for rel in files:
            tree = ast.parse(open(os.path.join(ROOT, rel),
                                  encoding="utf-8").read())
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Module, ast.ClassDef)):
                    continue
                scope = getattr(node, "name", None)
                seen = set()
                for ch in node.body:
                    if isinstance(ch, ast.FunctionDef):
                        if ch.name in seen and \
                                (rel, scope, ch.name) not in allowed:
                            offenders.append((rel, scope, ch.name))
                        seen.add(ch.name)
        self.assertEqual(offenders, [],
                         f"shadowed duplicate defs: {offenders}")

    def test_captaincy_handlers_on_game_manager(self):
        from game_manager import GameManager
        from game_manager_captaincy import CaptaincyMixin
        self.assertTrue(issubclass(GameManager, CaptaincyMixin))
        for name in ("_assign_captaincy", "get_captaincy_deadline_info",
                     "_ensure_captaincy", "_cap_letter_is_goalie",
                     "_captaincy_needs_choice",
                     "_captaincy_mandatory_window_open",
                     "_validate_captaincy_pick",
                     "_captaincy_season_started",
                     "_persist_captaincy_pick",
                     "_opening_night_captaincy_check",
                     "_require_captaincy_choice",
                     "_claim_user_team_captaincy",
                     "_captaincy_blocker_suppressed"):
            self.assertTrue(callable(getattr(GameManager, name)), name)

    def test_fantasy_view_extracted_and_reexported(self):
        # Tranche 2: FantasyDraftView lives in fantasy_draft_view;
        # fantasy_draft re-exports it lazily (legacy Tk main does
        # `from fantasy_draft import FantasyDraftView`), and merely
        # importing the core must not import the view/Tk surface.
        import subprocess
        code = (
            "import sys; import fantasy_draft as fd;"
            "assert 'fantasy_draft_view' not in sys.modules, "
            "'core import pulled in the Tk view';"
            "from fantasy_draft import FantasyDraftView;"
            "import fantasy_draft_view as fv;"
            "assert FantasyDraftView is fv.FantasyDraftView;"
            "assert fd._browser_pick is fv._browser_pick;"
            "assert fd._browser_return_nav is fv._browser_return_nav;"
            "print('ok')")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                             capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        with open(os.path.join(ROOT, "fantasy_draft.py"),
                  encoding="utf-8") as fh:
            lines = sum(1 for _ in fh)
        # Was 7,126 before the view extract; ratchet at 2,200.
        self.assertLessEqual(lines, 2_200,
                             f"fantasy_draft.py crept back to {lines}")

    def test_save_load_view_extracted_and_reexported(self):
        # Tranche 3: SaveLoadView/SaveLoadWindow live in
        # save_load_view; save_load_system re-exports them lazily
        # (legacy Tk main does `from save_load_system import
        # SaveLoadView`), and merely importing the core must not
        # import the view/Tk surface. Run Tk/CTk-blocked, exactly
        # like the native bundle: core imports, SAVE_UI_AVAILABLE
        # is False, constructing the view raises visibly.
        import subprocess
        code = (
            "import sys\n"
            "class Blocker:\n"
            "    def find_spec(self, name, path=None, target=None):\n"
            "        if name.split('.')[0] in ('tkinter',"
            "'customtkinter'):\n"
            "            raise ImportError('blocked ' + name)\n"
            "        return None\n"
            "sys.meta_path.insert(0, Blocker())\n"
            "import save_load_system as s\n"
            "assert 'save_load_view' not in sys.modules, "
            "'core import pulled in the Tk view'\n"
            "assert s.GameSaveManager is not None\n"
            "assert s.SAVE_UI_AVAILABLE is False, "
            "s._SAVE_UI_IMPORT_ERROR\n"
            "from save_load_system import SaveLoadView, "
            "SaveLoadWindow\n"
            "import save_load_view as sv\n"
            "assert SaveLoadView is sv.SaveLoadView\n"
            "assert SaveLoadWindow is sv.SaveLoadWindow\n"
            "try:\n"
            "    SaveLoadView(None)\n"
            "    raise SystemExit('NO-RAISE')\n"
            "except RuntimeError:\n"
            "    pass\n"
            "print('ok')\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                             capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        with open(os.path.join(ROOT, "save_load_system.py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        # Core is Tk-free: no tkinter/customtkinter import lines
        # (the tranche comment naming them is fine).
        for line in src.splitlines():
            stripped = line.strip()
            self.assertFalse(
                stripped.startswith(("import tkinter",
                                     "from tkinter",
                                     "import customtkinter",
                                     "from customtkinter")), line)
        # Was 7,425 before the view extract; ratchet at 6,200.
        lines = src.count("\n")
        self.assertLessEqual(lines, 6_200,
                             f"save_load_system.py crept back to "
                             f"{lines}")

    def test_no_duplicate_module_functions(self):
        tree = ast.parse(open(os.path.join(ROOT, "game_manager.py"),
                              encoding="utf-8").read())
        names = [n.name for n in tree.body
                 if isinstance(n, ast.FunctionDef)]
        dupes = sorted({n for n in names if names.count(n) > 1})
        self.assertEqual(dupes, [], f"duplicate defs: {dupes}")

    def test_game_manager_size_ratchet(self):
        with open(os.path.join(ROOT, "game_manager.py"),
                  encoding="utf-8") as fh:
            lines = sum(1 for _ in fh)
        # Was 21,398 before Item 10 extract; ratchet at 18,500. When a
        # file nears its limit, move a cluster of methods to a module of
        # its own (as captaincy and the inbox were). Raising a limit
        # takes a named yes from Caleb or Chris, old and new number.
        self.assertLessEqual(lines, 18_500,
                             f"game_manager.py crept back to {lines} lines")


if __name__ == "__main__":
    unittest.main()
