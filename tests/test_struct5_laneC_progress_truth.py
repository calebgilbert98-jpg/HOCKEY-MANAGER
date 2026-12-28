"""Structural pass5 laneC: progress-modal truth (trust gate).

Beta24 footage finding: Continue advance ran ~240s with the progress
modal showing 0% the entire time. Root: SimProgressDialog started
determinate at value 0, and the single-day worker (monolithic
simulate_day) never reports a fraction -- so the percent claimed
"no work done" while work was happening. Chris's Muse: modal lying
= human trust fail.

Rule locked here: a percent is shown ONLY for an actual work fraction
a caller reported; otherwise the bar is indeterminate (range 0,0, no
percent text) with an elapsed clock as honest liveness. Status-only
heartbeats (fraction=None) claim no percent. An explicitly reported
0.0 is honest and shows 0%.

Qt tests run offscreen; skip only when PySide6 absent (CI installs it).
Source-census tests run everywhere.
Run: python -m unittest tests.test_struct5_laneC_progress_truth
"""
import os
import re
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("PUCK_DYNASTY_NO_MODAL", None)

try:
    from PySide6.QtWidgets import QApplication, QLabel, QProgressBar
    _QT = True
except Exception:  # pragma: no cover - CI has PySide6
    _QT = False

_app = None


def _ensure_app():
    global _app
    if _app is None:
        _app = QApplication.instance() or QApplication([])
    return _app


def _bar(dlg):
    bars = dlg.findChildren(QProgressBar)
    assert len(bars) == 1, bars
    return bars[0]


@unittest.skipUnless(_QT, "PySide6 absent")
class TestModalTruth(unittest.TestCase):
    def setUp(self):
        _ensure_app()
        from native_ui.dialogs.sim_progress import SimProgressDialog
        self.dlg = SimProgressDialog(None, title="Simulating day...",
                                     status="Simulating day...",
                                     cancelable=True)

    def tearDown(self):
        self.dlg.close()

    def test_starts_indeterminate_no_percent_claimed(self):
        bar = _bar(self.dlg)
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 0))
        self.assertFalse(bar.isTextVisible())

    def test_status_only_heartbeat_claims_no_percent(self):
        self.dlg.update(None, "Still working...")
        bar = _bar(self.dlg)
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 0))
        self.assertFalse(bar.isTextVisible())
        labels = [w.text() for w in self.dlg.findChildren(QLabel)]
        self.assertIn("Still working...", labels)

    def test_reported_fraction_is_the_percent_shown(self):
        self.dlg.update(0.42, "Day 3 of 7")
        bar = _bar(self.dlg)
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 100))
        self.assertEqual(bar.value(), 42)
        self.assertTrue(bar.isTextVisible())
        self.dlg.update(1.0, "Done")
        self.assertEqual(bar.value(), 100)

    def test_explicitly_reported_zero_is_honest_zero(self):
        # 0% is allowed only when a caller actually reports 0 work done.
        self.dlg.update(0.0, "Day 0 of 7")
        bar = _bar(self.dlg)
        self.assertEqual((bar.minimum(), bar.maximum()), (0, 100))
        self.assertEqual(bar.value(), 0)

    def test_fraction_clamped(self):
        self.dlg.update(1.5)
        self.assertEqual(_bar(self.dlg).value(), 100)
        self.dlg.update(-0.5)
        self.assertEqual(_bar(self.dlg).value(), 0)

    def test_elapsed_clock_is_the_liveness_signal(self):
        labels = [w.text() for w in self.dlg.findChildren(QLabel)]
        self.assertTrue(any(t.startswith("Elapsed ") for t in labels),
                        labels)

    def test_run_threaded_silent_worker_never_claims_percent(self):
        """The footage case: worker reports nothing (monolithic
        simulate_day). Dialog must stay indeterminate, then close."""
        from native_ui.dialogs.sim_progress import run_threaded
        release = threading.Event()
        done = []
        dlg = run_threaded(
            None, "Simulating day...",
            lambda cancel, progress: release.wait(10),
            on_done=lambda c, e: done.append((c, e)),
            status="Simulating day...")
        try:
            for _ in range(20):
                QApplication.processEvents()
                time.sleep(0.02)
            bar = _bar(dlg)
            self.assertEqual((bar.minimum(), bar.maximum()), (0, 0),
                             "silent worker caused a percent claim")
            self.assertFalse(bar.isTextVisible())
        finally:
            release.set()
        for _ in range(100):
            QApplication.processEvents()
            if done:
                break
            time.sleep(0.02)
        self.assertEqual(done, [(False, None)])

    def test_run_threaded_reported_fraction_shows(self):
        from native_ui.dialogs.sim_progress import run_threaded
        release = threading.Event()
        done = []

        def worker(cancel, progress):
            progress(0.5, "Day 1 of 2")
            release.wait(10)

        dlg = run_threaded(None, "Advancing 2 days", worker,
                           on_done=lambda c, e: done.append((c, e)))
        try:
            bar = _bar(dlg)
            for _ in range(100):
                QApplication.processEvents()
                if bar.maximum() == 100:
                    break
                time.sleep(0.02)
            self.assertEqual(bar.value(), 50)
        finally:
            release.set()
        for _ in range(100):
            QApplication.processEvents()
            if done:
                break
            time.sleep(0.02)
        self.assertEqual(done, [(False, None)])


class TestProgressSourceCensus(unittest.TestCase):
    """No progress surface may initialise a determinate 0% claim."""

    def _src(self, rel):
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            return f.read()

    def test_sim_progress_starts_indeterminate(self):
        src = self._src("native_ui/dialogs/sim_progress.py")
        init = src.split("class SimProgressDialog")[1].split("def _tick")[0]
        self.assertIn("setRange(0, 0)", init)
        self.assertNotIn("setValue(0)", init)

    def test_setup_overlay_no_invented_stage_percents(self):
        src = self._src("native_ui/screens/setup.py")
        # Stage-weight percents (88/92/99, 94+4x, 95+5x) were invented
        # numbers, not measured work: banned. Engine-reported pct and
        # actual done/total remain.
        for pat in (r"set_progress\(\s*88", r"set_progress\(\s*92",
                    r"set_progress\(\s*\n?\s*99", r"94 \+ int\(4",
                    r"95 \+ int\(5", r"setValue\(95\)"):
            self.assertIsNone(re.search(pat, src), pat)
        self.assertIn("set_progress(None,", src)

    def test_ci_runs_this_suite(self):
        ci = self._src(".github/workflows/build-native.yml")
        self.assertIn("test_struct5_laneC_progress_truth", ci)


if __name__ == "__main__":
    unittest.main()
