#!/usr/bin/env python3
"""SP inbox decision one-shot guards.

The inbox screen hides buttons once a decision is spent, but the
engine entry points are also reached by the Assistant GM delegate,
sim-to-date, duplicate/stale message copies and double-clicks. Each
test pins a proven repeat/flip exploit: resolving the same decision
twice (or flipping it) must apply its effect exactly once, with the
guard state persisted on the message (action_done / decided /
answered) so a save/reload cannot re-arm it.
"""
import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from game_classes import Team, Player, PlayerPosition, EmailMessage
from game_manager import GameManager


def team(name):
    return Team(team_name=name, city=name, division="D", conference="C")


def player(pid, salary=5_000_000, years=3, age=27):
    p = Player("Star", f"P{pid}", age, PlayerPosition.CENTER)
    p.id = pid
    p.morale = 50
    p.leadership = 50
    p.contract.salary = salary
    p.contract.years_remaining = years
    return p


def gm(teams, fas=None):
    g = object.__new__(GameManager)
    g.league = NS(teams=teams, season_year=2026,
                  free_agents=list(fas or []), free_agent_staff=[],
                  staff_renewal_offers=[], media_fines=[])
    g.current_date = date(2026, 11, 1)
    g.user_team = teams[0]
    g.news = []
    g.add_news = lambda s: g.news.append(s)
    g.career = NS(press_history=[])
    return g


def msg(at, data, subject="Decision"):
    return EmailMessage(subject=subject, action_type=at,
                        action_data=data)


PRESSER_Q = [{"question": "q", "answers": [
    {"label": "good", "morale_effect": 1, "reaction": "r"}]}]


class TestPresserBundle(unittest.TestCase):
    def _bundle(self):
        t = team("Alpha")
        p = player(1)
        t.roster = [p]
        g = gm([t])
        m = msg("game_day", {
            "presser": [dict(q) for q in PRESSER_Q],
            "presser_answered": [False],
            "talk_options": [{"label": "rally", "boost": 1.05,
                              "morale": 2, "fit": "good"}],
            "talk_context": {"today": "2026-11-01"},
            "instruction_options": [{"id": "a"}, {"id": "b"}],
        })
        t.inbox = NS(messages=[m])
        return g, t, p, m

    def test_presser_answer_applies_once(self):
        g, t, p, m = self._bundle()
        for _ in range(3):
            g._answer_bundle_presser(m, 0, 0)
        self.assertEqual(p.morale, 51)
        self.assertEqual(len(g.career.press_history), 1)
        # Skip after a full answer is spent too.
        g._skip_bundle_presser(m)
        self.assertFalse(m.action_data.get("presser_skipped"))

    def test_skip_then_answer_applies_nothing(self):
        g, t, p, m = self._bundle()
        g._skip_bundle_presser(m)
        g._skip_bundle_presser(m)
        g._answer_bundle_presser(m, 0, 0)
        self.assertEqual(p.morale, 50)
        self.assertEqual(g._auto_bundle_presser(m), 0)

    def test_team_talk_and_instruction_once(self):
        g, t, p, m = self._bundle()
        g._answer_bundle_team_talk(m, 0)
        morale = p.morale
        g._answer_bundle_team_talk(m, 0)
        self.assertEqual(p.morale, morale)
        self.assertEqual(len(getattr(t, "_team_talk_log", [])), 1)
        g._answer_bundle_instruction(m, "a")
        g._answer_bundle_instruction(m, "b")
        self.assertEqual(m.action_data["instruction_chosen"], "a")

    def test_postmatch_answer_applies_once(self):
        t = team("Alpha")
        p = player(2)
        t.roster = [p]
        g = gm([t])
        m = msg("postmatch_presser", {
            "questions": [dict(q) for q in PRESSER_Q],
            "answered": [False]})
        t.inbox = NS(messages=[m])
        for _ in range(3):
            g._answer_postmatch_presser(m, 0, 0)
        self.assertEqual(p.morale, 51)
        self.assertTrue(m.action_done)


