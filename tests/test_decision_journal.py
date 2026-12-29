"""Decision journal + audit + homegrown (Item 2 vertical slice).

Covers the real funnels (coach request_role, draft
persist_draft_grades, rfa _sign_player, save serialize helper),
audit arithmetic (trade win/loss, pick resolution, draft
steal/bust/too-early, signing value), backfill honesty, pending
drain, homegrown timeline, and the native screen offscreen.
"""
import json
import os
import random
import sys
import unittest
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import decision_journal as dj


def player(pid, name, pos="C", age=25, ovr=80, hist=None, stats=None,
           drafted_by="", drafted_year=0, draft_overall=0):
    st = NS(games_played=0, goals=0, assists=0, wins=0, losses=0,
            shutouts=0, saves=0, shots_against=0, goals_against=0)
    if stats:
        for k, v in stats.items():
            setattr(st, k, v)
    return NS(id=pid, full_name=name, age=age,
              primary_position=NS(value=pos), potential_grade="B",
              contract=NS(salary=5_000_000, years_remaining=3),
              salary=5_000_000, season_history=hist or [], stats=st,
              drafted_by=drafted_by, drafted_year=drafted_year,
              draft_overall=draft_overall, farm_history=[],
              career_accolades=[], happiness=70,
              overall_rating=lambda o=ovr: o)


def team(name, roster=None, user=False):
    return NS(team_name=name, roster=roster or [], ahl_roster=[],
              prospects=[], staff=[], wins=10, losses=5, ot_losses=2,
              is_user_team=user, line_control="coach")


def league(teams, season=2030):
    return NS(teams=teams, season_year=season, free_agents=[],
              draft_prospects=[], draft_history={}, retired_players=[],
              decision_journal=[])


