#!/usr/bin/env python3
"""v93 lane-2 residuals: presser morale cap, hub leaders truncation,
GM respect day-one seeding.

1. Presser: the Manager-screen presser paid flat +-5 roster morale
   per question and was repeatable ("Hold another press
   conference"); the inbox post-match presser capped +-3 per
   *question*, so six +1 answers paid +6.  Both now cap +-3 total
   per presser, and the Manager presser is one per day (persisted
   press_history guard).
2. Hub Team Leaders: three sub-columns in a one-column panel left
   the name ~44px at a 1600px hub.  Short names + no pos widget +
   value measured after polish with a 190px cap.  Qt rendering is
   asserted only where PySide6 exists; the layout math and the
   pure short-name helper run everywhere.
3. GM respect: every pair read 50/Cordial on day one.  Seeded
   varied at career start, deterministic per career seed, existing
   records untouched, and heat decay no longer eats respect.
"""
import importlib.util
import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from game_classes import Team, Player, PlayerPosition, EmailMessage
from game_manager import GameManager
import reputation_system as rs


def team(name, league_name="National Hockey League"):
    t = Team(team_name=name, city=name, division="D", conference="C")
    t.league_name = league_name
    return t


def player(pid):
    p = Player("Star", f"P{pid}", 27, PlayerPosition.CENTER)
    p.id = pid
    p.morale = 50
    return p


def gm(teams):
    g = object.__new__(GameManager)
    g.league = NS(teams=teams, season_year=2026, free_agents=[],
                  free_agent_staff=[], staff_renewal_offers=[],
                  media_fines=[], rivalries=[])
    g.current_date = date(2026, 11, 1)
    g.user_team = teams[0]
    g.news = []
    g.add_news = lambda s: g.news.append(s)
    g.career = NS(press_history=[])
    return g


def presser_msg(n, effect=1):
    qs = [{"question": "q", "answers": [
        {"label": "good", "morale_effect": effect,
         "reaction": "r"}]} for _ in range(n)]
    return EmailMessage(subject="pm", action_type="postmatch_presser",
                        action_data={"questions": qs,
                                     "answered": [False] * n})


class TestInboxPresserTotalCap(unittest.TestCase):
    def test_postmatch_six_questions_cap_at_plus3(self):
        t = team("Alpha")
        p = player(1)
        t.roster = [p]
        g = gm([t])
        m = presser_msg(6)
        t.inbox = NS(messages=[m])
        for qi in range(6):
            g._answer_postmatch_presser(m, qi, 0)
        self.assertEqual(p.morale, 53)  # was 56
        self.assertEqual(m.action_data["presser_morale_applied"], 3)

    def test_postmatch_negative_cap_and_mixed(self):
        t = team("Alpha")
        p = player(2)
        t.roster = [p]
        g = gm([t])
        m = presser_msg(6, effect=-1)
        t.inbox = NS(messages=[m])
        for qi in range(6):
            g._answer_postmatch_presser(m, qi, 0)
        self.assertEqual(p.morale, 47)

    def test_bundle_presser_total_cap(self):
        t = team("Alpha")
        p = player(3)
        t.roster = [p]
        g = gm([t])
        qs = [{"question": "q", "answers": [
            {"label": "good", "morale_effect": 1, "reaction": "r"}]}
            for _ in range(5)]
        m = EmailMessage(subject="gd", action_type="game_day",
                         action_data={"presser": qs,
                                      "presser_answered": [False] * 5})
        t.inbox = NS(messages=[m])
        for qi in range(5):
            g._answer_bundle_presser(m, qi, 0)
        self.assertEqual(p.morale, 53)