class TestContractCounter(unittest.TestCase):
    def _setup(self):
        t = team("Alpha")
        p = player(3)
        t.roster = [p]
        g = gm([t])
        calls = []
        g._validate_contract_terms = lambda *a, **k: (True, "")
        g._finalize_contract_signing = lambda *a, **k: calls.append(a)
        g._inbox_contract_result = lambda *a, **k: None
        data = {"player_id": 3, "asking_price": 6_000_000, "years": 4,
                "is_extension": True}
        m = msg("contract_counter", dict(data))
        dup = msg("contract_counter", dict(data))
        t.inbox = NS(messages=[m, dup])
        return g, t, p, m, dup, calls

    def test_accept_signs_once_and_retires_duplicate(self):
        g, t, p, m, dup, calls = self._setup()
        self.assertTrue(g.accept_contract_counter(m))
        self.assertFalse(g.accept_contract_counter(m))
        self.assertFalse(g.accept_contract_counter(dup))
        self.assertEqual(len(calls), 1)
        self.assertTrue(dup.action_done)

    def test_walk_away_then_accept_is_spent(self):
        g, t, p, m, dup, calls = self._setup()
        self.assertTrue(g.decline_contract_counter(m))
        self.assertFalse(g.decline_contract_counter(m))
        self.assertFalse(g.accept_contract_counter(m))
        self.assertFalse(g.accept_contract_counter(dup))
        self.assertEqual(calls, [])


class TestCardDecisions(unittest.TestCase):
    def test_arbitration_accept_then_walk_is_spent(self):
        t = team("Alpha")
        p = player(4)
        t.roster = [p]
        g = gm([t])
        m = msg("arbitration_walkaway",
                {"player_id": 4, "award_aav": 7_000_000,
                 "term_years": 2})
        t.inbox = NS(messages=[m])
        self.assertTrue(g.apply_arbitration_walkaway_decision(m, False))
        self.assertEqual(p.contract.salary, 7_000_000)
        self.assertFalse(g.apply_arbitration_walkaway_decision(m, True))
        self.assertIn(p, t.roster)
        self.assertNotIn(p, g.league.free_agents)

    def test_rfa_flip_and_unnamed_player_rejected(self):
        t = team("Alpha")
        p = player(5, years=0, age=24)
        other = player(55, years=0, age=24)
        t.roster = [p, other]
        g = gm([t])
        m = msg("rfa_qualifying",
                {"cards": [{"player_id": 5}], "decided": {}})
        dup = msg("rfa_qualifying",
                  {"cards": [{"player_id": 5}], "decided": {}})
        t.inbox = NS(messages=[m, dup])
        # The message only authorizes players it named.
        self.assertFalse(g.apply_rfa_qualifying_decision(m, 55, False))
        self.assertIn(other, t.roster)
        self.assertTrue(g.apply_rfa_qualifying_decision(m, 5, False))
        self.assertIn(p, g.league.free_agents)
        # Flip through the same copy and through the duplicate: spent.
        self.assertFalse(g.apply_rfa_qualifying_decision(m, 5, True))
        self.assertFalse(g.apply_rfa_qualifying_decision(dup, 5, True))
        self.assertFalse(getattr(p, "qo_extended", False))
        self.assertEqual(dup.action_data["decided"], {"5": False})
        self.assertTrue(dup.action_done)

    def test_buyout_keep_then_buy_is_spent_and_persisted(self):
        t = team("Alpha")
        p = player(6)
        t.roster = [p]
        g = gm([t])
        m = msg("buyout_window",
                {"cards": [{"player_id": 6}], "decided": {},
                 "season_year": 2027})
        t.inbox = NS(messages=[m])
        self.assertTrue(g.apply_buyout_decision(m, 6, False))
        self.assertFalse(g.apply_buyout_decision(m, 6, True))
        self.assertIn(p, t.roster)
        self.assertFalse(getattr(t, "buyout_cap_hits", {}))
        # Guard state survives the save round-trip (to_dict/from_dict).
        reloaded = EmailMessage.from_dict(m.to_dict())
        self.assertTrue(reloaded.action_done)
        self.assertFalse(g.apply_buyout_decision(reloaded, 6, True))
        self.assertIn(p, t.roster)

    def test_empty_card_message_authorizes_nobody(self):
        t = team("Alpha")
        p = player(66)
        t.roster = [p]
        g = gm([t])
        m = msg("buyout_window",
                {"cards": [], "decided": {}, "season_year": 2027})
        t.inbox = NS(messages=[m])
        self.assertFalse(g.apply_buyout_decision(m, 66, True))
        self.assertIn(p, t.roster)

    def test_staff_renewal_flip_is_spent(self):
        t = team("Alpha")
        g = gm([t])
        staff = NS(id="s1", first_name="A", last_name="B",
                   contract_years=0, role=NS(value="Trainer"),
                   salary=100000)
        g.league.staff_renewal_offers = [{"team": t, "staff": staff}]
        m = msg("staff_renewal",
                {"offers": [{"staff_id": "s1"}], "decided": {}})
        t.inbox = NS(messages=[m])
        self.assertTrue(g.apply_staff_renewal_decision(m, "s1", 2))
        self.assertEqual(staff.contract_years, 2)
        self.assertFalse(g.apply_staff_renewal_decision(m, "s1", None))
        self.assertEqual(m.action_data["decided"], {"s1": 2})