class TestRecordersAndAudit(unittest.TestCase):
    def test_trade_audit_win_and_pick_resolution(self):
        star = player(1, "Star Winger", "LW",
                      hist=[{"season": 2027, "team": "BBB", "gp": 80,
                             "g": 30, "a": 40}])
        plug = player(2, "Plug Centre",
                      hist=[{"season": 2027, "team": "AAA", "gp": 60,
                             "g": 5, "a": 5}])
        a, b = team("Aces", [plug], user=True), team("Bears", [star])
        lg = league([a, b], season=2027)
        pick = NS(year=2028, round=1, original_team="Aces",
                  current_team="Bears", projected_overall=12,
                  overall_pick=12, protection="")
        dj.record_trade(lg, a, b, [plug, pick], [star],
                        date_str="2027-02-01",
                        summary="Aces acquire Star Winger.")
        # Years pass: star produces, plug fades, pick becomes a regular.
        lg.season_year = 2031
        star.season_history += [
            {"season": y, "team": "AAA", "gp": 80, "g": 35, "a": 45}
            for y in (2028, 2029, 2030)]
        plug.season_history += [
            {"season": 2028, "team": "BBB", "gp": 40, "g": 3, "a": 4}]
        kid = player(3, "Drafted Kid", "LD",
                     hist=[{"season": 2030, "team": "BBB", "gp": 70,
                            "g": 5, "a": 20}])
        b.roster = [plug, kid]
        a.roster = [star]
        lg.draft_history = {"2028": [
            {"overall": 12, "round": 1, "team": "Bears",
             "player_id": "3", "name": "Drafted Kid", "pos": "LD",
             "age": 18}]}
        entry = dj.entries(lg, kind="trade")[0]
        audit = dj.audit_entry(entry, lg, user_team="Aces")
        self.assertEqual(audit["grade"], "WIN")
        self.assertGreater(audit["in_score"], audit["out_score"] * 2)
        pick_row = [r for r in audit["rows"]
                    if r["name"].startswith("2028")][0]
        self.assertEqual(pick_row["resolved_name"], "Drafted Kid")
        self.assertIn("70 GP", pick_row["since_text"])
        # Perspective flips for the other club.
        audit_b = dj.audit_entry(entry, lg, user_team="Bears")
        self.assertEqual(audit_b["grade"], "LOSS")

    def test_draft_audit_grades(self):
        steal = player(10, "Late Steal", "RW",
                       hist=[{"season": y, "team": "AAA", "gp": 80,
                              "g": 20, "a": 30}
                             for y in range(2026, 2031)])
        bust = player(11, "Top Bust", "C")
        fresh = player(12, "Fresh Pick", "C")
        a = team("Aces", [steal, bust, fresh], user=True)
        lg = league([a], season=2031)
        for ov, p, yr in ((150, steal, 2025), (2, bust, 2025),
                          (9, fresh, 2030)):
            dj.record(lg, "draft", date=f"{yr}-06-30", season=yr,
                      team="Aces", actor="league",
                      title=f"#{ov} {p.full_name}",
                      assets=[dj.player_asset(p, "in")],
                      context={"source": "test", "overall": ov,
                               "round": (ov - 1) // 32 + 1})
        grades = {}
        for e in dj.entries(lg, kind="draft"):
            grades[e["title"]] = dj.audit_entry(
                e, lg, user_team="Aces")["grade"]
        self.assertEqual(grades["#150 Late Steal"], "STEAL")
        self.assertEqual(grades["#2 Top Bust"], "BUST (so far)")
        self.assertEqual(grades["#9 Fresh Pick"], "TOO EARLY")
        self.assertGreater(dj.expected_gp(1), dj.expected_gp(100))

    def test_signing_audit_value_and_overpay(self):
        cheap = player(20, "Cheap Gem", "LW",
                       hist=[{"season": 2029, "team": "AAA", "gp": 80,
                              "g": 25, "a": 35}])
        pricey = player(21, "Pricey Bust", "C",
                        hist=[{"season": 2029, "team": "AAA", "gp": 50,
                               "g": 4, "a": 6}])
        a = team("Aces", [cheap, pricey], user=True)
        lg = league([a], season=2028)
        dj.record_signing(lg, a, cheap, 1_200_000, 3,
                          date="2028-07-01", source="test", actor="user")
        dj.record_signing(lg, a, pricey, 11_000_000, 7,
                          date="2028-07-01", source="test", actor="user",
                          asking=12_000_000)
        lg.season_year = 2030
        # Snapshots were taken with history already present; add the
        # post-signing production on top.
        cheap.season_history.append(
            {"season": 2030, "team": "AAA", "gp": 80, "g": 25, "a": 35})
        pricey.season_history.append(
            {"season": 2030, "team": "AAA", "gp": 50, "g": 4, "a": 6})
        grades = {e["title"]: dj.audit_entry(e, lg, user_team="Aces")
                  for e in dj.entries(lg, kind="signing")}
        self.assertIn(grades["Aces sign Cheap Gem"]["grade"],
                      ("VALUE", "GOOD VALUE"))
        self.assertEqual(grades["Aces sign Pricey Bust"]["grade"],
                         "OVERPAY")
        self.assertIn("/pt", grades["Aces sign Pricey Bust"]["verdict"])

    def test_coach_request_funnel_journals_both_outcomes(self):
        from coach_role_requests import request_role
        kid = player(30, "Kid", "LW", age=21, ovr=78)
        a = team("Aces", [kid], user=True)
        lg = league([a], season=2028)
        coach = NS(full_name="Coach Agree", adaptability=90,
                   man_management=90, controversy=10, gm_trust=90)
        out = request_role(coach, a, kid, "top6", random.Random(1),
                           journal_anchor=lg, date_str="2028-11-01")
        self.assertTrue(out["listened"])
        entries = dj.entries(lg, kind="coach")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["context"]["role"], "top6")
        self.assertTrue(entries[0]["context"]["listened"])
        audit = dj.audit_entry(entries[0], lg, user_team="Aces")
        self.assertEqual(audit["grade"], "AGREED")
        # AI ask with no league anchor -> team pending -> drained.
        vet = player(31, "Vet", "C", ovr=55)
        b = team("Bears", [vet])
        lg.teams.append(b)
        hard = NS(full_name="Coach Hard", adaptability=0,
                  man_management=0, controversy=100, gm_trust=0)
        out2 = request_role(hard, b, vet, "pp1", random.Random(1))
        self.assertFalse(out2["listened"])
        self.assertEqual(len(dj.entries(lg, kind="coach")), 2)
        refused = [e for e in dj.entries(lg, kind="coach")
                   if e["team"] == "Bears"][0]
        self.assertEqual(dj.audit_entry(refused, lg)["grade"],
                         "REFUSED")

    def test_draft_persist_funnel_idempotent(self):
        from draft_night import persist_draft_grades
        p1 = player(40, "First Overall", "C", age=18)
        p2 = player(41, "Second Overall", "LD", age=18)
        lg = league([team("Aces", [], True), team("Bears")], season=2028)
        picks = [("Aces", 1, p1), ("Bears", 2, p2)]
        persist_draft_grades(lg, 2028, picks)
        persist_draft_grades(lg, 2028, picks)  # re-persist: no dupes
        drafts = dj.entries(lg, kind="draft")
        self.assertEqual(len(drafts), 2)
        self.assertEqual(drafts[0]["title"], "#1 First Overall")
        self.assertEqual(p1.drafted_by, "Aces")

    def test_rfa_signing_funnel_journals(self):
        from rfa_system import _sign_player
        p = player(50, "RFA Kid", "RW", age=23)
        p.contract = NS(salary=900_000, signing_bonus=0,
                        years_remaining=0, pending_extension_salary=0,
                        pending_extension_years=0,
                        pending_extension_base_salary=0)
        a = team("Aces", [p], user=True)
        lg = league([a], season=2028)
        ok = _sign_player(a, p, 4_500_000, 4, league=lg,
                          source="test:rfa")
        self.assertTrue(ok)
        signings = dj.entries(lg, kind="signing")
        self.assertEqual(len(signings), 1)
        self.assertEqual(signings[0]["context"]["aav"], 4_500_000)
        # Refused terms journal nothing.
        self.assertFalse(_sign_player(a, p, -5, 4, league=lg))
        self.assertEqual(len(dj.entries(lg, kind="signing")), 1)

    def test_backfill_honest_and_deduped(self):
        lg = league([team("Aces", [], True)], season=2030)
        lg.draft_history = {"2026": [
            {"overall": 5, "round": 1, "team": "Aces",
             "player_id": "60", "name": "Old Pick", "pos": "C",
             "age": 18}]}
        gm = NS(trade_history=[NS(
            date="2026-02-01", team_a="Aces", team_b="Bears",
            a_gave=["Old Guy"], b_gave=["New Guy"],
            summary="Aces acquire New Guy.")])
        added = dj.ensure_backfill(lg, gm)
        self.assertEqual(added, 2)
        self.assertEqual(dj.ensure_backfill(lg, gm), 0)
        for e in dj.entries(lg):
            self.assertTrue(e["context"]["source"].startswith("backfill:"))
        # Plain data: the whole journal JSON-serializes for saves.
        json.dumps(lg.decision_journal)

    def test_save_serialize_helper_drains_pending(self):
        from save_load_system import GameSaveManager as SaveLoadManager
        mgr = SaveLoadManager.__new__(SaveLoadManager)
        kid = player(70, "Pending Kid", "LW")
        a = team("Aces", [kid], user=True)
        lg = league([a], season=2028)
        dj.record_coach_request(None, a, NS(full_name="Coach"), kid,
                                "pp1", True)
        data = mgr._serialize_decision_journal(lg)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["kind"], "coach")
        json.dumps(data)


