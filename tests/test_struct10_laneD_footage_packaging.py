"""Structural pass10 lane D: automated footage + beta30 prep guards.

Prereg qa_struct10_laneD/PREREG.md frozen before capture (incl.
Chris-challenge old-vs-new table: good-enough must not widen
frozen bands after fails; Caleb authorization). Footage captured
real-cursor Xvfb/Qt xcb on snapshot copy; evidence is
qa_struct10_laneD/footage_pass10.mp4 + stills + REPORT.md.
These guards pin honesty markers and packaging checks; they do
NOT re-run footage and are not by themselves a footage PASS.
No version bump / zip in this lane (integration owns beta30
0.26.68 -> 0.26.69).

Run: python -m unittest tests.test_struct10_laneD_footage_packaging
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
    path = os.path.join(ROOT, "qa_struct10_laneD",
                        "packaging_manifest.py")
    spec = importlib.util.spec_from_file_location("pd_manifest10", path)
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


class TestPreregAndReportHonesty(unittest.TestCase):
    def test_prereg_predates_and_freezes_criteria(self):
        prereg = _read("qa_struct10_laneD/PREREG.md")
        for marker in ("frozen before capture", "real cursor",
                       "xcb", "Watch reachable", "freeze >= 1",
                       "Ledger reconcile", "Modal truth",
                       "Chris challenge", "Widened?",
                       "Get rid of the human requirements",
                       "Closure == allowlist"):
            self.assertIn(marker, prereg,
                          f"PREREG.md missing {marker!r}")

    def test_report_names_pass_and_defects(self):
        report = _read("qa_struct10_laneD/REPORT.md")
        for marker in ("Watch reachable: PASS",
                       "No freeze >= 1s: PASS, borderline named",
                       "0.93 s", "Ledger reconcile: PASS",
                       "Modal truth: PASS",
                       "stale by 9 game-seconds",
                       "[PP BUF 5", "not observed",
                       "does NOT prove legibility",
                       "MANIFEST_OK", "closure == allowlist: True",
                       "0.26.68 -> **0.26.69**",
                       "No push/upload"):
            self.assertIn(marker, report,
                          f"REPORT.md missing {marker!r}")

    def test_footage_artifacts_present(self):
        for rel in ("qa_struct10_laneD/footage_pass10.mp4",
                    "qa_struct10_laneD/shot8.png",
                    "qa_struct10_laneD/shot12.png"):
            self.assertTrue(os.path.getsize(os.path.join(ROOT, rel)) > 0,
                            f"footage artifact {rel} missing/empty")


class TestBeta30PackagingPrep(unittest.TestCase):
    def test_all_four_version_sources_agree(self):
        v = _manifest_mod().versions()
        _assert_version_sources_agree(self, v)
        self.assertFalse(v["spec version literal (non-comment)"])
        self.assertTrue(v["spec datas VERSION"])
        self.assertEqual(sorted(v["spec quarantined"]),
                         ["GAME_VIEWER", "scroll_manager",
                          "settings_window"])

    def test_closure_equals_allowlist_and_exclusions(self):
        mod = _manifest_mod()
        files = mod.census()
        self.assertEqual(files, mod.allowlist_closure(),
                         "manifest closure != allowlist")
        bad = [f for f in files if f.startswith(
            ("telemetry/", "saves/", "logs/", ".git/", "archive/"))
            or ("/" in f and f.split("/")[0].startswith("qa_"))
            or f.endswith((".log", ".hm", ".zip"))]
        self.assertEqual(bad, [],
                         f"runtime/dev files in manifest {bad}")
        for rel in mod.REQUIRED:
            self.assertIn(rel, files, f"required {rel} not in manifest")

    def test_manifest_script_refuses_zip(self):
        src = _read("qa_struct10_laneD/packaging_manifest.py")
        self.assertIn("REFUSED: pass10 lane D is dry-run only", src)


class TestPriorUIFixMarkersStillPresent(unittest.TestCase):
    def test_watch_and_nav_markers(self):
        watch = _read("native_ui/screens/watch.py")
        self.assertIn("head.setWordWrap(True)", watch)
        self.assertIn("{_chip(a, ca)} <b>{s['away']}</b> @ "
                      "{_chip(h, ch)}", watch)
        main = _read("native_ui/main_window.py")
        self.assertIn("width: 26px", main)
        self.assertIn("incl. Watch Live", main)

    def test_ci_runs_struct10_laneD_suite(self):
        wf = _read(".github/workflows/build-native.yml")
        self.assertIn(
            "tests/test_struct10_laneD_footage_packaging.py", wf,
            "CI does not run struct10 lane D guards "
            "(evidence substitution)")


if __name__ == "__main__":
    unittest.main()
