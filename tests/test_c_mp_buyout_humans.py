#!/usr/bin/env python3
"""G20: the June buyout window in multiplayer.

The window only knew one human club: the host's. A club claimed by a
remote GM (game_classes.is_human_managed) fell into the AI list, so the
AI could buy out a human GM's players without asking, and that GM never
got the interactive "buyout window" decision the host handler
(_mp_buyout_player) answers. The rule in game_classes.is_human_managed
is that AI systems skip every human club, local or remote.
"""
import os
import sys
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import buyout_window as bw
import buyout_math

NHL = "National Hockey League"


def club(name, **kw):
    t = NS(team_name=name, league_name=NHL, id=name.lower(),
           inbox=NS(messages=[]), roster=[], **kw)
    t.inbox.add_message = t.inbox.messages.append
    p = NS(id=f"{name}-1", full_name=f"{name} Anchor", age=33,
           contract=NS(salary=7_000_000, years_remaining=3))
    t.roster.append(p)
    return t


class App:
    def __init__(self, user_team):
        self.user_team = user_team
        self.to_user, self.to_team, self.news = [], [], []

    def send_email_to_user(self, msg):
        self.to_user.append(msg)
        self.user_team.inbox.add_message(msg)

    def send_email_to_team(self, team, msg):
        self.to_team.append((team, msg))
        team.inbox.add_message(msg)

    def add_news(self, line):
        self.news.append(line)


def run(league, app):
    bought = []

    def fake_exec(_league, team, player, season_year=None):
        bought.append((team.team_name, player.id))
        return 1, 1, 1, []

    rows = lambda team, today=None: [(p, p.contract, 70, p.contract.salary)
                         for p in team.roster]
    card = lambda p, c, ovr, hit, today=None: {"player_id": p.id, "name": p.full_name,
                                   "age": p.age, "overall": ovr,
                                   "cap_hit": hit, "years_left": 3,
                                   "buyout_cost": 1, "annual_dead": 1,
                                   "dead_years": 1, "savings_y1": 1,
                                   "dead_weight": True}
    with mock.patch.object(bw, "_candidate_rows", rows), \
            mock.patch.object(bw, "_candidate_card", card), \
            mock.patch.object(bw, "_is_dead_weight", lambda *a: True), \
            mock.patch.object(bw, "_team_space", lambda t: 0), \
            mock.patch.object(bw, "execute_buyout", fake_exec), \
            mock.patch.object(bw, "_record_ledger", lambda *a, **k: None), \
            mock.patch.object(bw, "MIN_Y1_SAVINGS", 0), \
            mock.patch.object(buyout_math, "buyout_schedule",
                              lambda p, today=None: (1, 1, 1, [(0, 0, 3_000_000)])):
        summary = bw.process_buyout_window(
            league, app=app, rng=NS(random=lambda: 0.0))
    return bought, summary


class TestBuyoutWindowHumanClubs(unittest.TestCase):
    def setUp(self):
        self.host = club("Host", is_user_team=True)
        self.remote = club("Remote", is_user_team=False,
                           is_human_managed=True)
        self.ai = club("Robots", is_user_team=False)
        self.league = NS(teams=[self.host, self.remote, self.ai],
                         user_team=self.host, season_year=2026)
        self.app = App(self.host)

    def test_ai_never_buys_out_a_remote_human_club(self):
        bought, _ = run(self.league, self.app)
        teams = {t for t, _ in bought}
        self.assertNotIn("Remote", teams)
        self.assertNotIn("Host", teams)
        self.assertIn("Robots", teams)

    def test_each_human_club_gets_its_own_window(self):
        _, summary = run(self.league, self.app)
        self.assertEqual(
            [m.action_type for m in self.remote.inbox.messages],
            ["buyout_window"])
        self.assertEqual(
            self.remote.inbox.messages[0].action_data["cards"][0]
            ["player_id"], "Remote-1")
        self.assertEqual(
            [m.action_type for m in self.host.inbox.messages],
            ["buyout_window"])
        self.assertEqual(
            self.host.inbox.messages[0].action_data["cards"][0]
            ["player_id"], "Host-1")
        self.assertEqual(self.ai.inbox.messages, [])
        # The remote club's window is not in the host's inbox.
        self.assertEqual(len(self.app.to_user), 1)
        self.assertEqual([t.team_name for t, _ in self.app.to_team],
                         ["Remote"])
        self.assertEqual(summary["user_candidates"], 1)

    def test_single_player_unchanged(self):
        league = NS(teams=[self.host, self.ai], user_team=self.host,
                    season_year=2026)
        bought, summary = run(league, self.app)
        self.assertEqual({t for t, _ in bought}, {"Robots"})
        self.assertEqual(len(self.host.inbox.messages), 1)
        self.assertEqual(summary["user_candidates"], 1)


if __name__ == "__main__":
    unittest.main()
