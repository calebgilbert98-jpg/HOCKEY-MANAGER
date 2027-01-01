"""Structural pass 3 lane D: beta22 footage-defect guards (UI).

Caleb's rule: no fix claimed without a permanent guard in tests/ (CI).
Each test names the footage defect it locks:

1. Modal trap -- Daily Results stacked over the sim-progress modal;
   dismissing it left progress eating clicks / Escape per layer.
2. Load Selected dead / no feedback (setup Load tab).
3. Captaincy default was the goalie; Set rejected its own default;
   C/A cards stale behind the success modal.
4. Goalie token half-clipped at the net.
5. BIG SAVE banner credited the shooter.
6. Watch clock label lied (6.0 claimed, 5.0 base, ~4.3 effective).

Qt tests run offscreen; they skip only when PySide6 is absent (CI
installs it from the lockfile, so a skip there is a failure signal
in the job log, not silent green -- see the architecture test).
Run: python -m unittest tests.test_struct3_laneD_ui
"""
import os
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("PUCK_DYNASTY_NO_MODAL", None)

try:
    from PySide6.QtWidgets import QApplication, QDialog, QPushButton
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    _QT = True
except Exception:  # pragma: no cover - CI has PySide6
    _QT = False

_app = None


def _ensure_app():
    global _app
    if _app is None:
        _app = QApplication.instance() or QApplication([])
    return _app


@unittest.skipUnless(_QT, "PySide6 absent")
class TestModalTrap(unittest.TestCase):
    def setUp(self):
        _ensure_app()

    def test_daily_results_close_label_and_escape(self):
        from native_ui.dialogs.daily_results import DailyResultsDialog
        dlg = DailyResultsDialog(SimpleNamespace(game_manager=None))
        labels = [b.text() for b in dlg.findChildren(QPushButton)]
        # Never "Continue": that is the hub advance action's name.
        self.assertEqual(labels, ["Close"])
        seen = {}

        def act():
            seen["visible"] = dlg.isVisible()
            QTest.keyClick(dlg, Qt.Key_Escape)

        QTimer.singleShot(30, act)
        result = dlg.exec()
        self.assertTrue(seen["visible"])
        self.assertEqual(result, QDialog.Rejected)

    def test_nested_modal_suspends_progress(self):
        """One modal at a time: exec'ing a dialog hides the visible
        sim-progress modal for its lifetime and restores it after."""
        from native_ui.dialogs import modal
        from native_ui.dialogs.sim_progress import SimProgressDialog
        progress = SimProgressDialog(None, title="Simulating day...")
        progress.show()
        _ensure_app().processEvents()
        self.assertTrue(progress.isVisible())
        inner = QDialog()
        inner.setWindowTitle("Daily Results")
        state = {}

        def act():
            state["progress_visible_during"] = progress.isVisible()
            inner.accept()

        QTimer.singleShot(30, act)
        modal.exec_dialog(inner, "daily_results")
        self.assertFalse(state["progress_visible_during"])
        # Worker still running (_closed False): progress restored.
        self.assertTrue(progress.isVisible())
        progress.close()

    def test_post_advance_queues_while_worker_in_flight(self):
        """Daily Results must not exec over the progress modal: while
        the continue worker runs it queues; flush shows it once."""
        from native_ui.main_window import MainWindow
        win = MainWindow.__new__(MainWindow)
        win._continue_worker_in_flight = True
        win._pending_daily_results = False
        shown = []
        win._show_daily_results = lambda: shown.append(1)
        win._notify_post_advance()
        self.assertEqual(shown, [])
        self.assertTrue(win._pending_daily_results)
        win._flush_pending_daily_results()
        self.assertEqual(shown, [1])
        win._flush_pending_daily_results()  # idempotent
        self.assertEqual(shown, [1])
        # No worker in flight: immediate, as before.
        win._continue_worker_in_flight = False
        win._notify_post_advance()
        self.assertEqual(shown, [1, 1])


