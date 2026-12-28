"""Structural pass 7 lane D: packaging prep + human blind prep.

No beta27 zip is cut in this lane (integration cuts on a frozen
tree after lanes settle; beta25/26 packaging halted execution-risk
and is still owed). These guards pin what integration must not
lose: VERSION == native_ui/VERSION, required packaging files
present, spec still excludes the pass6-quarantined Tk modules,
telemetry/games.jsonl stays gitignored (runtime append, 64.8 MB
at census -- a source zip must exclude it or it ships sim data),
and TESTER_PACKET.md carries pass7 gate-FAIL honesty with both
blind protocols unrun. Installer (0.26.61) and CHANGELOG top
(0.26.53) lag VERSION (0.26.65) at census; the exact beta27 bump
spec is in qa_struct7_laneD/REPORT.md and is integration-owned,
so no test here asserts the lag (it must be fixable without
editing this guard).

Run: python -m unittest tests.test_struct7_laneD_packaging_blind
"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(ROOT, rel), errors="ignore") as fh:
        return fh.read()


class TestVersionCensus(unittest.TestCase):
    def test_version_files_agree(self):
        self.assertEqual(_read("VERSION").strip(),
                         _read("native_ui/VERSION").strip(),
                         "VERSION vs native_ui/VERSION drifted "
                         "(beta26 halt class)")

    def test_required_packaging_files_present(self):
        for rel in ("TESTER_PACKET.md", "QUICKSTART.md",
                    "KNOWN_ISSUES.md", "SAVE_COMPATIBILITY.md",
                    "Puck Dynasty.bat", "Launch_Puck_Dynasty.bat",
                    "requirements.txt", "puck_dynasty_native.py",
                    "VERSION", "native_ui/VERSION", "installer.nsi",
                    "puck_dynasty_native.spec", "CHANGELOG.md",
                    "BETA_CHECKLIST.md", "CRASH_REPORTING.md",
                    ".github/ISSUE_TEMPLATE/bug_report.md"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, rel)),
                            f"packaging-required {rel} missing")

    def test_spec_excludes_quarantined_and_ships_docs(self):
        spec = _read("puck_dynasty_native.spec")
        for mod in ("GAME_VIEWER", "settings_window",
                    "scroll_manager"):
            self.assertIn(f"'{mod}'", spec,
                          f"spec dropped quarantine exclude {mod}")
        for doc in ("TESTER_PACKET.md", "KNOWN_ISSUES.md",
                    "SAVE_COMPATIBILITY.md", "QUICKSTART.md",
                    "VERSION"):
            self.assertIn(doc, spec, f"spec datas lost {doc}")

    def test_telemetry_runtime_file_gitignored(self):
        self.assertIn("telemetry/games.jsonl", _read(".gitignore"),
                      "telemetry runtime append no longer ignored; "
                      "beta27 zip would ship it")


class TestHumanBlindPrepPass7(unittest.TestCase):
    def test_tester_packet_pass7_honesty(self):
        packet = _read("TESTER_PACKET.md")
        for marker in ("pass7 prep", "beta26", "beta27 packaging still",
                       "gate is FAIL", "spatial A/G", "PP parity per-set",
                       "faceoff/offside", "NZ dwell", "RSS slope",
                       "packaging owed",
                       "Neither protocol below has been run",
                       "Protocol A — Caleb PC",
                       "Protocol B — Chris first look",
                       "Elapsed", "stuck at 0%", "Load Selected",
                       "Close", "Stop rule", "EHM comparison",
                       "settings_window/GAME_VIEWER"):
            self.assertIn(marker, packet,
                          f"TESTER_PACKET.md missing {marker!r}")

    def test_ci_runs_struct7_laneD_suite(self):
        wf = _read(".github/workflows/build-native.yml")
        self.assertIn(
            "tests/test_struct7_laneD_packaging_blind.py", wf,
            "CI does not run struct7 lane D guards "
            "(evidence substitution)")


if __name__ == "__main__":
    unittest.main()