class TestOfferSheetAndFineDuplicates(unittest.TestCase):
    def test_offer_sheet_duplicate_copy_cannot_reexecute(self):
        import rfa_system as rfa
        a, b = team("Alpha"), team("Beta")
        p = player(7, years=0, age=24)
        a.roster = [p]
        g = gm([a, b])
        data = {"player_id": 7, "offering_team_name": "Beta",
                "original_team_name": "Alpha", "aav": 6_000_000,
                "years": 4}
        m = msg("offer_sheet_match", dict(data))
        dup = msg("offer_sheet_match", dict(data))
        a.inbox = NS(messages=[m, dup])
        with mock.patch.object(
                rfa, "execute_offer_sheet",
                return_value={"ok": True, "story": "gone"}) as exe:
            self.assertTrue(g.apply_offer_sheet_match_decision(m, False))
            self.assertTrue(m.action_done and dup.action_done)
            self.assertFalse(g.apply_offer_sheet_match_decision(dup, False))
            # Even bypassing GameManager, the primitive finds no
            # pending copy left to re-execute.
            res = rfa.apply_offer_sheet_match(g, g.league, 7, False)
            self.assertFalse(res["ok"])
            self.assertEqual(exe.call_count, 1)

    def test_fine_duplicate_copy_cannot_reroll(self):
        import media_engine
        t = team("Alpha")
        g = gm([t])
        g.game_manager = g
        record = {"date": "2026-11-01", "name": "Star P8",
                  "team": "Alpha", "amount": 10_000,
                  "status": "issued", "appealed": False}
        g.league.media_fines = [record]
        data = {"fine_name": "Star P8", "fine_team": "Alpha",
                "fine_amount": 10_000, "fine_date": "2026-11-01",
                "responded": False, "outcome": ""}
        outcome = media_engine.resolve_fine_appeal(g, dict(data),
                                                   "accept")
        # Duplicate copy: fresh action_data, different choice.
        dup_outcome = media_engine.resolve_fine_appeal(
            g, dict(data), "appeal")
        self.assertEqual(dup_outcome, outcome)
        self.assertEqual(record["status"], "accepted")
        self.assertEqual(record["amount"], 10_000)


class TestDelegateGuard(unittest.TestCase):
    def test_delegate_never_reresolves_spent_decision(self):
        import assistant_gm_delegate as agd
        t = team("Alpha")
        p = player(8)
        t.roster = [p]
        g = gm([t])
        m = msg("arbitration_walkaway",
                {"player_id": 8, "award_aav": 7_000_000,
                 "term_years": 2})
        m.action_done = True
        t.inbox = NS(messages=[m])
        lines = agd.resolve_inbox_decision(g, m)
        self.assertTrue(any("Already decided" in ln for ln in lines))
        self.assertEqual(p.contract.salary, 5_000_000)


if __name__ == "__main__":
    unittest.main()
