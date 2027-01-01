"""Structural pass 5 lane D: shipped-dead migration/quarantine + modal truth.

Caller migration first, quarantine second:
1. fantasy_draft.open_staff_from_draft / event_day_hubs deadline hub:
   Tk views are host-provided (legacy main's openers unchanged;
   *_class attrs for opener-less hosts; honest no-op/False without).
   event_day_hubs' dead trade_deadline_center import removed (the
   Mar 8 logic it shadowed is unchanged, tested below).
2. trade_deadline_center: windows._mp_route/_mp_is_client ->
   mp_routes (windows only re-exported them; identity below).
3. Native settings screen: settings_window -> settings_store
   (defaults/load/merge extracted verbatim; settings_window
   re-exports, identity below). settings_window remains in closure
   via game_manager only -- named, not hidden.

Freed + quarantined: windows, staff_management_window,
trade_deadline_center + exclusive deps player_filters,
player_view_ui, ui_widgets. Closure 320 -> 315 == allowlist.

Update 2026-12-29 (Item 10 delete-debt, fd7a4bc): quarantined
legacy Tk modules moved from the repo root to
archive/legacy_tk_2026-12-29/; differentials below load the
frozen originals from there by path. Closure census: 312 at
pass6 -> 331 at the Item 10 spec-allowlist sync -> 340 after
the 2026-12-29 screens/updater additions (generation_diversity,
host_rulings, position_utils, native_ui.app_icon/updater/
update_dialog, native_ui.screens.availability_rows/
lineup_source/spice); the spec allowlist must match exactly.
Update 2026-12-31 (v102 integrator): census had drifted to 359
(v94-v101 modules; this file still asserted 340, a known red);
closure == allowlist at 359 before lane E, then 360 after lane E
added prospect_world (spec allowlist +1). Count updated only;
closure == allowlist remains exact.
Update 2026-12-31 (PD-46): 359. visual_identity_system left the
bundle with its last import, a broken call in watch.py; allowlist
synced, closure == allowlist still exact.
Then 360 with trade_reaction (PD-52), allowlist synced.
Then 361 with save_references (split from save_load_system, v0.26.110).
Then 362 with composite_events (PD-61), where composites decide on-ice
events for all three engines; allowlist synced.
Then 363 with auto_lineup, moved out of the Lines screen.
Then 367: tk_compat, and three multiplayer modules the census missed.
Then 368: the Vezina ballot dialog.

Modal truth (beta24 footage: Continue modal stuck at 0% -- the
single-day worker reports no fraction): SimProgressDialog starts
indeterminate with a ticking elapsed label and no percent claim;
only a real update(fraction) makes it determinate; update(None)
is a status-only heartbeat.

The closure, quarantine and red-list checks run once, in
tests/test_struct6_laneD_architecture.py, on tests/architecture_census.py.

Run: python -m unittest tests.test_struct5_laneD_architecture
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.architecture_census import (  # noqa: E402
    LEGACY_TK_DIR, _imported_names, _load_quarantined)


class TestCallerMigration(unittest.TestCase):
    def test_migrated_callers_use_new_homes(self):
        self.assertNotIn("staff_management_window",
                         _imported_names(os.path.join(
                             ROOT, "fantasy_draft.py")))
        self.assertNotIn("trade_deadline_center",
                         _imported_names(os.path.join(
                             ROOT, "event_day_hubs.py")))
        # trade_deadline_center itself is quarantined (Item 10):
        # read the frozen original, assert no root copy returned.
        self.assertFalse(os.path.isfile(
            os.path.join(ROOT, "trade_deadline_center.py")))
        tdc = os.path.join(LEGACY_TK_DIR, "trade_deadline_center.py")
        self.assertNotIn("windows", _imported_names(tdc))
        self.assertIn("mp_routes", _imported_names(tdc))
        settings = _imported_names(os.path.join(
            ROOT, "native_ui/screens/settings.py"))
        self.assertNotIn("settings_window", settings)
        store = _imported_names(os.path.join(ROOT, "settings_store.py"))
        self.assertEqual(store & {"tkinter", "customtkinter",
                                  "modern_ui", "ctk_theme"}, set())

    def test_settings_store_differential(self):
        import settings_store as store
        win = _load_quarantined("settings_window")  # frozen original
        for name in ("default_settings", "load_settings",
                     "_merge_settings"):
            self.assertIs(getattr(win, name), getattr(store, name), name)
        self.assertEqual(store.default_settings(),
                         win.default_settings())
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "settings.json")
            with open(p, "w") as fh:
                json.dump({"simulation": {"scoring_rate": 1.4,
                                          "bogus": 1},
                           "career": {"gm_can_be_sacked": False}}, fh)
            got = store.load_settings(p)
            self.assertEqual(got["simulation"]["scoring_rate"], 1.4)
            self.assertNotIn("bogus", got["simulation"])
            self.assertFalse(got["career"]["gm_can_be_sacked"])
            self.assertEqual(
                store.load_settings(os.path.join(td, "nope.json")),
                store.default_settings())

    def test_mp_routes_identity(self):
        import mp_routes
        windows = _load_quarantined("windows")  # frozen original
        self.assertIs(windows._mp_route, mp_routes._mp_route)
        self.assertIs(windows._mp_is_client, mp_routes._mp_is_client)

    def test_event_day_logic_unchanged(self):
        from datetime import date
        import event_day_hubs as hubs
        self.assertEqual(hubs.get_todays_event(date(2026, 3, 8)),
                         "deadline")
        self.assertEqual(hubs.get_todays_event(date(2026, 7, 1)),
                         "free_agency")
        self.assertIsNone(hubs.get_todays_event(date(2026, 1, 15)))

    def test_host_provided_views(self):
        import event_day_hubs as hubs

        class Host:
            def __init__(self, **kw):
                self.__dict__.update(kw)
                self.shown = []

            def show_screen(self, *a):
                self.shown.append(a)

        # Opener branch (legacy main) unchanged.
        opened = []
        host = Host(open_trade_deadline_center=lambda: opened.append(1))
        self.assertTrue(hubs._open_event_hub(host, None, "deadline"))
        self.assertEqual(opened, [1])
        # Class branch for opener-less hosts.
        cls = object()
        host = Host(trade_deadline_center_class=cls)
        self.assertTrue(hubs._open_event_hub(host, None, "deadline"))
        self.assertEqual(host.shown[0][2], cls)
        # Neither: honest False, no Tk import attempted.
        self.assertFalse(hubs._open_event_hub(Host(), None, "deadline"))


class TestModalTruth(unittest.TestCase):
    def test_progress_dialog_indeterminate_until_real_fraction(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except Exception:
            self.skipTest("PySide6 unavailable")
        app = QApplication.instance() or QApplication([])
        from native_ui.dialogs.sim_progress import SimProgressDialog
        dlg = SimProgressDialog(None, title="Simulating day...")
        try:
            # No fraction reported yet: indeterminate, no % claim.
            self.assertEqual((dlg._bar.minimum(), dlg._bar.maximum()),
                             (0, 0))
            self.assertFalse(dlg._bar.isTextVisible())
            self.assertIn("Elapsed", dlg._elapsed_lbl.text())
            # Status-only heartbeat stays indeterminate.
            dlg.update(None, "Still working")
            self.assertEqual(dlg._bar.maximum(), 0)
            self.assertEqual(dlg._status_lbl.text(), "Still working")
            # Real fraction: determinate with the real percent.
            dlg.update(0.5, "Half")
            self.assertEqual((dlg._bar.minimum(), dlg._bar.maximum()),
                             (0, 100))
            self.assertTrue(dlg._bar.isTextVisible())
            self.assertEqual(dlg._bar.value(), 50)
        finally:
            dlg.close()
        self.assertFalse(dlg._elapsed_timer.isActive())


class TestHumanBlindPrep(unittest.TestCase):
    def test_tester_packet_pass5(self):
        with open(os.path.join(ROOT, "TESTER_PACKET.md")) as fh:
            packet = fh.read()
        for marker in ("Protocol A — Caleb PC",
                       "Protocol B — Chris first look",
                       "gate is FAIL", "Elapsed", "stuck at 0%",
                       "Neither protocol below has been run",
                       "Load Selected", "Close", "Stop rule",
                       "EHM comparison"):
            self.assertIn(marker, packet,
                          f"TESTER_PACKET.md missing {marker!r}")

    def test_ci_runs_struct5_suite(self):
        from tests._ci_runs import ci_runs
        self.assertTrue(ci_runs(__file__))


if __name__ == "__main__":
    unittest.main()
