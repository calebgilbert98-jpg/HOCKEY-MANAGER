"""Universe Packs (Item 3 vertical slice).

Covers the pack format (manifest+teams/players/rules/era/records),
validator rejections, import/export round-trips (dir/.pdpack/.json),
fictional generation determinism, the shipped sample, the test-sim
gate (pass + scoring-band failure), load-into-new-game through the
real GameManager setup path, and the wizard UI offscreen.
"""
import copy
import json
import os
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import universe_packs as up


def small_pack(**kw):
    kw.setdefault("name", "Test League")
    kw.setdefault("team_count", 6)
    kw.setdefault("games_per_team", 20)
    kw.setdefault("seed", 11)
    return up.create_fictional_pack(**kw)


class TestGenerationAndValidation(unittest.TestCase):
    def test_generated_pack_validates(self):
        pack = small_pack()
        report = up.validate_pack(pack)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["stats"]["teams"], 6)
        self.assertEqual(report["stats"]["roster_players"], 6 * 23)
        self.assertGreater(report["stats"]["free_agents"], 0)
        self.assertGreater(report["stats"]["draft_prospects"], 0)
        for section in up.SECTIONS:
            self.assertIn(section, pack)

    def test_generation_is_deterministic_per_seed(self):
        self.assertEqual(small_pack(), small_pack())
        self.assertNotEqual(small_pack(seed=12), small_pack(seed=13))

    def test_sample_pack_shipped_and_valid(self):
        pack = up.load_sample_pack()
        report = up.validate_pack(pack)
        self.assertTrue(report["ok"], report["errors"])
        self.assertTrue(pack["manifest"]["fictional"])
        self.assertEqual(len(pack["teams"]), 12)

    def test_validator_rejects_non_fictional(self):
        pack = small_pack()
        pack["manifest"]["fictional"] = False
        report = up.validate_pack(pack)
        self.assertFalse(report["ok"])
        self.assertTrue(any("fictional" in e for e in report["errors"]))

    def test_validator_rejects_broken_rosters_and_cap(self):
        pack = small_pack()
        tid = pack["teams"][0]["id"]
        pack["players"] = [p for p in pack["players"]
                           if not (p.get("team_id") == tid
                                   and p["position"] == "G")]
        report = up.validate_pack(pack)
        self.assertFalse(report["ok"])
        self.assertTrue(any("goalies" in e for e in report["errors"]))

        pack = small_pack()
        for p in pack["players"]:
            if p.get("pool") == "roster":
                p["salary"] = pack["rules"]["salary_cap"]
        report = up.validate_pack(pack)
        self.assertTrue(any("exceeds" in e for e in report["errors"]))

    def test_validator_rejects_impossible_slate_and_dupes(self):
        pack = small_pack(team_count=5, games_per_team=20)
        pack["rules"]["games_per_team"] = 21  # 5 x 21 = odd team-games
        self.assertFalse(up.validate_pack(pack)["ok"])
        pack = small_pack()
        pack["players"][1]["id"] = pack["players"][0]["id"]
        report = up.validate_pack(pack)
        self.assertTrue(any("duplicate player" in e
                            for e in report["errors"]))
        pack = small_pack()
        pack["players"][0]["team_id"] = "no-such-team"
        self.assertFalse(up.validate_pack(pack)["ok"])
        pack = small_pack()
        pack["players"][0]["attributes"] = {"teleportation": 99}
        self.assertFalse(up.validate_pack(pack)["ok"])


class TestImportExport(unittest.TestCase):
    def test_round_trips(self):
        pack = small_pack()
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("pack.pdpack", "pack.zip", "pack.json",
                         "pack-dir"):
                path = os.path.join(tmp, name)
                up.export_pack(pack, path)
                loaded = up.load_pack(path)
                self.assertEqual(loaded, pack, name)
                self.assertTrue(up.validate_pack(loaded)["ok"], name)

    def test_export_refuses_invalid_and_load_rejects_garbage(self):
        pack = small_pack()
        pack["manifest"]["fictional"] = False
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(up.PackError):
                up.export_pack(pack, os.path.join(tmp, "x.pdpack"))
            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w") as fh:
                json.dump({"hello": "world"}, fh)
            with self.assertRaises(up.PackError):
                up.load_pack(bad)
            # Archive with a path-traversal member: only the six known
            # sections are read, nothing is extracted.
            evil = os.path.join(tmp, "evil.pdpack")
            good = small_pack()
            with zipfile.ZipFile(evil, "w") as zf:
                for section in up.SECTIONS:
                    zf.writestr(section + ".json",
                                json.dumps(good[section]))
                zf.writestr("../../evil.py", "raise SystemExit")
            self.assertEqual(up.load_pack(evil), good)
            self.assertFalse(os.path.exists(
                os.path.join(tmp, "..", "..", "evil.py")))