@unittest.skipUnless(_QT, "PySide6 absent")
class TestLoadSelected(unittest.TestCase):
    def setUp(self):
        _ensure_app()

    def _screen(self, rows, load_result=True):
        from native_ui.screens.setup import SetupScreen
        scr = SetupScreen.__new__(SetupScreen)
        from PySide6.QtWidgets import QListWidget, QLabel
        scr._save_list = QListWidget()
        scr._save_rows = rows
        scr._load_status = QLabel("")
        scr._load_btn = QPushButton("Load Selected")
        scr._delete_save_btn = QPushButton("Delete Selected")
        scr._progress = SimpleNamespace(
            start=lambda *a: None, set_progress=lambda *a: None,
            stop=lambda: None)
        scr.game = SimpleNamespace()
        scr.main_window = SimpleNamespace(
            refresh=lambda: None, show_screen=lambda name: None)
        scr._stop_mp = lambda: None
        for r in rows:
            scr._save_list.addItem(r.get("label") or r["filename"])
        return scr

    def test_preselect_and_buttons_live(self):
        scr = self._screen([{"filename": "a.hm"}, {"filename": "b.hm"}])
        scr._save_list.setCurrentRow(0)
        scr._sync_load_buttons()
        self.assertTrue(scr._load_btn.isEnabled())
        self.assertIs(scr._selected_save_row(), scr._save_rows[0])
        # Explicit row (double-click) wins over currentRow.
        self.assertIs(scr._selected_save_row(1), scr._save_rows[1])

    def test_no_selection_gives_feedback_not_silence(self):
        scr = self._screen([])
        from native_ui.dialogs import modal
        orig = modal.information
        modal.information = lambda *a, **k: None
        try:
            scr._load_selected_save()
        finally:
            modal.information = orig
        self.assertIn("Select a save", scr._load_status.text())

    def test_exception_in_handler_is_visible(self):
        scr = self._screen([{"filename": "a.hm"}])
        scr._save_list.setCurrentRow(0)

        def boom(row=None):
            raise RuntimeError("disk on fire")

        scr._load_selected_save_inner = boom
        from native_ui.dialogs import modal
        orig = modal.warning
        modal.warning = lambda *a, **k: None
        try:
            scr._load_selected_save()  # must not raise / vanish
        finally:
            modal.warning = orig
        # The player is told it failed, in words that help him.
        self.assertIn("Couldn't load", scr._load_status.text())

    def test_confirm_names_real_file_not_label(self):
        name = self._screen([])._save_display_name(
            {"filename": "beta22footage.hm",
             "label": "Continue snapshot (auto, before last sim)"})
        self.assertTrue(name.startswith("beta22footage.hm"), name)


@unittest.skipUnless(_QT, "PySide6 absent")
class TestCaptains(unittest.TestCase):
    def setUp(self):
        _ensure_app()

    def test_goalie_never_default_or_candidate(self):
        from native_ui.screens.captains import CaptainsScreen

        def player(name, pos, leadership):
            return SimpleNamespace(
                full_name=name, primary_position=pos,
                leadership=leadership, captaincy="",
                overall_rating=lambda: 80)

        # Goalie has the highest leadership: beta22 prefilled him as
        # Alternate and the validator rejected the untouched screen.
        roster = [player("Goalie Guy", "G", 99),
                  player("Alpha", "C", 90), player("Bravo", "LW", 85),
                  player("Charlie", "D", 80), player("Delta", "RW", 70)]
        scr = CaptainsScreen.__new__(CaptainsScreen)
        from PySide6.QtWidgets import QComboBox, QLabel, QTableWidget
        # _build_body stores (name, face, meta) per slot (soul-screen
        # cards); the harness must mirror that shape or refresh()
        # cannot unpack it.
        scr._current_slots = {
            k: (QLabel("—"), QLabel(), QLabel())
            for k in ("c", "a1", "a2")}
        scr._combos = {k: QComboBox() for k in ("c", "a1", "a2")}
        # make_table() builds 10 candidate columns in production.
        scr._cand_table = QTableWidget(0, 10)
        scr.game = SimpleNamespace(
            user_team=SimpleNamespace(roster=roster))
        scr.refresh()
        # Cards and picker agree: no letters -> vacant everywhere,
        # never a fake prefill of the top candidates (let alone the
        # goalie, who is not a picker candidate at all).
        self.assertEqual(
            [scr._current_slots[k][0].text() for k in ("c", "a1", "a2")],
            ["Vacant", "Vacant", "Vacant"])
        picks = [scr._combos[k].currentData() for k in ("c", "a1", "a2")]
        self.assertEqual(picks, [None, None, None])
        for combo in scr._combos.values():
            names = [combo.itemData(i).full_name
                     for i in range(combo.count())
                     if combo.itemData(i) is not None]
            self.assertNotIn("Goalie Guy", names)
            self.assertEqual(names,
                             ["Alpha", "Bravo", "Charlie", "Delta"])
        # Picking the top three eligible skaters validates clean
        # (no self-rejection of the screen's own candidates).
        for slot, p in zip(("c", "a1", "a2"), roster[1:4]):
            combo = scr._combos[slot]
            combo.setCurrentIndex(combo.findData(p))
        picks = [scr._combos[k].currentData() for k in ("c", "a1", "a2")]
        self.assertEqual([p.full_name for p in picks],
                         ["Alpha", "Bravo", "Charlie"])
        self.assertIsNone(scr._validate_pick(*picks))

    def test_goalie_holder_is_not_preselected(self):
        from native_ui.screens.captains import CaptainsScreen

        def player(name, pos, leadership, letter=""):
            return SimpleNamespace(
                full_name=name, primary_position=pos,
                leadership=leadership, captaincy=letter,
                overall_rating=lambda: 80)

        roster = [player("Goalie Guy", "G", 99, "A"),
                  player("Alpha", "C", 90, "C"),
                  player("Bravo", "LW", 85),
                  player("Charlie", "D", 80)]
        scr = CaptainsScreen.__new__(CaptainsScreen)
        from PySide6.QtWidgets import QComboBox, QLabel, QTableWidget
        scr._current_slots = {
            k: (QLabel("—"), QLabel(), QLabel())
            for k in ("c", "a1", "a2")}
        scr._combos = {k: QComboBox() for k in ("c", "a1", "a2")}
        # make_table() builds 10 candidate columns in production.
        scr._cand_table = QTableWidget(0, 10)
        scr.game = SimpleNamespace(
            user_team=SimpleNamespace(roster=roster))
        scr.refresh()
        # Valid C holder stays preselected; the goalie's invalid A
        # is not preselected (goalies are not candidates) and the
        # alternate slots stay vacant rather than fake-prefilled.
        picks = [scr._combos[k].currentData() for k in ("c", "a1", "a2")]
        self.assertEqual(
            [p.full_name if p is not None else None for p in picks],
            ["Alpha", None, None])
        for combo in scr._combos.values():
            names = [combo.itemData(i).full_name
                     for i in range(combo.count())
                     if combo.itemData(i) is not None]
            self.assertNotIn("Goalie Guy", names)


