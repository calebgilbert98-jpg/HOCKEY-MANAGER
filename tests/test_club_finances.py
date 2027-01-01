"""Club Finances (Item 4 vertical slice).

Covers the revenue engine (tickets/pricing/arena capacity/sponsorship/
market size), expenses, board budgets binding (AI spendable + user
signing gate + staff budget), pricing -> attendance/revenue/fan
morale, AI club pricing, monthly accrual + revenue sharing, season
rollover, save/load round-trip (incl. previously unsaved owner/board/
fan state), and league-wide distributions.
"""
import os
import statistics
import sys
import unittest
from datetime import date
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import club_finances as cf
from game_classes import Team

NHL = ["Boston Bruins", "Buffalo Sabres", "Detroit Red Wings",
       "Florida Panthers", "Montreal Canadiens", "Ottawa Senators",
       "Tampa Bay Lightning", "Toronto Maple Leafs", "Carolina Hurricanes",
       "Columbus Blue Jackets", "New Jersey Devils", "New York Islanders",
       "New York Rangers", "Philadelphia Flyers", "Pittsburgh Penguins",
       "Washington Capitals", "Utah Hockey Club", "Chicago Blackhawks",
       "Colorado Avalanche", "Dallas Stars", "Minnesota Wild",
       "Nashville Predators", "St. Louis Blues", "Winnipeg Jets",
       "Anaheim Ducks", "Calgary Flames", "Edmonton Oilers",
       "Los Angeles Kings", "San Jose Sharks", "Seattle Kraken",
       "Vancouver Canucks", "Vegas Golden Knights"]


