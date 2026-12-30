"""Structural pass8 lane D: beta28 packaging prep + blind prep.

No beta28 zip is claimed (integration bumps 0.26.66->0.26.67 and
cuts on a frozen tree; beta25/26/27 packaging halted execution-risk
and is owed). Guards pin: all four version sources agree (pass7
installer/CHANGELOG lag closed at integration and must not reopen),
the qa_struct8_laneD manifest script excludes telemetry/saves/logs
and includes required files, spec quarantine, TESTER_PACKET pass8
honesty with both blind protocols unrun, CI runs this suite.

Run: python -m unittest tests.test_struct8_laneD_packaging_blind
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
    path = os.path.join(ROOT, "qa_struct8_laneD",
                        "packaging_manifest.py")
    spec = importlib.util.spec_from_file_location("pd_manifest8", path)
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


class TestVersionConsistencyPass8(unittest.TestCase):
    def test_all_four_version_sources_agree(self):
        v = _manifest_mod().versions()
        _assert_version_sources_agree(self, v)
        self.assertFalse(v["spec version literal (non-comment)"],
                         "spec gained a version literal to drift")
        self.assertTrue(v["spec datas VERSION"])
        self.assertEqual(sorted(v["spec quarantined"]),
                         ["GAME_VIEWER", "scroll_manager",
                          "settings_window"])


class TestManifestExclusions(unittest.TestCase):
    def test_census_excludes_runtime_and_includes_required(self):
        mod = _manifest_mod()
        files = [f.replace(os.sep, "/") for f in mod.census()]
        self.assertNotIn("telemetry/games.jsonl", files,
                         "beta28 zip would ship 65MB sim telemetry")
        # Root qa_*.py dev harnesses are the recommended trim, not
        # core-excluded (pass7 census); qa_*/ dirs must never ship.
        bad = [f for f in files if f.startswith(
            ("saves/", ".git/", "archive/"))
            or ("/" in f and f.split("/")[0].startswith("qa_"))
            or f.endswith((".log", ".hm", ".zip"))]
        self.assertEqual(bad, [], f"runtime/dev files in manifest {bad}")
        for rel in mod.REQUIRED:
            self.assertIn(rel, files, f"required {rel} not in manifest")

    def test_telemetry_gitignored(self):
        self.assertIn("telemetry/games.jsonl", _read(".gitignore"))


class TestHumanBlindPrepPass8(unittest.TestCase):
    def test_tester_packet_pass8_honesty(self):
        packet = _read("TESTER_PACKET.md")
        for marker in ("pass8 prep", "v0.26.66", "gate FAIL",
                       "no beta28 zip exists yet",
                       "beta25/26/27 packaging owed",
                       "Watch Live", "Watch Next",
                       "Toronto Maple", "BIG SAVE",
                       "Neither protocol below has been run",
                       "Protocol A — Caleb PC",
                       "Protocol B — Chris first look",
                       "Elapsed", "Load Selected", "Close",
                       "Stop rule", "EHM comparison"):
            self.assertIn(marker, packet,
                          f"TESTER_PACKET.md missing {marker!r}")

    def test_ci_runs_struct8_laneD_suite(self):
        wf = _read(".github/workflows/build-native.yml")
        self.assertIn(
            "tests/test_struct8_laneD_packaging_blind.py", wf,
            "CI does not run struct8 lane D guards "
            "(evidence substitution)")


if __name__ == "__main__":
    unittest.main()