class TestBannerActor(unittest.TestCase):
    """Pure: BIG SAVE credits the goalie, never the shooter."""

    def test_save_credits_goalie(self):
        from native_ui.widgets.visualizer_qt import banner_actor
        self.assertEqual(
            banner_actor({"type": "save", "shooter": "Logan Girard",
                          "player": "Logan Girard",
                          "goalie": "Persson"}), "Persson")
        self.assertEqual(
            banner_actor({"type": "big_save",
                          "goaltender": "Persson",
                          "shooter": "Logan Girard"}), "Persson")

    def test_save_without_goalie_credits_nobody(self):
        from native_ui.widgets.visualizer_qt import banner_actor
        self.assertEqual(
            banner_actor({"type": "save",
                          "shooter": "Logan Girard"}), "")

    def test_goal_and_hit_credit_their_actors(self):
        from native_ui.widgets.visualizer_qt import banner_actor
        self.assertEqual(
            banner_actor({"type": "goal", "shooter": "Girard",
                          "goalie": "Persson"}), "Girard")
        self.assertEqual(
            banner_actor({"type": "hit", "hitting_player": "Zadorov",
                          "target_player": "Victim"}), "Zadorov")
        self.assertEqual(
            banner_actor({"type": "hit", "player": "Hit"}), "")


class TestGoalieNetClamp(unittest.TestCase):
    def test_centre_stays_crease_side_in_mouth_lane(self):
        from native_ui.widgets.visualizer_qt import (
            clamp_goalie_out_of_net, NET_BOXES)
        x, _y = clamp_goalie_out_of_net(10.0, 42.5)
        self.assertGreater(x, NET_BOXES[0][2])  # in front of net box
        x, _y = clamp_goalie_out_of_net(190.0, 42.5)
        self.assertLess(x, NET_BOXES[1][0])

    def test_behind_net_play_untouched(self):
        from native_ui.widgets.visualizer_qt import (
            clamp_goalie_out_of_net)
        self.assertEqual(clamp_goalie_out_of_net(9.0, 20.0), (9.0, 20.0))
        self.assertEqual(clamp_goalie_out_of_net(14.0, 42.5),
                         (14.0, 42.5))

    def test_net_boxes_behind_goal_lines(self):
        from native_ui.widgets.visualizer_qt import (
            NET_BOXES, GOAL_LINES_X)
        self.assertLessEqual(NET_BOXES[0][2], GOAL_LINES_X[0])
        self.assertGreaterEqual(NET_BOXES[1][0], GOAL_LINES_X[1])


class TestWatchClockLabel(unittest.TestCase):
    def test_present_rate_single_source(self):
        import re
        with open(os.path.join(
                ROOT, "native_ui/screens/watch.py")) as fh:
            src = fh.read()
        # No lying literal anywhere in the speed UI / pace sync.
        self.assertNotIn("6.0 game-seconds", src)
        self.assertNotIn("5.0 * max(0.1", src)
        self.assertIn("{PRESENT_RATE:.1f} game-seconds", src)
        m = re.search(r"^PRESENT_RATE = ([\d.]+)", src, re.M)
        self.assertIsNotNone(m)
        with open(os.path.join(ROOT, "visualizer_engine.py")) as fh:
            engine = fh.read()
        m2 = re.search(r"^PRESENT_BASE_RATE = ([\d.]+)", engine, re.M)
        self.assertIsNotNone(m2)
        self.assertEqual(float(m.group(1)), float(m2.group(1)))


if __name__ == "__main__":
    unittest.main()
