"""Structural pass11 lane D: footage defect fixes + beta31 prep.

Prereg qa_struct11_laneD/PREREG.md frozen before capture.
Defects (pass10 footage): (1) Box Score header clock stale 9
game-seconds vs scorebug, (2) scorebug PP pill clipped
"[PP BUF 5", (3) duplicated career-gen progress modal+page bar.
Fixes in native_ui/ only. Footage evidence is
qa_struct11_laneD/footage_pass11.mp4 + stills + REPORT.md;
these guards pin mechanisms/honesty/packaging, they do NOT
re-run footage and are not by themselves a footage PASS.
No bump/zip here (integration owns beta31 0.26.69 -> 0.26.70).
"""
import importlib.util
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), errors="ignore") as fh:
        return fh.read()


def _manifest_mod():
    path = os.path.join(ROOT, "qa_struct11_laneD",
                        "packaging_manifest.py")
    spec = importlib.util.spec_from_file_location("pd_manifest11", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _assert_version_sources_agree(tc, v):
    """All shipped version sources agree with VERSION.

    CHANGELOG may carry [Unreleased] section(s) above the latest
    release (post-release work not yet cut); the first *released*
    heading must equal VERSION. Forcing the top heading to equal
    VERSION would mislabel unreleased work as the shipped release
    (2026-12-29: three Unreleased batches above [0.26.78]).
    installer.iss + version_info.txt are version sources too and
    were previously unguarded (version_info FixedFileInfo lagged
    its own FileVersion string by one patch)."""
    core = [v["VERSION"], v["native_ui/VERSION"],
            v["installer.nsi APP_VERSION"]]
    tc.assertEqual(len(set(core)), 1, f"version drift reopened: {v}")
    headings = re.findall(r"^## \[([^\]]+)\]",
                          _read("CHANGELOG.md"), re.M)
    released = [h for h in headings if h != "Unreleased"]
    tc.assertTrue(released, "CHANGELOG has no released heading")
    tc.assertEqual(released[0], v["VERSION"],
                   f"CHANGELOG latest release {released[0]} != "
                   f"VERSION {v['VERSION']} (headings={headings[:4]})")
    tc.assertTrue(all(h == "Unreleased"
                      for h in headings[:headings.index(released[0])]),
                  f"non-Unreleased heading above latest release: "
                  f"{headings[:4]}")
    iss = re.search(r'#define AppVersion "([^"]+)"',
                    _read("packaging/installer.iss"))
    tc.assertIsNotNone(iss, "packaging/installer.iss AppVersion missing")
    tc.assertEqual(iss.group(1), v["VERSION"],
                   "packaging/installer.iss AppVersion drift")
    vi = _read("packaging/version_info.txt")
    strings = re.findall(
        r"StringStruct\('(?:File|Product)Version', '([^']+)'\)", vi)
    tc.assertTrue(strings, "version_info.txt version strings missing")
    tc.assertEqual(set(strings), {v["VERSION"]},
                   "packaging/version_info.txt string version drift")
    tuples = re.findall(r"(?:filevers|prodvers)=\((\d+), (\d+), "
                        r"(\d+), (\d+)\)", vi)
    tc.assertEqual(len(tuples), 2,
                   "version_info.txt FixedFileInfo tuples missing")
    tc.assertEqual({".".join(t[:3]) for t in tuples}, {v["VERSION"]},
                   "packaging/version_info.txt FixedFileInfo drift")


class TestPreregReportHonesty(unittest.TestCase):
    def test_prereg_frozen_criteria(self):
        prereg = _read("qa_struct11_laneD/PREREG.md")
        for marker in ("frozen before capture", "Real cursor", "xcb",
                       "Watch reachable", "freeze >= 1",
                       "Boxscore clock == scorebug",
                       "PP indicator fully readable",
                       "Single progress surface", "Modal truth",
                       "Closure == allowlist", "0.26.69 -> 0.26.70"):
            self.assertIn(marker, prereg, f"PREREG missing {marker!r}")

    def test_report_names_results_and_defects(self):
        report = _read("qa_struct11_laneD/REPORT.md")
        for marker in ("Watch reachable: PASS",
                       "No freeze >= 1s: PASS",
                       "Boxscore clock == scorebug: PASS",
                       "Single progress surface: PASS",
                       "PP indicator", "not observed",
                       "does NOT prove\nlegibility",
                       "MANIFEST_OK", "closure == allowlist:\nTrue",
                       "0.26.69 -> **0.26.70**", "No push/upload"):
            self.assertIn(marker, report, f"REPORT missing {marker!r}")

    def test_footage_artifacts_present(self):
        for rel in ("qa_struct11_laneD/footage_pass11.mp4",
                    "qa_struct11_laneD/shot_gen.png",
                    "qa_struct11_laneD/shot_box.png"):
            self.assertTrue(os.path.getsize(os.path.join(ROOT, rel)) > 0,
                            f"artifact {rel} missing/empty")


class TestDefectFixMechanisms(unittest.TestCase):
    def test_box_head_sync_wired_into_scorebug_render(self):
        watch = _read("native_ui/screens/watch.py")
        self.assertIn("self._update_box_head()", watch)
        self.assertIn("def _update_box_head(self):", watch)
        self.assertIn("self._box_head = head", watch)

    def test_scorebug_wraps_instead_of_clipping_pp(self):
        watch = _read("native_ui/screens/watch.py")
        i = watch.index("self._scorebug = QLabel")
        block = watch[i:i + 700]
        self.assertIn("self._scorebug.setWordWrap(True)", block)
        self.assertIn("self._scorebug.setMinimumWidth(0)", block)

    def test_single_progress_surface_no_modal_dialog(self):
        setup = _read("native_ui/screens/setup.py")
        self.assertNotIn("QProgressDialog(", setup,
                         "modal progress dialog reintroduced "
                         "(duplicated progress surface)")
        self.assertIn("self._cancel_btn", setup)
        self.assertIn("show_cancel=False", setup)

    def test_box_head_clock_behaviour(self):
        try:
            import PySide6  # noqa: F401
        except Exception:
            self.skipTest("PySide6 unavailable")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from native_ui.screens import watch as wm

        class FakeLabel:
            def __init__(self):
                self._t = ""
            def setText(self, t):
                self._t = t
            def text(self):
                return self._t

        scr = wm.WatchScreen.__new__(wm.WatchScreen)
        scr._score = {"home": 2, "away": 1}
        scr._finished = False
        scr._period = 2
        scr._clock = 754  # 12:34
        scr._box_head = FakeLabel()
        scr._box_head_text = ""
        with wm._watch_lock:
            old = (wm._watch["away_abbr"], wm._watch["home_abbr"])
            wm._watch["away_abbr"], wm._watch["home_abbr"] = "BOS", "BUF"
        try:
            scr._update_box_head()
            self.assertIn("BOS 1", scr._box_head.text())
            self.assertIn("P2 12:34", scr._box_head.text())
            # clock advances -> header follows same tick, no 2s lag
            scr._clock = 745
            scr._update_box_head()
            self.assertIn("P2 12:25", scr._box_head.text())
        finally:
            with wm._watch_lock:
                wm._watch["away_abbr"], wm._watch["home_abbr"] = old

    def test_overlay_cancel_and_shim_behaviour(self):
        try:
            from PySide6.QtWidgets import QApplication
        except Exception:
            self.skipTest("PySide6 unavailable")
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        from native_ui.screens import setup as sm
        ov = sm.CareerProgressOverlay()
        ov.start()
        self.assertTrue(ov.isVisible())
        self.assertFalse(ov.cancelled)
        sm._install_overlay(ov)
        shim = sm._QtDatabaseGenerationProgress()
        shim.update(50, "Team 32 of 64", "")  # no raise pre-cancel
        ov._on_cancel()
        self.assertTrue(ov.cancelled)
        with self.assertRaises(RuntimeError):
            shim.update(51, "Team 33 of 64", "")
        sm._install_overlay(None)
        ov.stop()
        # load path: no dead cancel button
        ov.start("Loading your career…", show_cancel=False)
        self.assertFalse(ov._cancel_btn.isVisible())
        ov.stop()


class TestBeta31PackagingPrep(unittest.TestCase):
    def test_versions_agree_pre_bump(self):
        v = _manifest_mod().versions()
        _assert_version_sources_agree(self, v)
        self.assertFalse(v["spec version literal (non-comment)"])
        self.assertTrue(v["spec datas VERSION"])

    def test_closure_equals_allowlist_and_exclusions(self):
        mod = _manifest_mod()
        files = mod.census()
        self.assertEqual(files, mod.allowlist_closure())
        bad = [f for f in files if f.startswith(
            ("telemetry/", "saves/", "logs/", ".git/", "archive/"))
            or ("/" in f and f.split("/")[0].startswith("qa_"))
            or f.endswith((".log", ".hm", ".zip"))]
        self.assertEqual(bad, [], f"runtime/dev files {bad}")
        for rel in mod.REQUIRED:
            self.assertIn(rel, files)

    def test_manifest_refuses_zip_and_bump_spec(self):
        src = _read("qa_struct11_laneD/packaging_manifest.py")
        self.assertIn("REFUSED: pass11 lane D is dry-run only", src)
        self.assertIn("0.26.69 -> 0.26.70", src)
        self.assertIn("[0.26.70]", src)

    def test_ci_runs_struct11_laneD_suite_once(self):
        wf = _read(".github/workflows/build-native.yml")
        self.assertEqual(
            wf.count("tests/test_struct11_laneD_footage_packaging.py"),
            1, "CI step missing or duplicated")


if __name__ == "__main__":
    unittest.main()
