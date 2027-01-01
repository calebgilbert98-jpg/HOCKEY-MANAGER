#!/usr/bin/env python3
"""G20: a league fine on a human club, answered in multiplayer.

Before this fix the media_fine_response decision had no MP path at
all (BETA_RELEASE_GATE G20: "media-fine has no MP handler"):

* a remote GM's appeal/accept ran media_engine.resolve_fine_appeal on
  the client's snapshot, so the next state sync wiped it and the host's
  ledger never heard the answer;
* headlines.deliver copied the appealable message into EVERY human
  GM's inbox, so another club's GM (the host included) got Appeal /
  Accept buttons for a fine that was not theirs, and could answer it.

These tests drive the real host handler with the acting club NOT the
host's user_team, exactly as a remote client's action arrives, and the
real client routing with a fake wire.
"""
import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from game_classes import Team, EmailMessage
from game_manager import GameManager
import headlines
import media_engine
from multiplayer import protocol as P

FINE_DATE = date(2026, 11, 3)


class _Inbox:
    def __init__(self):
        self.messages = []

    def add_message(self, m):
        self.messages.append(m)
        return True


def team(name):
    t = Team(team_name=name, city=name, division="D", conference="C")
    t.roster = []
    t.inbox = _Inbox()
    return t


def ledger_row(team_name="Alpha", name="Joe Hitter", amount=5000):
    return {"date": FINE_DATE.isoformat(), "name": name,
            "team": team_name, "amount": amount, "reason": "officials"}


def host(teams, claimed=("Alpha",)):
    """Host GameManager; teams[0] is the host's club, the others are
    claimed by remote clients."""
    g = object.__new__(GameManager)
    g.league = NS(teams=teams, season_year=2026, free_agents=[],
                  media_fines=[ledger_row()])
    g.current_date = FINE_DATE
    g.user_team = teams[0]
    g.news_log = []
    g.game_manager = None
    g.mp_host = NS(claimed_teams=lambda: list(claimed))
    g.mp_client = None
    g.add_news = lambda line: g.news_log.append(line)
    return g


def fine_msg(team_name="Alpha", amount=5000):
    m = headlines.make_headline(
        "media_fine", FINE_DATE, name="Joe Hitter", team=team_name,
        amount=amount, reason="officials", appealable=True)
    assert m.action_type == "media_fine_response"
    return m


class TestDeliveryOnlyFinedClubAnswers(unittest.TestCase):
    def test_only_the_fined_club_gets_the_decision(self):
        h, a = team("Host"), team("Alpha")
        g = host([h, a])
        spec = {"kind": "media_fine", "name": "Joe Hitter", "team": "Alpha",
                "amount": 5000, "reason": "officials", "appealable": True}
        self.assertTrue(headlines.deliver_spec(g, spec))
        self.assertEqual(len(a.inbox.messages), 1)
        self.assertEqual(len(h.inbox.messages), 1)
        self.assertEqual(a.inbox.messages[0].action_type,
                         "media_fine_response")
        self.assertEqual(a.inbox.messages[0].action_data["fine_team"],
                         "Alpha")
        # The host GM reads the headline but has nothing to answer.
        self.assertIsNone(h.inbox.messages[0].action_type)
        self.assertFalse(h.inbox.messages[0].action_data)

    def test_single_player_fine_keeps_its_decision(self):
        h = team("Host")
        g = host([h], claimed=())
        spec = {"kind": "media_fine", "name": "Joe Hitter", "team": "Host",
                "amount": 5000, "reason": "officials", "appealable": True}
        self.assertTrue(headlines.deliver_spec(g, spec))
        self.assertEqual(h.inbox.messages[0].action_type,
                         "media_fine_response")

    def test_other_headlines_unchanged(self):
        h, a = team("Host"), team("Alpha")
        g = host([h, a])
        spec = {"kind": "media_fine", "name": "Joe Hitter", "team": "Beta",
                "amount": 5000, "reason": "officials"}
        self.assertTrue(headlines.deliver_spec(g, spec))
        self.assertEqual(len(h.inbox.messages), 1)
        self.assertEqual(len(a.inbox.messages), 1)


def remote_setup():
    h, a = team("Host"), team("Alpha")
    g = host([h, a])
    m, dup = fine_msg(), fine_msg()
    a.inbox.messages = [m, dup]
    return g, a, m, dup