def make_club(name, payroll=98_000_000, staff_payroll=9_000_000,
              user=False):
    t = Team(name, "City", "Atlantic", "Eastern")
    t.league_name = "National Hockey League"
    t.salary_cap = 104_000_000
    t.roster = [NS(salary=payroll // 23, overall=82,
                   contract=NS(salary=payroll // 23, signing_bonus=0,
                               years_remaining=3),
                   retained_amount=0, is_injured=False)
                for _ in range(23)]
    t.ahl_roster = [NS(salary=200_000, overall=65) for _ in range(20)]
    t.staff = [NS(salary=staff_payroll // 10) for _ in range(10)]
    t.is_user_team = user
    t.fan_sentiment = 60.0
    return t


def make_league(payroll=98_000_000):
    teams = [make_club(n, payroll=payroll) for n in NHL]
    league = NS(teams=teams, season_year=2026)
    for t in teams:
        cf.ensure_finances(t, league)
    return league


def sim_season(league, year=2026):
    opp = league.teams[22]  # St. Louis, median market
    for m in (9, 10, 11, 12, 1, 2, 3, 4, 5, 6):
        y = year if m >= 9 else year + 1
        cf.monthly_tick(league, date(y, m, 1))
        gates = 5 if m == 6 else 4
        for i in range(gates):
            for t in league.teams:
                cf.record_home_gate(t, opp, date(y, m, 3 + i * 6))


class TestMarketsAndPricing(unittest.TestCase):
    def test_market_and_arena_spread(self):
        tor = cf.market_profile(make_club("Toronto Maple Leafs"))
        wpg = cf.market_profile(make_club("Winnipeg Jets"))
        self.assertGreater(tor["market"], 1.4)
        self.assertLess(wpg["market"], 0.7)
        self.assertLess(wpg["capacity"], tor["capacity"])
        # Fictional clubs: stable hash market in range.
        fic = make_club("Harbour City Orcas")
        a, b = cf.market_profile(fic), cf.market_profile(fic)
        self.assertEqual(a, b)
        self.assertTrue(0.6 <= a["market"] <= 1.45)
        self.assertTrue(14500 <= a["capacity"] <= 20000)

    def test_price_elasticity_and_interior_optimum(self):
        t = make_club("St. Louis Blues", user=True)
        cf.ensure_finances(t, season=2026)
        fair = cf.fair_ticket_price(t)
        fills = [cf.expected_fill(t, price=fair * r)
                 for r in (0.7, 0.9, 1.0, 1.2, 1.5, 2.0)]
        self.assertEqual(fills, sorted(fills, reverse=True))
        rev = [f * fair * r for f, r in
               zip(fills, (0.7, 0.9, 1.0, 1.2, 1.5, 2.0))]
        # Revenue optimum is interior: gouging 2x earns less than ~1.2x.
        self.assertLess(rev[-1], rev[3])
        self.assertGreater(rev[3], rev[0])

    def test_pricing_moves_fan_morale(self):
        t = make_club("Boston Bruins", user=True)
        cf.ensure_finances(t, season=2026)
        fair = cf.fair_ticket_price(t)
        out = cf.set_pricing(t, fair * 1.6, 1.4, when=date(2026, 10, 1))
        self.assertLess(out["sentiment_delta"], -3)
        self.assertLess(t.fan_sentiment, 57)
        out = cf.set_pricing(t, fair * 0.8, 0.8, when=date(2026, 11, 1))
        self.assertGreater(out["sentiment_delta"], 0)
        self.assertEqual(len(t.club_finances["price_log"]), 2)

    def test_ai_pricing_near_fair_not_gouge(self):
        league = make_league()
        for t in league.teams:
            fin = t.club_finances
            ratio = fin["ticket_price"] / cf.fair_ticket_price(t, fin)
            self.assertTrue(0.85 <= ratio <= 1.30,
                            f"{t.team_name} ratio {ratio:.2f}")
            self.assertTrue(0.85 <= fin["concessions_index"] <= 1.35)


class TestSeasonEconomics(unittest.TestCase):
    def test_distributions(self):
        league = make_league()
        sim_season(league)
        rows = [cf.season_summary(t) for t in league.teams]
        rev = [r["revenue_total"] for r in rows]
        profit = [r["profit"] for r in rows]
        fills = [r["avg_attendance"] / t.club_finances["capacity"]
                 for r, t in zip(rows, league.teams)]
        # Every club played 41 home gates and accrued 10 months.
        for r, t in zip(rows, league.teams):
            self.assertEqual(r["home_games"], 41)
            self.assertEqual(len(t.club_finances["months_accrued"]), 10)
            self.assertGreater(r["revenue"]["sponsorship"], 0)
            self.assertGreater(r["revenue"]["central_media"], 0)
            self.assertGreater(r["expenses"]["player_payroll"], 0)
        # Spread is real: richest club earns >1.7x the poorest.
        self.assertGreater(max(rev) / min(rev), 1.7)
        # Median club at a $98M payroll: roughly break-even band.
        med = statistics.median(profit)
        self.assertTrue(-15_000_000 < med < 35_000_000, med)
        # Buildings mostly full at AI prices, never empty/full everywhere.
        self.assertTrue(0.80 < statistics.median(fills) < 0.99)
        self.assertTrue(all(0.5 < f <= 1.0 for f in fills))
        # Big markets profit more than small markets at equal payroll.
        by_name = {t.team_name: r for t, r in zip(league.teams, rows)}
        self.assertGreater(by_name["Toronto Maple Leafs"]["profit"],
                           by_name["Winnipeg Jets"]["profit"] + 40_000_000)

    def test_gate_idempotent_and_playoff_premium(self):
        home = make_club("Toronto Maple Leafs")
        away = make_club("Boston Bruins")
        cf.ensure_finances(home, season=2026)
        g1 = cf.record_home_gate(home, away, date(2026, 10, 10))
        g2 = cf.record_home_gate(home, away, date(2026, 10, 10))
        self.assertIsNotNone(g1)
        self.assertIsNone(g2)  # no double-book
        self.assertEqual(home.club_finances["ledger"]["home_games"], 1)
        po = cf.record_home_gate(home, away, date(2027, 4, 20),
                                 playoff=True)
        self.assertGreater(po["ticket_price"], g1["ticket_price"])
        self.assertEqual(
            home.club_finances["ledger"]["playoff_home_games"], 1)

    def test_monthly_tick_idempotent_and_sharing(self):
        league = make_league()
        tor = league.teams[7]
        cf.record_home_gate(tor, league.teams[0], date(2026, 9, 25),
                            preseason=True)
        self.assertEqual(cf.monthly_tick(league, date(2026, 10, 1)), 32)
        cash_after = tor.club_finances["cash"]
        self.assertEqual(cf.monthly_tick(league, date(2026, 10, 15)), 0)
        self.assertEqual(tor.club_finances["cash"], cash_after)
        # Pool was distributed (some club booked sharing revenue) and
        # contributions reset.
        self.assertTrue(any(
            t.club_finances["ledger"]["revenue"]["revenue_sharing"] > 0
            for t in league.teams))
        self.assertTrue(all(t.club_finances["pool_contrib_mtd"] == 0
                            for t in league.teams))
        # July is not an accrual month.
        self.assertEqual(cf.monthly_tick(league, date(2027, 7, 1)), 0)

    def test_rollover_archives_and_rebudgets(self):
        league = make_league()
        sim_season(league)
        sponsor_before = {t.team_name: dict(t.club_finances["sponsorship"])
                          for t in league.teams}
        cf.rollover_league(league, 2027)
        for t in league.teams:
            fin = t.club_finances
            self.assertEqual(fin["season"], 2027)
            self.assertEqual(len(fin["history"]), 1)
            self.assertEqual(fin["history"][0]["season"], 2026)
            self.assertEqual(fin["ledger"]["home_games"], 0)
            self.assertEqual(fin["months_accrued"], [])
            self.assertEqual(fin["board"]["season"], 2027)
            # Sponsorship either ticked down or renewed.
            s = fin["sponsorship"]
            self.assertGreater(s["annual"], 0)
            self.assertGreaterEqual(s["years_left"], 1)
            if sponsor_before[t.team_name]["years_left"] > 1:
                self.assertEqual(
                    s["years_left"],
                    sponsor_before[t.team_name]["years_left"] - 1)


class TestBoardBudgetsBind(unittest.TestCase):
    def test_budget_spread(self):
        league = make_league()
        budgets = {t.team_name: t.player_budget for t in league.teams}
        # Big market clamped at 1.12x cap; small market near the floor.
        self.assertEqual(budgets["Toronto Maple Leafs"],
                         int(104_000_000 * 1.12))
        self.assertLess(budgets["Winnipeg Jets"], 90_000_000)
        self.assertGreaterEqual(budgets["Winnipeg Jets"],
                                int(104_000_000 * 0.75) + 2_500_000)
        self.assertGreater(budgets["Toronto Maple Leafs"]
                           - budgets["Winnipeg Jets"], 25_000_000)
        staff = {t.team_name: t.staff_budget for t in league.teams}
        self.assertGreater(staff["Toronto Maple Leafs"],
                           staff["Winnipeg Jets"])

    def test_ai_spendable_capped_by_board(self):
        from ai_team_management import AITeamManager
        mgr = AITeamManager.__new__(AITeamManager)
        league = make_league()
        wpg = [t for t in league.teams
               if t.team_name == "Winnipeg Jets"][0]
        # Committed ~$102M vs board ~$80M: no room to add.
        self.assertLess(cf.board_room(wpg), 0)
        self.assertLessEqual(mgr._spendable(wpg, None), cf.board_room(wpg))
        tor = [t for t in league.teams
               if t.team_name == "Toronto Maple Leafs"][0]
        self.assertGreater(cf.board_room(tor), 10_000_000)

    def test_user_signing_gate(self):
        from game_manager import GameManager
        gm = GameManager.__new__(GameManager)
        team = make_club("Winnipeg Jets", user=True)
        league = NS(teams=[team], season_year=2026,
                    salary_cap_system=None)
        cf.ensure_finances(team, league)
        gm.league = league
        gm.user_team = team
        gm.career = None
        gm.mp_host = None
        player = NS(full_name="Test Player", salary=5_000_000,
                    contract=NS(salary=5_000_000, signing_bonus=0,
                                years_remaining=1),
                    retained_amount=0)
        # Over board budget already: a $5M addition is refused, with
        # the board numbers named.
        ok, msg = gm._validate_contract_terms(player, 5_000_000, 3)
        self.assertFalse(ok)
        self.assertIn("board's player budget", msg)
        # League-minimum filler still signs (roster completion).
        ok, msg = gm._validate_contract_terms(player, 850_000, 1)
        self.assertTrue(ok, msg)
        # A rich club can sign the same deal.
        rich = make_club("Toronto Maple Leafs", payroll=80_000_000,
                         user=True)
        cf.ensure_finances(rich, league)
        gm.user_team = rich
        ok, msg = gm._validate_contract_terms(player, 5_000_000, 3)
        self.assertTrue(ok, msg)


class TestSaveLoad(unittest.TestCase):
    def test_team_round_trip(self):
        from save_load_system import GameSaveManager
        mgr = GameSaveManager.__new__(GameSaveManager)
        team = make_club("Ottawa Senators", user=True)
        team.roster, team.ahl_roster, team.prospects = [], [], []
        league = NS(teams=[team], season_year=2026)
        cf.ensure_finances(team, league)
        cf.set_pricing(team, 95.0, 1.10, when=date(2026, 10, 1))
        cf.record_home_gate(team, make_club("Boston Bruins"),
                            date(2026, 10, 10))
        team.bonus_spent = 3_000_000
        team.board_confidence = 55.0
        data = mgr._serialize_team(team)
        restored = mgr._restore_team(data)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.club_finances["ticket_price"], 95.0)
        self.assertEqual(restored.club_finances["cash"],
                         team.club_finances["cash"])
        self.assertEqual(restored.club_finances["ledger"]["home_games"], 1)
        self.assertEqual(restored.player_budget, team.player_budget)
        self.assertEqual(restored.staff_budget, team.staff_budget)
        self.assertEqual(restored.bonus_spent, 3_000_000)
        self.assertEqual(restored.board_confidence, 55.0)
        self.assertEqual(restored.fan_sentiment, team.fan_sentiment)
        # Snapshot does not alias live state.
        data["club_finances"]["cash"] = -999
        self.assertNotEqual(team.club_finances["cash"], -999)

    def test_old_save_backfills(self):
        from save_load_system import GameSaveManager
        mgr = GameSaveManager.__new__(GameSaveManager)
        team = make_club("Buffalo Sabres")
        team.roster, team.ahl_roster, team.prospects = [], [], []
        data = mgr._serialize_team(team)
        for k in ("club_finances", "player_budget", "bonus_spent",
                  "board_confidence", "fan_sentiment"):
            data.pop(k, None)
        restored = mgr._restore_team(data)
        self.assertIsNotNone(restored)
        fin = cf.ensure_finances(restored, season=2026)
        self.assertIsNotNone(fin)
        self.assertGreater(restored.player_budget, 0)


class TestScreen(unittest.TestCase):
    def test_finances_tab_renders_and_applies_pricing(self):
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from native_ui.screens.club_finances_tab import ClubFinancesTab
        league = make_league()
        user = league.teams[7]
        user.is_user_team = True
        sim_season(league)
        game = NS(game_manager=NS(league=league, user_team=user,
                                  current_date=date(2027, 3, 1)),
                  user_team=user, league=league)
        tab = ClubFinancesTab(game)
        tab.resize(1400, 900)
        tab.refresh(user)
        app.processEvents()
        self.assertIn("$", tab._tiles["cash"][0].text())
        self.assertEqual(tab._league_table.rowCount(), 32)
        self.assertGreater(tab._pl_table.rowCount(), 10)
        tab._price_spin.setValue(150.0)
        tab._apply_pricing()
        self.assertEqual(user.club_finances["ticket_price"], 150.0)
        self.assertIn("Applied", tab._price_result.text())


if __name__ == "__main__":
    unittest.main()
