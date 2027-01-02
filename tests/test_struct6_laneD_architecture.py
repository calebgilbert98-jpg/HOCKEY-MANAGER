"""Structural pass 6 lane D: game_manager shipped-dead residual.

Caller migration first, quarantine second:
1. game_manager.get_settings: settings_window -> settings_store
   (the verbatim Tk-free extract settings_window re-exports;
   identity/differential below). Pass5 left settings_window in the
   closure via game_manager only; that residual is now closed.
2. game_manager.launch_game_viewer_with_sim: GAME_VIEWER import
   removed; the Tk viewer is host-provided (legacy main passes
   GAME_VIEWER.launch_game_viewer, which it already imports).
   No viewer -> sim still runs/returns, absence stated in print.

Freed + quarantined: GAME_VIEWER, settings_window + exclusive dep
scroll_manager. Closure 315 -> 312 == allowlist. Remaining red,
exact: ctk_theme (6), modern_ui {game_manager} (was +settings_window),
modern_widgets/pbp_visual_sim {game_manager}, coordinate_simulation
{quick_sim} live.

Update 2026-12-29 (Item 10 delete-debt, fd7a4bc): quarantined
legacy Tk modules (incl. main.py, settings_window) moved from
the repo root to archive/legacy_tk_2026-12-29/; the legacy-host
check and differential below read/load the frozen originals
from there. Closure census: 312 at pass6 -> 331 at the Item 10
spec-allowlist sync -> 340 after the 2026-12-29 screens/
updater additions; the spec allowlist must match exactly.
Update 2026-12-30 (v0.26.94 merge): closure 340 -> 352 (v0.26.93
hub/launcher modules + lane K user_paths/selftest + PD-21
exploit_rulings_pd21 + PD-14/15 form_rating); allowlist synced.
Update 2026-12-31 (PD-30): closure 352 -> 357 (+4 drift since v94
census, incl. game_manager_captaincy; +1 game_manager_inbox PD-30
extract); closure == allowlist still exact, count updated only.
Update 2026-12-31 (PD-30 tranche 2): closure 357 -> 358 (+1
fantasy_draft_view, the verbatim Tk-view split out of
fantasy_draft; zero new shipped code -- the view shipped inline
before, and fantasy_draft's lazy re-export keeps it in closure
until quarantine, which would drop view + exclusive
player_browser to 356); count updated only.
Update 2026-12-31 (PD-30 tranche 3 + v102): closure 358 -> 359
(+1 save_load_view verbatim split, v0.26.101) -> 360 (+1
prospect_world, v102 lane E prospect pyramid; spec allowlist
synced); closure == allowlist still exact, count updated only.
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
Then 373: the multiplayer host handlers, one module per domain.
Then 376: the player page's tabs and their shared helpers.
Then 379: the fantasy draft room, the world leagues and their screen.
Then 382: the looks (native_ui.skin), the Themes page and the ticker.
Then 387: the sidebar and search, the matchup, the rink, line icons, heading words.
Then 388: the rules of the leagues you can manage in besides the NHL.
Then 389: their playoffs.
Then 390: their clubs shop for players (league_market).
Then 391: fight_night, fights and payback for quick sim and Watch.
Then 393: room_mood and the Room tab.
Then 394: extension_talks, his mood and patience in extension talks.
Then 395: Morale's Groups and Team Talk tabs; the Dressing Room page is gone.
Then 396: the conversation view that both coach talks share. Then 395: Clutch
is part of the Next game page. Then 397: Morale's Rivalries and Coach
hiring tabs in their own files. Then 399: the trophy races and
the season strip. Then 400: news_pages, the tabs beside the news wire.
Then 401: wrapped_so_far, Season Wrapped before the season is over.
Then 403: league_dots and rolling_goals, the pictures on Team Analytics.
Then 404: history_book, the club records and who is chasing them.
Then 405: scout_cards, the scouting staff as people.
Then 407: tactics_boards and system_board, systems drawn on the ice.
Then 408: playoff_tree, the NHL bracket as one picture.
Then 409: career_past, the seasons men played before the career began.
Then 410: career_sheet, a career as bars and a table on the player page.
Then 412: native_ui.brand (logo, name, title screen) and staff_market_tab.
Then 413: race_lines, a division race drawn over the season.
Then 414: league_rank, a player next to the others at his position.
Then 416: power_play (the men, the setup, the night) and bad_blood (pests).
Then 417: where_to_live (markets, towns, home and the flag).
Then 418: second_career (what a player becomes, and who he stays loyal to).
Then 420: hockey_families and pair_chemistry (who knows whom on the ice).
Then 423: star_pacts (friends with a plan) and rumour_mill.
Then 424: locker_room (what is said after a game, checked against it).
Then 425: game_intensity (one reading of the night for every engine).
Then 426: line_brawl (who fights whom, and the goalies).
Then 427: room_talk (what is wrong in the room, in meetings).

Packaging beta25/26 attempted local-only and halted on
execution-risk (VERSION mismatch + tree mutating under concurrent
lanes); package owed, not claimed -- see qa_struct6_laneD/REPORT.md.
Human blind Caleb PC + Chris: packet updated to pass6, NOT run.

Run: python -m unittest tests.test_struct6_laneD_architecture
"""
import glob
import os
import sys
import types
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from tests.architecture_census import (  # noqa: E402
    LEGACY_TK_DIR, QUARANTINED, RED_LIST_IMPORTERS, _census,
    _imported_names, _load_quarantined, _spec_allowlist, _spec_excludes)