class TestHostHandler(unittest.TestCase):
    def test_remote_accept_reaches_host_ledger_once(self):
        g, a, m, dup = remote_setup()
        ok, outcome = g._mp_media_fine_answer(
            {"message_id": m.id, "choice": "accept"}, a, None)
        self.assertTrue(ok)
        row = g.league.media_fines[0]
        self.assertEqual(row["status"], "accepted")
        self.assertEqual(row["amount"], 5000)
        self.assertTrue(m.action_done and dup.action_done)
        self.assertEqual(m.action_data["outcome"], outcome)
        self.assertTrue(dup.action_data["responded"])
        # Replay and the duplicate copy cannot re-roll it as an appeal.
        for mid in (m.id, dup.id):
            ok, _ = g._mp_media_fine_answer(
                {"message_id": mid, "choice": "appeal"}, a, None)
            self.assertFalse(ok)
        self.assertEqual(row["status"], "accepted")
        self.assertEqual(row["amount"], 5000)

    def test_remote_appeal_reduced_is_recorded_on_host(self):
        g, a, m, dup = remote_setup()
        with mock.patch("media_engine._appeal_won", return_value=True):
            ok, outcome = g._mp_media_fine_answer(
                {"message_id": m.id, "choice": "appeal"}, a, None)
        self.assertTrue(ok)
        row = g.league.media_fines[0]
        self.assertEqual(row["status"], "reduced")
        self.assertEqual(row["amount"], 2500)
        self.assertEqual(row["original_amount"], 5000)
        self.assertIn("2,500", outcome)
        self.assertEqual(dup.action_data["fine_amount"], 2500)

    def test_forged_id_mutates_nothing(self):
        g, a, m, dup = remote_setup()
        ok, _ = g._mp_media_fine_answer(
            {"message_id": "forged", "choice": "accept"}, a, None)
        self.assertFalse(ok)
        self.assertNotIn("status", g.league.media_fines[0])
        self.assertFalse(m.action_done)

    def test_bad_choice_mutates_nothing(self):
        g, a, m, dup = remote_setup()
        ok, _ = g._mp_media_fine_answer(
            {"message_id": m.id, "choice": "delete"}, a, None)
        self.assertFalse(ok)
        self.assertFalse(m.action_done)
        self.assertNotIn("status", g.league.media_fines[0])

    def test_message_naming_another_club_is_not_authorization(self):
        h, a, b = team("Host"), team("Alpha"), team("Beta")
        g = host([h, a, b], claimed=("Alpha", "Beta"))
        # A stale pre-fix copy of Alpha's fine sitting in Beta's inbox.
        stale = fine_msg("Alpha")
        b.inbox.messages = [stale]
        ok, _ = g._mp_media_fine_answer(
            {"message_id": stale.id, "choice": "accept"}, b, None)
        self.assertFalse(ok)
        self.assertFalse(stale.action_done)
        self.assertNotIn("status", g.league.media_fines[0])

    def test_wrong_type_message_is_not_authorization(self):
        g, a, m, dup = remote_setup()
        m.action_type = "arbitration_walkaway"
        ok, _ = g._mp_media_fine_answer(
            {"message_id": m.id, "choice": "accept"}, a, None)
        self.assertFalse(ok)
        self.assertNotIn("status", g.league.media_fines[0])

    def test_host_gm_cannot_answer_a_remote_clubs_fine(self):
        # The host's own inbox screen calls resolve_fine_appeal with the
        # host GameManager; a stale appealable copy of Alpha's fine there
        # must not resolve it.
        g, a, m, dup = remote_setup()
        stale = fine_msg("Alpha")
        out = media_engine.resolve_fine_appeal(
            g, stale.action_data, "accept")
        self.assertEqual(out, media_engine.FINE_NOT_YOURS)
        self.assertNotIn("status", g.league.media_fines[0])
        self.assertFalse(stale.action_data.get("responded"))


class TestDispatch(unittest.TestCase):
    def test_verb_is_supported_and_routed_to_handler(self):
        self.assertIn("media_fine_answer", P.SUPPORTED_ACTIONS)
        g, a, m, dup = remote_setup()
        ok, _ = g._apply_multiplayer_action(
            "media_fine_answer",
            {"team_id": "Alpha", "message_id": m.id, "choice": "accept"},
            None)
        self.assertTrue(ok)
        self.assertEqual(g.league.media_fines[0]["status"], "accepted")


class TestClientRouting(unittest.TestCase):
    def client(self):
        a = team("Alpha")
        g = object.__new__(GameManager)
        g.league = NS(teams=[a], media_fines=[ledger_row()])
        g.user_team = a
        g.mp_host = None
        g.sent = []
        g.mp_client = NS(send_action=lambda act, p: g.sent.append((act, p)))
        g.add_news = lambda line: None
        m = fine_msg()
        a.inbox.messages = [m]
        return g, a, m

    def test_client_answer_goes_to_host_and_not_local_ledger(self):
        g, a, m = self.client()
        out = media_engine.resolve_fine_appeal(g, m.action_data, "appeal")
        self.assertEqual(out, media_engine.FINE_ANSWER_SENT)
        self.assertEqual(g.sent, [("media_fine_answer", {
            "message_id": m.id, "choice": "appeal", "team_id": "Alpha"})])
        # The client's snapshot ledger is the host's to change.
        self.assertNotIn("status", g.league.media_fines[0])
        # A second click does not send twice.
        media_engine.resolve_fine_appeal(g, m.action_data, "accept")
        self.assertEqual(len(g.sent), 1)

    def test_client_finds_message_from_a_copied_data_dict(self):
        # sim_to_date and the assistant GM pass the message's data; the
        # route still names the right message.
        g, a, m = self.client()
        media_engine.resolve_fine_appeal(g, dict(m.action_data), "accept")
        self.assertEqual(g.sent[0][1]["message_id"], m.id)
        self.assertEqual(g.sent[0][1]["choice"], "accept")


if __name__ == "__main__":
    unittest.main()