class TestBuildAndGate(unittest.TestCase):
    def test_build_league_shape(self):
        pack = small_pack()
        league = up.build_league(pack)
        self.assertEqual(len(league.teams), 6)
        self.assertEqual(league.season_year, pack["era"]["start_year"])
        self.assertEqual(league.season_games_count, 20)
        self.assertEqual(league.universe_pack["manifest"]["id"],
                         pack["manifest"]["id"])
        for team in league.teams:
            self.assertEqual(len(team.roster), 23)
            self.assertTrue(team.staff)
            self.assertLessEqual(
                sum(p.salary for p in team.roster), team.salary_cap)
            # Overall lands near the pack rating promise.
            spec = {p["id"]: p for p in pack["players"]}
            for p in team.roster:
                self.assertLessEqual(
                    abs(p.overall_rating()
                        - spec[p.universe_pack_id]["rating"]), 6)
        self.assertTrue(league.free_agents)
        self.assertTrue(league.draft_prospects)
        self.assertEqual(set(league.standings),
                         {t.team_name for t in league.teams})

    def test_test_sim_gate_passes_and_reports(self):
        pack = small_pack()
        gate = up.test_sim_pack(pack)
        self.assertTrue(gate["ok"], gate["errors"])
        self.assertEqual(gate["games"], 15)  # 6-team round robin
        self.assertGreater(gate["goals_per_team_game"], 1.6)
        self.assertLess(gate["goals_per_team_game"], 4.2)

    def test_test_sim_gate_rejects_invalid_without_simming(self):
        pack = small_pack()
        pack["teams"] = pack["teams"][:3]
        gate = up.test_sim_pack(pack)
        self.assertFalse(gate["ok"])
        self.assertEqual(gate["games"], 0)


class TestLoadIntoNewGame(unittest.TestCase):
    def test_apply_pack_to_game_full_setup(self):
        from game_manager import GameManager
        pack = up.load_sample_pack()
        game = GameManager()
        game._headless_sim = True
        team = up.apply_pack_to_game(
            game, pack, pack["teams"][0]["name"], "Test GM")
        self.assertIs(game.user_team, team)
        self.assertEqual(len(game.league.teams), 12)
        self.assertEqual(game.league.season_year, 2031)
        self.assertEqual(game.current_date.year, 2031)
        # Exactly the pack slate for every club + preseason.
        counts, preseason = {}, {}
        for entry in game.league.schedule:
            if isinstance(entry, dict):
                tgt = preseason if entry.get("preseason") else counts
                for side in ("home_team", "away_team"):
                    name = entry[side].team_name
                    tgt[name] = tgt.get(name, 0) + 1
        self.assertEqual(set(counts.values()), {44})
        self.assertEqual(len(counts), 12)
        self.assertEqual(set(preseason.values()), {4})
        # The 44-game slate spreads across the season, not Oct-Dec.
        reg = [e for e in game.league.schedule
               if isinstance(e, dict) and not e.get("preseason")]
        self.assertGreaterEqual(max(e["date"] for e in reg).month, 3)
        october = [e for e in reg if e["date"].month == 10]
        self.assertLess(len(october), len(reg) // 3)
        self.assertEqual(game.startup_settings["universe_pack"],
                         pack["manifest"]["id"])

    def test_pack_career_save_load_round_trip(self):
        from game_manager import GameManager
        pack = up.load_sample_pack()
        game = GameManager()
        game._headless_sim = True
        up.apply_pack_to_game(game, pack, pack["teams"][3]["name"],
                              "Save GM")
        name = "qa_universe_pack_roundtrip.hm"
        import user_paths
        path = os.path.join(user_paths.saves_dir(), name)
        try:
            self.assertTrue(game.save_manager.save_game(name))
            game2 = GameManager()
            game2._headless_sim = True
            self.assertTrue(game2.save_manager.load_game(
                path, quiet=True))
            self.assertEqual(len(game2.league.teams), 12)
            self.assertEqual(game2.user_team.team_name,
                             pack["teams"][3]["name"])
            # Pack provenance (rules/playoff field) survives the save.
            self.assertEqual(
                game2.league.universe_pack["manifest"]["id"],
                pack["manifest"]["id"])
            self.assertEqual(
                game2.league.universe_pack["rules"]["playoff_teams"], 8)
        finally:
            if os.path.exists(path):
                os.remove(path)

    def test_apply_rejects_unknown_team(self):
        from game_manager import GameManager
        game = GameManager()
        with self.assertRaises(up.PackError):
            up.apply_pack_to_game(game, small_pack(), "No Such Club")


class TestWizardOffscreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_wizard_generate_gate_start(self):
        from native_ui.screens.universe_packs import UniversePackWizard
        started = []
        wiz = UniversePackWizard(
            lambda pack, team, gm: started.append((pack, team, gm)))
        wiz.resize(1280, 800)
        wiz.show()
        self.assertFalse(wiz._start_btn.isEnabled())
        wiz._load_sample()
        self.assertTrue(wiz.validation["ok"])
        self.assertEqual(wiz._team_list.count(), 12)
        self.assertFalse(wiz._start_btn.isEnabled())  # gate not run yet
        wiz._run_gate()
        self.assertTrue(wiz.gate["ok"], wiz.gate["errors"])
        self.assertTrue(wiz._start_btn.isEnabled())
        wiz._team_combo.setCurrentIndex(2)
        wiz._gm_edit.setText("Wizard GM")
        wiz._start()
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0][1], wiz._team_combo.currentText())
        self.assertEqual(started[0][2], "Wizard GM")
        # Regenerating resets the gate: no starting on a stale report.
        wiz._generate()
        self.assertIsNone(wiz.gate)
        self.assertFalse(wiz._start_btn.isEnabled())
        wiz.close()

    def test_setup_screen_has_universe_tab(self):
        from types import SimpleNamespace as NS
        from native_ui.screens.setup import SetupScreen
        game = NS()
        mw = NS()
        screen = SetupScreen(game, mw)
        labels = [screen._tabs.tabText(i)
                  for i in range(screen._tabs.count())]
        self.assertIn("Universe Packs", labels)
        screen.close()


if __name__ == "__main__":
    unittest.main()