class TestHomegrown(unittest.TestCase):
    def test_timeline_drafted_to_nhl(self):
        kid = player(80, "Homegrown Hero", "C", age=23,
                     drafted_by="Aces", drafted_year=2026,
                     draft_overall=14,
                     hist=[{"season": 2029, "team": "AAA", "gp": 75,
                            "g": 20, "a": 30},
                           {"season": 2030, "team": "AAA", "gp": 80,
                            "g": 28, "a": 40}])
        kid.farm_history = [{"season": 2027, "league": "AHL", "gp": 65,
                             "g": 18, "a": 25}]
        gone = player(81, "Traded Away", "LD", drafted_by="Aces",
                      drafted_year=2025, draft_overall=40,
                      hist=[{"season": 2030, "team": "BBB", "gp": 70,
                             "g": 4, "a": 15}])
        a, b = team("Aces", [kid], user=True), team("Bears", [gone])
        lg = league([a, b], season=2031)
        dj.record_draft_class(lg, 2026, [("Aces", 14, kid)])
        rows = dj.homegrown(lg, None, "Aces")
        names = {r["name"]: r for r in rows}
        self.assertIn("Homegrown Hero", names)
        self.assertIn("Traded Away", names)
        hero = names["Homegrown Hero"]
        self.assertEqual(hero["status"], "NHL roster (homegrown core)")
        self.assertEqual(hero["gp"], 155)
        tl = " | ".join(hero["timeline"])
        self.assertIn("Drafted #14", tl)
        self.assertIn("AHL: 65 GP", tl)
        self.assertIn("NHL debut", tl)
        self.assertIn("moved on", names["Traded Away"]["status"])