class TestBundleClosure(unittest.TestCase):
    def test_closure_equals_allowlist_368(self):
        _mods, closure, _imp = _census()
        allow = set(_spec_allowlist())
        self.assertEqual(
            closure, allow,
            f"missing={sorted(closure - allow)[:10]} "
            f"extra={sorted(allow - closure)[:10]}")
        self.assertEqual(len(closure), 427)  # see header census

    def test_quarantined_stay_out_and_excluded(self):
        _mods, closure, importers = _census()
        excludes = _spec_excludes()
        for mod in sorted(QUARANTINED):
            self.assertNotIn(mod, closure, f"{mod} re-entered closure")
            self.assertIn(mod, excludes, f"{mod} dropped from excludes")
            self.assertEqual(importers.get(mod, set()), set(),
                             f"{mod} gained closure importers")

    def test_red_list_importers_exact(self):
        _mods, closure, importers = _census()
        for mod, expected in sorted(RED_LIST_IMPORTERS.items()):
            self.assertIn(mod, closure,
                          f"{mod} left closure: quarantine it")
            self.assertEqual(importers.get(mod, set()), expected,
                             f"{mod} census drifted: "
                             f"now={sorted(importers.get(mod, ()))}")

    def test_no_native_ui_imports_red_or_quarantined(self):
        banned = set(RED_LIST_IMPORTERS) | QUARANTINED
        for f in glob.glob(os.path.join(ROOT, "native_ui/**/*.py"),
                           recursive=True):
            hit = _imported_names(f) & banned
            self.assertEqual(hit, set(),
                             f"{os.path.relpath(f, ROOT)} imports "
                             f"red/quarantined {sorted(hit)}")


class TestCallerMigration(unittest.TestCase):
    def test_game_manager_no_longer_imports_residual(self):
        names = _imported_names(os.path.join(ROOT, "game_manager.py"))
        self.assertNotIn("GAME_VIEWER", names)
        self.assertNotIn("settings_window", names)
        self.assertIn("settings_store", names)
        # Legacy host (quarantined main.py, Item 10) passes its
        # own viewer import; no root main.py may return.
        self.assertFalse(os.path.isfile(os.path.join(ROOT, "main.py")))
        with open(os.path.join(LEGACY_TK_DIR, "main.py"),
                  errors="ignore") as fh:
            self.assertIn(
                "launch_game_viewer_with_sim(home_team, away_team, "
                "launch_game_viewer)", fh.read())

    def test_get_settings_differential(self):
        import game_manager
        import settings_store
        win = _load_quarantined("settings_window")  # frozen original
        self.assertIs(win.load_settings, settings_store.load_settings)
        got = game_manager.GameManager.get_settings(SimpleNamespace())
        self.assertEqual(got, settings_store.load_settings())
        # Cached path unchanged.
        sentinel = {"x": 1}
        self.assertIs(game_manager.GameManager.get_settings(
            SimpleNamespace(user_settings=sentinel)), sentinel)

    def test_host_provided_viewer(self):
        import game_manager

        class FakeSim:
            def __init__(self, home, away):
                self.event_log = ["ev"]

            def run(self):
                return (SimpleNamespace(team_name="Home"),
                        SimpleNamespace(team_name="Away"),
                        (3, 2), ["ev"], ["notable"])

        # Lane I: watched games route to the spatial engine only.
        fake = types.ModuleType("spatial_hockey_engine")
        fake.SpatialHockeySim = FakeSim
        real = sys.modules.get("spatial_hockey_engine")
        sys.modules["spatial_hockey_engine"] = fake
        try:
            home = SimpleNamespace(team_name="Home")
            away = SimpleNamespace(team_name="Away")
            seen = []
            out = game_manager.launch_game_viewer_with_sim(
                home, away, lambda *a: seen.append(a))
            self.assertEqual(out[0].team_name, "Home")
            self.assertEqual(out[2:], ((3, 2), ["ev"], ["notable"]))
            self.assertEqual(seen, [(["ev"], 3600, "Home", "Away")])
            # No viewer: sim result still returned, no Tk import.
            out2 = game_manager.launch_game_viewer_with_sim(home, away)
            self.assertEqual(out2[2:], out[2:])
        finally:
            if real is not None:
                sys.modules["spatial_hockey_engine"] = real
            else:
                del sys.modules["spatial_hockey_engine"]


class TestHumanBlindPrep(unittest.TestCase):
    def test_tester_packet_pass6(self):
        with open(os.path.join(ROOT, "TESTER_PACKET.md")) as fh:
            packet = fh.read()
        for marker in ("Protocol A — Caleb PC",
                       "Protocol B — Chris first look",
                       "gate is FAIL", "pass6 prep", "beta25",
                       "Neither protocol below has been run",
                       "settings_window/GAME_VIEWER",
                       "Elapsed", "stuck at 0%",
                       "Load Selected", "Close", "Stop rule",
                       "EHM comparison"):
            self.assertIn(marker, packet,
                          f"TESTER_PACKET.md missing {marker!r}")

    def test_ci_runs_struct6_suite(self):
        from tests._ci_runs import ci_runs
        self.assertTrue(ci_runs(__file__))


if __name__ == "__main__":
    unittest.main()