class TestManagerPresserLive(unittest.TestCase):
    """The Manager screen's own presser, answered through the screen."""

    def _screen(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        import datetime
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        from native_ui.screens.manager import ManagerScreen
        club = team("Alpha")
        club.roster = [player(i) for i in range(1, 4)]
        game = gm([club])
        game.current_date = datetime.date(2026, 11, 3)
        game.manager_career = NS(press_history=[])
        scr = ManagerScreen(game, NS(show_screen=lambda *_: None))
        scr._user_team = lambda: club
        scr._career = lambda: game.manager_career
        return scr, club, game

    def test_total_cap_refusal_and_next_week(self):
        import datetime
        scr, club, game = self._screen()
        start = [p.morale for p in club.roster]
        good = {"label": "good", "morale_effect": 2, "reaction": "r"}
        qs = [{"question": f"q{i}", "answers": [good]} for i in range(5)]
        scr._presser_questions = lambda focus: list(qs)
        scr._start_presser("game")
        for q in qs:
            scr._answer_presser_question(q, good)
        self.assertEqual([p.morale for p in club.roster],
                         [m + 3 for m in start])
        # Wrapped up by itself after the last question; no second one.
        self.assertTrue(scr._presser["done"])
        self.assertEqual(len(game.manager_career.press_history), 1)
        scr._reset_presser()
        scr._start_presser("game")
        self.assertIsNone(scr._presser)
        scr._answer_presser_question(qs[0], good)
        self.assertEqual([p.morale for p in club.roster],
                         [m + 3 for m in start])
        # One a day kept the room near 100: the press is back in a week.
        game.current_date = datetime.date(2026, 11, 9)
        scr._start_presser("game")
        self.assertIsNone(scr._presser)
        game.current_date = datetime.date(2026, 11, 10)
        scr._start_presser("game")
        self.assertFalse(scr._presser["done"])


class TestManagerPresserSource(unittest.TestCase):
    """And its contract in source."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))),
            "native_ui", "screens", "manager.py")
        with open(path) as f:
            cls.src = f.read()

    def test_no_flat_five(self):
        self.assertNotIn("(5 if total_morale > 0 else -5)", self.src)

    def test_cumulative_cap_and_daily_guard(self):
        self.assertIn("morale_used", self.src)
        self.assertIn("_presser_held_today", self.src)
        self.assertIn('startswith("presser (")', self.src)


class TestHubLeadersLayout(unittest.TestCase):
    def test_short_name(self):
        from native_ui.utils import hub_short_name
        self.assertEqual(hub_short_name("Felix Schulz"), "Felix Schulz")
        self.assertEqual(hub_short_name("Connor McDavid"), "C. McDavid")
        self.assertEqual(hub_short_name("Jean-Gabriel Pageau"),
                         "J. Pageau")
        self.assertEqual(hub_short_name("Ed"), "Ed")
        self.assertEqual(hub_short_name(""), "?")
        # Every shortened name fits the ~72px name slot at 1600px
        # (~11 chars at 12.5px) or elides only the surname tail.
        for n in ("Alexander Ovechkin", "Pierre-Luc Dubois",
                  "Nathan MacKinnon"):
            self.assertLessEqual(len(hub_short_name(n)), 12)

    def test_layout_math_name_slot(self):
        # Panel = 1 of 4 hub columns; body margins 10+10; three
        # sub-columns, spacing 6; row = rank ~8 + spacing 8 +
        # value ~30 (15px bold, 2-3 digits).  No pos widget.
        for hub_w, min_name_px in ((1600, 65), (1280, 40)):
            panel = (hub_w - 32 - 30) / 4
            col = (panel - 20 - 12) / 3
            name_px = col - 8 - 8 - 30
            self.assertGreaterEqual(name_px, min_name_px,
                                    (hub_w, name_px))

    def test_main_window_contract(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "native_ui", "main_window.py")
        with open(path) as f:
            src = f.read()
        self.assertIn("hub_short_name(name", src)
        self.assertIn("vl.ensurePolished()", src)
        # merged hub-themes form: metrics-fixed width, 190 cap
        self.assertIn("vl.fontMetrics().horizontalAdvance(", src)
        self.assertIn("right_text) + 6, right_max)", src)
        self.assertIn("right_max=190", src)
        self.assertIn("contentsRect().width()", src)
        # Approved palette untouched.
        self.assertIn('HUB_HEADER_HUE = "navy"', src)

    @unittest.skipUnless(importlib.util.find_spec("PySide6"),
                         "PySide6 not installed in this VM")
    def test_elide_label_value_whole_at_panel_width(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget
        app = QApplication.instance() or QApplication([])
        from native_ui.main_window import HubPage
        hub = HubPage.__new__(HubPage)
        row = HubPage._hub_row(hub, "Felix Schulz  G",
                               "18 W · 0.907 SV% · 41 GP")
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.addLayout(row)
        host.resize(364, 40)  # panel body at a 1600px hub
        host.show()
        app.processEvents()
        vl = row.itemAt(1).widget()
        self.assertEqual(vl.text(), "18 W · 0.907 SV% · 41 GP")
        host.close()


class TestGmRespectSeeding(unittest.TestCase):
    def _league(self, seed):
        teams = [team("Team%02d" % i) for i in range(32)]
        rivs = []
        n = rs.seed_gm_respect(rivs, teams, seed=seed)
        return teams, rivs, n

    def test_distribution_across_seeds(self):
        for seed in (1, 42, 20261101, 987654321):
            teams, rivs, n = self._league(seed)
            self.assertEqual(n, 496)  # C(32,2)
            league = NS(teams=teams, rivalries=rivs)
            vals = [rs.gm_gm_respect(league, teams[0], t)
                    for t in teams[1:]]
            self.assertGreater(len(set(vals)), 15)  # varied
            self.assertTrue(all(25 <= v <= 85 for v in vals))
            mean = sum(vals) / len(vals)
            self.assertTrue(45 <= mean <= 65, (seed, mean))
            tiers = {rs.respect_tier_label(v) for v in vals}
            self.assertGreaterEqual(len(tiers), 3, (seed, tiers))

    def test_deterministic_per_seed(self):
        _, rivs_a, _ = self._league(42)
        _, rivs_b, _ = self._league(42)
        _, rivs_c, _ = self._league(43)
        key = lambda r: (r["a"], r["b"], r["intensity"])
        self.assertEqual(sorted(map(key, rivs_a)),
                         sorted(map(key, rivs_b)))
        self.assertNotEqual(sorted(map(key, rivs_a)),
                            sorted(map(key, rivs_c)))

    def test_existing_records_untouched_old_save(self):
        teams = [team("Team%02d" % i) for i in range(32)]
        league = NS(teams=teams, rivalries=[])
        # Lived-in pair from dealings, then seeding must not move it.
        rs.record_gm_dealing(league, teams[0], teams[1], 5)
        before = rs.gm_gm_respect(league, teams[0], teams[1])
        rs.seed_gm_respect(league.rivalries, teams, seed=7)
        self.assertEqual(rs.gm_gm_respect(league, teams[0], teams[1]),
                         before)
        # A pair with no record in an old save still reads neutral.
        empty = NS(teams=teams, rivalries=[])
        self.assertEqual(rs.gm_gm_respect(empty, teams[0], teams[1]),
                         50)

    def test_heat_decay_skips_respect(self):
        teams, rivs, _ = self._league(42)
        before = [r["intensity"] for r in rivs]
        rs.decay_rivalries(rivs, years=1)
        self.assertEqual([r["intensity"] for r in rivs], before)
        self.assertEqual(len(rivs), 496)

    def test_ahl_shells_excluded(self):
        teams = [team("Team%02d" % i) for i in range(32)]
        teams += [team("AHL%02d" % i, league_name="American Hockey "
                       "League") for i in range(31)]
        rivs = []
        self.assertEqual(rs.seed_gm_respect(rivs, teams, seed=1), 496)


if __name__ == "__main__":
    unittest.main()
