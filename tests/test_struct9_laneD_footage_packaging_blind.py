"""Structural pass9 lane D: footage-defect UI fixes + beta29 prep.

Pass8 footage defects (qa_struct8_laneD/REPORT.md) fix-prep, UI
files only, no engine edits, no version bump (integration owns
0.26.67 -> 0.26.68), no beta29 zip claimed, human blind prep only
(neither protocol run). Guards pin: side-panel head wraps (was
"Toronto Maple"/"Florida Panther" clipped), scorebug score sits
by its own team ("TOR 0 @ FLA 0", was "TOR 0 @ 0 FLA"), LEAGUE
dropdown arrow widened + tooltip survives refresh_gating, routine
BIG SAVE banner hold shortened (banner outlived the play), beta29
manifest exclusions/required + four-source version agreement,
TESTER_PACKET pass9 honesty, CI runs this suite.

Run: python -m unittest tests.test_struct9_laneD_footage_packaging_blind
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
    path = os.path.join(ROOT, "qa_struct9_laneD",
                        "packaging_manifest.py")
    spec = importlib.util.spec_from_file_location("pd_manifest9", path)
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


class TestFootageDefectUIFixes(unittest.TestCase):
    def test_side_panel_head_wraps_not_clips(self):
        src = _read("native_ui/screens/watch.py")
        panel = src[src.index("def _make_side_panel"):]
        panel = panel[:panel.index("def _lineup_rows")]
        self.assertIn("head.setWordWrap(True)", panel,
                      "side-panel team name clips again "
                      "(Toronto Maple / Florida Panther)")

    def test_scorebug_score_beside_own_team(self):
        src = _read("native_ui/screens/watch.py")
        self.assertIn(
            "{_chip(a, ca)} <b>{s['away']}</b> @ {_chip(h, ch)}", src,
            "scorebug back to ambiguous 'TOR 0 @ 0 FLA'")
        self.assertNotIn("@ <b>{s['home']}</b>", src)

    def test_nav_arrow_wide_and_tooltip_survives_gating(self):
        src = _read("native_ui/main_window.py")
        self.assertIn("width: 26px", src,
                      "LEAGUE dropdown arrow back to missed 18px")
        self.assertNotIn("width: 18px", src)
        self.assertIn("incl. Watch Live", src)
        self.assertIn('getattr(btn, "_nav_tip", "")', src,
                      "refresh_gating blanks the discoverability "
                      "tooltip again")

    def test_routine_banner_hold_shortened_goal_kept(self):
        from native_ui.widgets.visualizer_qt import (
            BannerQueue, _BANNER_HOLD, _BANNER_QUEUE_TTL)
        self.assertEqual(_BANNER_HOLD["save"], 1.2)
        self.assertEqual(_BANNER_HOLD["big_save"], 1.2)
        self.assertEqual(_BANNER_HOLD["goal"], 3.5)
        self.assertLessEqual(_BANNER_QUEUE_TTL, 1.4)
        b = BannerQueue()
        self.assertTrue(b.push("save", "BIG SAVE — G", now=0.0,
                               key=("save", 1.0)))
        self.assertEqual(b.current(1.0), "BIG SAVE — G")
        self.assertEqual(b.current(1.3), "",
                         "BIG SAVE banner outlives the play again "
                         "(pass8: puck in other zone, banner up)")
        g = BannerQueue()
        g.push("goal", "GOAL", now=0.0, key=("goal", 1.0))
        self.assertEqual(g.current(3.0), "GOAL")


class TestBeta29PackagingPrep(unittest.TestCase):
    def test_all_four_version_sources_agree(self):
        v = _manifest_mod().versions()
        _assert_version_sources_agree(self, v)
        self.assertFalse(v["spec version literal (non-comment)"])
        self.assertTrue(v["spec datas VERSION"])
        self.assertEqual(sorted(v["spec quarantined"]),
                         ["GAME_VIEWER", "scroll_manager",
                          "settings_window"])

    def test_census_excludes_runtime_and_includes_required(self):
        mod = _manifest_mod()
        files = [f.replace(os.sep, "/") for f in mod.census()]
        self.assertNotIn("telemetry/games.jsonl", files,
                         "beta29 zip would ship sim telemetry")
        bad = [f for f in files if f.startswith(
            ("saves/", ".git/", "archive/"))
            or ("/" in f and f.split("/")[0].startswith("qa_"))
            or f.endswith((".log", ".hm", ".zip"))]
        self.assertEqual(bad, [], f"runtime/dev files in manifest {bad}")
        for rel in mod.REQUIRED:
            self.assertIn(rel, files, f"required {rel} not in manifest")

    def test_telemetry_gitignored(self):
        self.assertIn("telemetry/games.jsonl", _read(".gitignore"))


class TestHumanBlindPrepPass9(unittest.TestCase):
    def test_tester_packet_pass9_honesty(self):
        packet = _read("TESTER_PACKET.md")
        for marker in ("pass9 prep", "v0.26.67", "gate FAIL",
                       "no beta29 zip exists yet",
                       "0.26.67 -> 0.26.68",
                       "Watch Live", "Watch Next",
                       "Toronto Maple", "BIG SAVE",
                       "TOR 0 @ FLA 0",
                       "Neither protocol below has been run",
                       "Protocol A — Caleb PC",
                       "Protocol B — Chris first look",
                       "Elapsed", "Load Selected", "Close",
                       "Stop rule", "EHM comparison"):
            self.assertIn(marker, packet,
                          f"TESTER_PACKET.md missing {marker!r}")

    def test_ci_runs_struct9_laneD_suite(self):
        wf = _read(".github/workflows/build-native.yml")
        self.assertIn(
            "tests/test_struct9_laneD_footage_packaging_blind.py", wf,
            "CI does not run struct9 lane D guards "
            "(evidence substitution)")


if __name__ == "__main__":
    unittest.main()