try:
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    _QT = True
except Exception:
    _QT = False


@unittest.skipUnless(_QT, "PySide6 absent")
class TestScreen(unittest.TestCase):
    def test_screen_journal_audit_homegrown_and_links(self):
        app = QApplication.instance() or QApplication([])
        kid = player(90, "Screen Kid", "C", age=22,
                     drafted_by="Aces", drafted_year=2027,
                     draft_overall=8,
                     hist=[{"season": 2030, "team": "AAA", "gp": 80,
                            "g": 30, "a": 40}])
        star = player(91, "Screen Star", "LW",
                      hist=[{"season": 2030, "team": "AAA", "gp": 80,
                             "g": 40, "a": 50}])
        plug = player(92, "Screen Plug", "C")
        a = team("Aces", [kid, star], user=True)
        a.wins, a.losses, a.ot_losses = 30, 10, 4
        b = team("Bears", [plug])
        lg = league([a, b], season=2028)
        dj.record_trade(lg, a, b, [plug], [star],
                        date_str="2028-02-01", summary="Aces get Star.")
        dj.record_draft_class(lg, 2027, [("Aces", 8, kid)])
        dj.record_signing(lg, a, star, 9_000_000, 6,
                          date="2028-07-01", source="test", actor="user")
        lg.season_year = 2031
        game = NS(game_manager=NS(league=lg, user_team=a,
                                  current_date="2031-01-15",
                                  trade_history=[]),
                  user_team=a, league=lg)
        opened = []
        mw = NS(show_player=lambda p: opened.append(p.full_name),
                open_team=lambda n: opened.append("team:" + n))
        from native_ui.screens.decision_journal import \
            DecisionJournalScreen
        screen = DecisionJournalScreen(game, mw)
        screen.resize(1400, 850)
        screen.show()
        screen.refresh()
        app.processEvents()
        self.assertEqual(screen._tabs.count(), 3)
        self.assertGreaterEqual(screen._journal_table.rowCount(), 3)
        self.assertGreaterEqual(screen._audit_table.rowCount(), 2)
        self.assertGreaterEqual(screen._home_table.rowCount(), 1)
        # Detail pane shows a verdict; name hyperlink opens profile.
        screen._journal_table.selectRow(0)
        app.processEvents()
        labels = [w.text() for w in screen.findChildren(QLabel)]
        self.assertTrue(any("since:" in t for t in labels), labels[:5])
        links = [w for w in screen.findChildren(QPushButton)
                 if w.text() in ("Screen Star", "Screen Kid",
                                 "Screen Plug", "Aces", "Bears")]
        self.assertTrue(links)
        links[0].click()
        self.assertTrue(opened)
        # Scope filter: All clubs still shows the rows.
        screen._journal_scope.setCurrentText("All clubs")
        app.processEvents()
        self.assertGreaterEqual(screen._journal_table.rowCount(), 3)
        screen.close()


if __name__ == "__main__":
    unittest.main()
