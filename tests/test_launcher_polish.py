"""Launcher polish guards: patch-notes parse, update states,
community destinations, installer script sanity, menu wiring.

Pure-logic tests always run. Qt rendering tests skip cleanly when
PySide6 is unavailable (CI/offscreen rigs provide it)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from native_ui import launcher_content as lc
from native_ui import updater


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class ChangelogParse(unittest.TestCase):
    def test_real_changelog_latest_matches_version(self):
        entries = lc.load_patch_notes(ROOT)
        self.assertTrue(entries)
        latest = lc.latest_release(entries)
        self.assertIsNotNone(latest)
        self.assertEqual(latest["version"],
                         updater.current_version(ROOT))
        self.assertTrue(latest["body"])

    def test_unreleased_and_notes_parse(self):
        entries = lc.parse_changelog(
            "# Changelog\n\n"
            "## [Unreleased] - 2026-12-29 (next batch, local)\n"
            "Work in progress.\n\n"
            "## [1.2.3] - 2026-12-01\nShipped thing.\n")
        self.assertEqual(len(entries), 2)
        self.assertTrue(entries[0]["unreleased"])
        self.assertEqual(entries[0]["note"], "next batch, local")
        self.assertEqual(entries[1]["version"], "1.2.3")
        self.assertEqual(entries[1]["date"], "2026-12-01")
        self.assertEqual(entries[1]["body"], "Shipped thing.")

    def test_whats_new_is_real_entry(self):
        entries = lc.load_patch_notes(ROOT)
        version = updater.current_version(ROOT)
        text = lc.whats_new_text(entries, version)
        self.assertIn(f"What's new in Puck Dynasty {version}", text)
        entry = lc.entry_for_version(entries, version)
        self.assertIn(entry["body"][:40], text)
        self.assertIn("saved careers", text)

    def test_committed_whats_new_matches_version(self):
        text = _read("packaging", "whats_new.txt")
        self.assertIn(updater.current_version(ROOT), text)


class UpdateStates(unittest.TestCase):
    def test_update_ready(self):
        s = lc.classify_update_state(
            "0.26.92", {"version": "0.26.93"}, checked=True)
        self.assertEqual(s["state"], "update_ready")
        self.assertTrue(s["can_update"])
        self.assertEqual(s["new_version"], "0.26.93")

    def test_up_to_date_only_when_checked(self):
        s = lc.classify_update_state("0.26.92", None, checked=True)
        self.assertEqual(s["state"], "up_to_date")
        s = lc.classify_update_state("0.26.92", None, checked=False)
        self.assertEqual(s["state"], "not_checked")

    def test_offline_never_claims_up_to_date(self):
        s = lc.classify_update_state(
            "0.26.92", None, error=OSError("offline"), checked=True)
        self.assertEqual(s["state"], "check_failed")
        self.assertFalse(s["can_update"])
        self.assertNotIn("up to date", s["headline"].lower())

    def test_same_version_manifest_not_ready(self):
        s = lc.classify_update_state(
            "0.26.92", {"version": "0.26.92"}, checked=True)
        self.assertFalse(s["can_update"])


class CommunityDestinations(unittest.TestCase):
    def test_real_repo_destinations_only(self):
        for card in lc.COMMUNITY_CARDS:
            if card["kind"] == "web":
                self.assertTrue(
                    card["url"].startswith(
                        f"https://github.com/{updater.REPO}"),
                    card)
            else:
                self.assertIsNone(card["url"])
        keys = {c["key"] for c in lc.COMMUNITY_CARDS}
        self.assertTrue({"releases", "issues", "patch_notes"} <= keys)


class InstallerScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.iss = _read("packaging", "installer.iss")

    def test_per_user_no_admin_saves_preserved(self):
        self.assertIn("PrivilegesRequired=lowest", self.iss)
        self.assertIn("{localappdata}\\Programs\\PuckDynasty", self.iss)
        self.assertIn("saved careers", self.iss)

    def test_whats_new_and_finish_options(self):
        self.assertIn("InfoBeforeFile=whats_new.txt", self.iss)
        self.assertIn("Launch {#AppName} now", self.iss)
        self.assertIn("View patch notes", self.iss)
        self.assertIn("/releases", self.iss)
        self.assertIn("WelcomeLabel1=Welcome to Puck Dynasty",
                      self.iss)

    def test_no_fake_channel_toggle(self):
        self.assertNotIn("beta channel", self.iss.lower())


class MenuWiring(unittest.TestCase):
    def test_footer_button_and_registry(self):
        menu = _read("native_ui", "screens", "main_menu.py")
        self.assertIn("Updates & Community", menu)
        self.assertIn('show_screen("launcher")', menu)
        # Approved hero/strip markers still present.
        self.assertIn("BrandMark(LOGO", menu)
        self.assertIn("_team_strip", menu)
        main = _read("native_ui", "main_window.py")
        self.assertIn('"launcher": ("native_ui.screens.launcher"',
                      main)
        spec = _read("puck_dynasty_native.spec")
        self.assertIn('"native_ui.screens.launcher"', spec)
        self.assertIn("('CHANGELOG.md', '.')", spec)


try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    _APP = QApplication.instance() or QApplication([])
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 unavailable")
class LauncherScreenRender(unittest.TestCase):
    def _screen(self):
        from native_ui.screens.launcher import LauncherScreen

        class _MW:
            def show_screen(self, name):
                self.went = name
        return LauncherScreen(game=None, main_window=_MW())

    def test_states_render(self):
        scr = self._screen()
        s = scr.set_update_state({"version": "99.0.0"}, checked=True)
        self.assertEqual(s["state"], "update_ready")
        self.assertTrue(scr._update_btn.isEnabled())
        self.assertIn("99.0.0", scr._update_btn.text())
        s = scr.set_update_state(None, error=OSError("x"),
                                 checked=True)
        self.assertEqual(s["state"], "check_failed")
        self.assertFalse(scr._update_btn.isEnabled())
        s = scr.set_update_state(None, checked=True)
        self.assertEqual(s["state"], "up_to_date")

    def test_patch_notes_rendered_offline(self):
        scr = self._screen()
        text = scr._notes.toPlainText()
        self.assertIn(updater.current_version(ROOT), text)
        self.assertIn("you're on this version", text)

    def test_main_menu_still_builds_with_launcher_btn(self):
        from native_ui.screens.main_menu import MainMenuScreen

        class _MW:
            def show_screen(self, name):
                self.went = name
        menu = MainMenuScreen(game=None, main_window=_MW())
        self.assertTrue(hasattr(menu, "_launcher_btn"))
        self.assertEqual(len(menu._club_chips), 32)


@unittest.skipUnless(HAVE_QT, "PySide6 unavailable")
class UninstallQuestion(unittest.TestCase):
    def test_it_can_be_read(self):
        """Chris, 2027-01-02: it was black text on a black window."""
        from PySide6.QtGui import QPalette
        from PySide6.QtWidgets import QLabel, QPushButton

        from native_ui.hub_theme import contrast_ratio
        from native_ui.launcher_app import LauncherWindow
        win = LauncherWindow(demo=True)
        box, yes = win._uninstall_box()
        box.show()
        _APP.processEvents()
        paper = box.grab().toImage().pixelColor(4, 4).name()
        words = [w for w in box.findChildren(QLabel) if w.text()]
        buttons = box.findChildren(QPushButton)
        self.assertGreaterEqual(len(words), 2)
        self.assertEqual(len(buttons), 2)
        for w in words + buttons:
            ink = w.palette().color(QPalette.WindowText if w in words
                                    else QPalette.ButtonText).name()
            self.assertGreater(contrast_ratio(ink, paper), 7, w.text())
        self.assertIsNot(box.defaultButton(), yes)
        box.close()
        win.close()


if __name__ == "__main__":
    unittest.main()
