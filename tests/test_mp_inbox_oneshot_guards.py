#!/usr/bin/env python3
"""MP host inbox one-shot guards (arbitration/RFA/staff/buyout/
press/team-talk/AI-offer).

Residual of the SP inbox one-shot fix (test_inbox_oneshot_guards):
the host handlers for a remote club's arbitration walk-away and RFA
qualifying decisions never read the persisted action_done/decided
state they wrote, so a replayed wire action could flip a spent
decision (accept-then-walk, qualify-then-non-tender), a duplicate
message copy could re-fire it, and a forged message_id with a params
player_id could walk away / zero the salary of any player. The RFA
handler additionally passed the wire's string player_id to a
primitive that compares ids with == against int Player.ids, so it
always failed player_not_found while still recording
decided/action_done -- bricking the decision with no effect.

Each test drives the real host handlers with the acting club NOT the
host's user_team, exactly as a remote client's action arrives.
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
import rfa_system as rfa


def team(name):
    t = Team(team_name=name, city=name, division="D", conference="C")
    t.roster = []
    return t


def player(pid, salary=5_000_000, years=0, age=24):
    p = Player("Star", f"P{pid}", age, PlayerPosition.CENTER)
    p.id = pid
    p.contract.salary = salary
    p.contract.years_remaining = years
    return p


def host(teams):
    """Host GameManager; teams[0] is the host's club, the acting
    remote club is one of the others."""
    g = object.__new__(GameManager)
    g.league = NS(teams=teams, season_year=2026, free_agents=[],
                  free_agent_staff=[], staff_renewal_offers=[],
                  media_fines=[])
    g.current_date = date(2026, 7, 5)
    g.user_team = teams[0]
    g.news_log = []
    g.game_manager = None
    return g


def msg(at, data):
    return EmailMessage(subject="Decision", action_type=at,
                        action_data=data)


def arb_setup():
    h, a = team("Host"), team("Alpha")
    p = player(4, years=1)
    a.roster = [p]
    g = host([h, a])
    data = {"player_id": 4, "award_aav": 7_000_000, "term_years": 2}
    m = msg("arbitration_walkaway", dict(data))
    dup = msg("arbitration_walkaway", dict(data))
    a.inbox = NS(messages=[m, dup])
    return g, a, p, m, dup


class TestMpArbitration(unittest.TestCase):
    def test_accept_then_walk_flip_is_spent(self):
        g, a, p, m, dup = arb_setup()
        ok, _ = g._mp_arbitration_walkaway(
            {"message_id": m.id, "walk_away": False}, a, None)
        self.assertTrue(ok)
        self.assertEqual(p.contract.salary, 7_000_000)
        self.assertEqual(p.contract.years_remaining, 2)
        self.assertTrue(m.action_done and dup.action_done)
        for mid in (m.id, dup.id):
            ok, _ = g._mp_arbitration_walkaway(
                {"message_id": mid, "walk_away": True}, a, None)
            self.assertFalse(ok)
        self.assertIn(p, a.roster)
        self.assertNotIn(p, g.league.free_agents)

    def test_walk_then_accept_flip_is_spent(self):
        g, a, p, m, dup = arb_setup()
        ok, _ = g._mp_arbitration_walkaway(
            {"message_id": m.id, "walk_away": True}, a, None)
        self.assertTrue(ok)
        self.assertIn(p, g.league.free_agents)
        ok, _ = g._mp_arbitration_walkaway(
            {"message_id": dup.id, "walk_away": False}, a, None)
        self.assertFalse(ok)
        self.assertEqual(p.contract.salary, 5_000_000)
        self.assertEqual(len(g.news_log), 1)

    def test_forged_message_and_params_player_mutate_nothing(self):
        h, a = team("Host"), team("Alpha")
        p = player(4, salary=9_000_000, years=3)
        a.roster = [p]
        g = host([h, a])
        a.inbox = NS(messages=[])
        for walk in (False, True):
            ok, _ = g._mp_arbitration_walkaway(
                {"message_id": "forged", "player_id": 4,
                 "walk_away": walk}, a, None)
            self.assertFalse(ok)
        self.assertEqual(p.contract.salary, 9_000_000)
        self.assertEqual(p.contract.years_remaining, 3)
        self.assertIn(p, a.roster)

    def test_params_player_cannot_redirect_decision(self):
        g, a, p, m, dup = arb_setup()
        other = player(44, salary=9_000_000, years=3)
        a.roster.append(other)
        ok, _ = g._mp_arbitration_walkaway(
            {"message_id": m.id, "player_id": 44, "walk_away": True},
            a, None)
        self.assertTrue(ok)
        # The message named p; other is untouched.
        self.assertIn(p, g.league.free_agents)
        self.assertIn(other, a.roster)
        self.assertEqual(other.contract.salary, 9_000_000)

    def test_wrong_type_message_is_not_authorization(self):
        g, a, p, m, dup = arb_setup()
        m.action_type = "rfa_qualifying"
        ok, _ = g._mp_arbitration_walkaway(
            {"message_id": m.id, "walk_away": True}, a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)
        self.assertFalse(m.action_done)

    def test_guard_state_survives_save_round_trip(self):
        g, a, p, m, dup = arb_setup()
        g._mp_arbitration_walkaway(
            {"message_id": m.id, "walk_away": False}, a, None)
        reloaded = EmailMessage.from_dict(m.to_dict())
        self.assertTrue(reloaded.action_done)
        a.inbox = NS(messages=[reloaded])
        ok, _ = g._mp_arbitration_walkaway(
            {"message_id": reloaded.id, "walk_away": True}, a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)


def rfa_setup():
    h, a = team("Host"), team("Alpha")
    p = player(5)
    other = player(55)
    a.roster = [p, other]
    g = host([h, a])
    m = msg("rfa_qualifying",
            {"cards": [{"player_id": 5}], "decided": {}})
    dup = msg("rfa_qualifying",
              {"cards": [{"player_id": 5}], "decided": {}})
    a.inbox = NS(messages=[m, dup])
    return g, a, p, other, m, dup


class TestMpRfaQualify(unittest.TestCase):
    def test_wire_string_player_id_actually_executes_once(self):
        # Regression: the client route sends player_id as a string;
        # the old handler always failed player_not_found yet still
        # recorded decided/action_done.
        g, a, p, other, m, dup = rfa_setup()
        ok, _ = g._mp_rfa_qualify(
            {"message_id": m.id, "player_id": "5", "qualify": False},
            a, None)
        self.assertTrue(ok)
        self.assertIn(p, g.league.free_agents)
        self.assertEqual(m.action_data["decided"], {"5": False})
        self.assertTrue(m.action_done)
        # Flip through the duplicate: spent, QO never extended.
        with mock.patch.object(rfa, "resolve_user_rfa",
                               return_value={}) as july:
            ok, _ = g._mp_rfa_qualify(
                {"message_id": dup.id, "player_id": "5",
                 "qualify": True}, a, None)
            self.assertFalse(ok)
            self.assertEqual(july.call_count, 0)
        self.assertFalse(getattr(p, "qo_extended", False))
        self.assertEqual(dup.action_data["decided"], {"5": False})
        self.assertTrue(dup.action_done)

    def test_qualify_then_nontender_flip_and_reroll_spent(self):
        g, a, p, other, m, dup = rfa_setup()
        with mock.patch.object(rfa, "resolve_user_rfa",
                               return_value={}) as july:
            ok, _ = g._mp_rfa_qualify(
                {"message_id": m.id, "player_id": "5",
                 "qualify": True}, a, None)
            self.assertTrue(ok)
            self.assertTrue(p.qo_extended)
            for mid, qualify in ((m.id, False), (dup.id, True),
                                 (dup.id, False)):
                ok, _ = g._mp_rfa_qualify(
                    {"message_id": mid, "player_id": "5",
                     "qualify": qualify}, a, None)
                self.assertFalse(ok)
            self.assertEqual(july.call_count, 1)
        self.assertIn(p, a.roster)
        self.assertNotIn(p, g.league.free_agents)
        self.assertEqual(m.action_data["decided"], {"5": True})

    def test_unnamed_player_rejected_and_card_stays_live(self):
        g, a, p, other, m, dup = rfa_setup()
        ok, _ = g._mp_rfa_qualify(
            {"message_id": m.id, "player_id": "55", "qualify": False},
            a, None)
        self.assertFalse(ok)
        self.assertIn(other, a.roster)
        self.assertEqual(m.action_data["decided"], {})
        self.assertFalse(m.action_done)
        ok, _ = g._mp_rfa_qualify(
            {"message_id": m.id, "player_id": "5", "qualify": False},
            a, None)
        self.assertTrue(ok)

    def test_forged_message_mutates_nothing(self):
        g, a, p, other, m, dup = rfa_setup()
        a.inbox = NS(messages=[])
        ok, _ = g._mp_rfa_qualify(
            {"message_id": "forged", "player_id": "5",
             "qualify": False}, a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)
        self.assertNotIn(p, g.league.free_agents)

    def test_multi_card_message_decides_each_card_once(self):
        h, a = team("Host"), team("Alpha")
        p, q = player(5), player(6)
        a.roster = [p, q]
        g = host([h, a])
        m = msg("rfa_qualifying",
                {"cards": [{"player_id": 5}, {"player_id": 6}],
                 "decided": {}})
        a.inbox = NS(messages=[m])
        ok, _ = g._mp_rfa_qualify(
            {"message_id": m.id, "player_id": "5", "qualify": False},
            a, None)
        self.assertTrue(ok)
        self.assertFalse(m.action_done)  # second card still live
        with mock.patch.object(rfa, "resolve_user_rfa",
                               return_value={}):
            ok, _ = g._mp_rfa_qualify(
                {"message_id": m.id, "player_id": "6",
                 "qualify": True}, a, None)
        self.assertTrue(ok)
        self.assertTrue(m.action_done)
        self.assertEqual(m.action_data["decided"],
                         {"5": False, "6": True})


class TestMpOfferSheet(unittest.TestCase):
    def _setup(self, at="offer_sheet_match"):
        h, a, b = team("Host"), team("Alpha"), team("Beta")
        p = player(7)
        a.roster = [p]
        g = host([h, a, b])
        data = {"player_id": 7, "offering_team_name": "Beta",
                "original_team_name": "Alpha", "aav": 6_000_000,
                "years": 4}
        m = msg(at, dict(data))
        dup = msg(at, dict(data))
        a.inbox = NS(messages=[m, dup])
        return g, a, p, m, dup

    def test_match_repeat_and_flip_execute_once(self):
        g, a, p, m, dup = self._setup()
        with mock.patch.object(
                rfa, "execute_offer_sheet",
                return_value={"ok": True, "story": "gone"}) as exe:
            ok, _ = g._mp_offer_sheet_match(
                {"message_id": m.id, "match": False}, a, None)
            self.assertTrue(ok)
            self.assertTrue(m.action_done and dup.action_done)
            for mid, match in ((m.id, True), (dup.id, False)):
                ok, _ = g._mp_offer_sheet_match(
                    {"message_id": mid, "match": match}, a, None)
                self.assertFalse(ok)
            self.assertEqual(exe.call_count, 1)

    def test_spent_named_copy_cannot_reach_pending_duplicate(self):
        # Sync divergence: named copy spent, duplicate left pending.
        g, a, p, m, dup = self._setup()
        m.action_done = True
        with mock.patch.object(
                rfa, "execute_offer_sheet",
                return_value={"ok": True, "story": "gone"}) as exe:
            ok, _ = g._mp_offer_sheet_match(
                {"message_id": m.id, "match": False}, a, None)
            self.assertFalse(ok)
            self.assertEqual(exe.call_count, 0)

    def test_trade_alt_repeat_executes_once(self):
        g, a, p, m, dup = self._setup("offer_sheet_trade_alt")
        with mock.patch.object(
                rfa, "execute_offer_sheet",
                return_value={"ok": True, "story": "gone"}) as exe:
            ok, _ = g._mp_offer_sheet_trade_alt(
                {"message_id": m.id, "accept": False}, a, None)
            self.assertTrue(ok)
            ok, _ = g._mp_offer_sheet_trade_alt(
                {"message_id": dup.id, "accept": True}, a, None)
            self.assertFalse(ok)
            self.assertEqual(exe.call_count, 1)


if __name__ == "__main__":
    unittest.main()


def staff(sid):
    return NS(id=sid, first_name="A", last_name="B", contract_years=0,
              role=NS(value="Trainer"), salary=100000, assignment="nhl")


def staff_setup():
    h, a = team("Host"), team("Alpha")
    s = staff("s1")
    a.staff = [s]
    g = host([h, a])
    g.league.staff_renewal_offers = [{"team": a, "staff": s}]
    data = {"offers": [{"staff_id": "s1"}], "decided": {}}
    m = msg("staff_renewal", {"offers": [dict(data["offers"][0])],
                              "decided": {}})
    dup = msg("staff_renewal", {"offers": [dict(data["offers"][0])],
                                "decided": {}})
    a.inbox = NS(messages=[m, dup])
    return g, a, s, m, dup


class TestMpStaffRenew(unittest.TestCase):
    def test_renew_then_walk_flip_and_duplicate_spent(self):
        g, a, s, m, dup = staff_setup()
        ok, _ = g._mp_staff_renew(
            {"message_id": m.id, "staff_id": "s1", "years": 2}, a, None)
        self.assertTrue(ok)
        self.assertEqual(s.contract_years, 2)
        self.assertEqual(m.action_data["decided"], {"s1": 2})
        self.assertEqual(dup.action_data["decided"], {"s1": 2})
        self.assertTrue(m.action_done and dup.action_done)
        for mid, years in ((m.id, None), (dup.id, None), (dup.id, 3)):
            ok, _ = g._mp_staff_renew(
                {"message_id": mid, "staff_id": "s1", "years": years},
                a, None)
            self.assertFalse(ok)
        self.assertIn(s, a.staff)
        self.assertEqual(s.contract_years, 2)
        self.assertEqual(dup.action_data["decided"], {"s1": 2})

    def test_walk_then_renew_flip_spent(self):
        g, a, s, m, dup = staff_setup()
        ok, _ = g._mp_staff_renew(
            {"message_id": m.id, "staff_id": "s1", "years": None}, a, None)
        self.assertTrue(ok)
        self.assertNotIn(s, a.staff)
        self.assertIn(s, g.league.free_agent_staff)
        # Even if he is put back on the club, the decision is spent.
        a.staff = [s]
        g.league.staff_renewal_offers = [{"team": a, "staff": s}]
        ok, _ = g._mp_staff_renew(
            {"message_id": dup.id, "staff_id": "s1", "years": 3}, a, None)
        self.assertFalse(ok)
        self.assertEqual(s.contract_years, 0)

    def test_forged_absent_and_wrong_type_mutate_nothing(self):
        for mid, at in (("forged", None), ("", None),
                        (None, "rfa_qualifying")):
            g, a, s, m, dup = staff_setup()
            if at:
                m.action_type = at
                mid = m.id
            else:
                a.inbox = NS(messages=[])
            ok, _ = g._mp_staff_renew(
                {"message_id": mid, "staff_id": "s1", "years": 3},
                a, None)
            self.assertFalse(ok)
            self.assertEqual(s.contract_years, 0)
            self.assertIn(s, a.staff)
            self.assertEqual(len(g.league.staff_renewal_offers), 1)

    def test_unnamed_staffer_and_bad_years_do_not_brick(self):
        g, a, s, m, dup = staff_setup()
        other = staff("s9")
        a.staff.append(other)
        ok, _ = g._mp_staff_renew(
            {"message_id": m.id, "staff_id": "s9", "years": 2}, a, None)
        self.assertFalse(ok)
        self.assertEqual(m.action_data["decided"], {})
        self.assertFalse(m.action_done)
        for years in (99, 0, -1, "walk", True):
            ok, _ = g._mp_staff_renew(
                {"message_id": m.id, "staff_id": "s1", "years": years},
                a, None)
            self.assertFalse(ok)
        self.assertIn(s, a.staff)
        self.assertEqual(m.action_data["decided"], {})
        ok, _ = g._mp_staff_renew(
            {"message_id": m.id, "staff_id": "s1", "years": 1}, a, None)
        self.assertTrue(ok)
        self.assertEqual(s.contract_years, 1)


def buyout_setup(when=None):
    from datetime import date as _date
    h, a = team("Host"), team("Alpha")
    p = player(6, years=3)
    a.roster = [p]
    g = host([h, a])
    g.current_date = when or _date(2026, 7, 5)
    g.free_agents = []
    m = msg("buyout_window",
            {"cards": [{"player_id": "6"}], "decided": {},
             "season_year": 2027})
    dup = msg("buyout_window",
              {"cards": [{"player_id": "6"}], "decided": {},
               "season_year": 2027})
    a.inbox = NS(messages=[m, dup])
    return g, a, p, m, dup


class TestMpBuyout(unittest.TestCase):
    def test_keep_claims_without_buying_then_flip_spent(self):
        g, a, p, m, dup = buyout_setup()
        ok, _ = g._mp_buyout_player(
            {"player_id": 6, "message_id": m.id, "buyout": False},
            a, None)
        self.assertTrue(ok)
        self.assertIn(p, a.roster)
        self.assertFalse(getattr(a, "buyout_cap_hits", {}))
        self.assertEqual(m.action_data["decided"], {"6": False})
        self.assertEqual(dup.action_data["decided"], {"6": False})
        self.assertTrue(m.action_done and dup.action_done)
        ok, _ = g._mp_buyout_player(
            {"player_id": 6, "message_id": dup.id, "buyout": True},
            a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)

    def test_buy_then_duplicate_cannot_stack_dead_cap(self):
        g, a, p, m, dup = buyout_setup()
        ok, _ = g._mp_buyout_player(
            {"player_id": "6", "message_id": m.id, "buyout": True},
            a, None)
        self.assertTrue(ok)
        hits = dict(a.buyout_cap_hits)
        self.assertTrue(hits)
        self.assertEqual(dup.action_data["decided"], {"6": True})
        self.assertTrue(dup.action_done)
        a.roster = [p]  # returns to the club later
        for mid, buy in ((m.id, True), (dup.id, True), (dup.id, False)):
            ok, _ = g._mp_buyout_player(
                {"player_id": 6, "message_id": mid, "buyout": buy},
                a, None)
            self.assertFalse(ok)
        self.assertEqual(a.buyout_cap_hits, hits)
        self.assertIn(p, a.roster)

    def test_forged_unnamed_wrong_type_and_spent_mutate_nothing(self):
        g, a, p, m, dup = buyout_setup()
        a.inbox = NS(messages=[])
        ok, _ = g._mp_buyout_player(
            {"player_id": 6, "message_id": "forged", "buyout": True},
            a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)

        g, a, p, m, dup = buyout_setup()
        other = player(66, years=3)
        a.roster.append(other)
        ok, _ = g._mp_buyout_player(
            {"player_id": 66, "message_id": m.id, "buyout": True},
            a, None)
        self.assertFalse(ok)
        self.assertIn(other, a.roster)
        self.assertEqual(m.action_data["decided"], {})

        g, a, p, m, dup = buyout_setup()
        m.action_type = "staff_renewal"
        ok, _ = g._mp_buyout_player(
            {"player_id": 6, "message_id": m.id, "buyout": True},
            a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)

        g, a, p, m, dup = buyout_setup()
        m.action_done = True  # spent, decided diverged away
        ok, _ = g._mp_buyout_player(
            {"player_id": 6, "message_id": m.id, "buyout": True},
            a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)

    def test_message_shape_never_falls_through_to_june_window(self):
        from datetime import date as _date
        g, a, p, m, dup = buyout_setup(_date(2026, 6, 20))
        a.inbox = NS(messages=[])
        ok, _ = g._mp_buyout_player(
            {"player_id": 6, "message_id": "forged", "buyout": True},
            a, None)
        self.assertFalse(ok)
        self.assertIn(p, a.roster)
        # Direct June verb (no message) still works exactly once.
        ok, _ = g._mp_buyout_player({"player_id": 6}, a, None)
        self.assertTrue(ok)
        ok, _ = g._mp_buyout_player({"player_id": 6}, a, None)
        self.assertFalse(ok)

    def test_client_route_carries_keep_flag(self):
        import mp_routes
        g, a, p, m, dup = buyout_setup()
        g.user_team = a
        g._mp_client_mode = lambda: True
        sent = []
        with mock.patch.object(
                mp_routes, "_mp_route",
                lambda app, action, params: sent.append(
                    (action, params)) or True):
            self.assertTrue(g.apply_buyout_decision(m, 6, False))
        self.assertEqual(sent[0][0], "buyout_player")
        self.assertIs(sent[0][1]["buyout"], False)
        self.assertEqual(sent[0][1]["message_id"], str(m.id))


class TestMpPressAndTeamTalkBundle(unittest.TestCase):
    def _bundle(self):
        h, a = team("Host"), team("Alpha")
        p = player(8)
        p.morale = 50
        a.roster = [p]
        g = host([h, a])
        q = [{"question": "?", "answers": [
            {"label": "good", "morale_effect": 1, "fan_effect": 0},
            {"label": "bad", "morale_effect": -1, "fan_effect": 0}]}]
        data = {"presser": q, "presser_answered": [],
                "talk_options": [
                    {"label": "rally", "boost": 1.05, "morale": 2,
                     "fit": "good"},
                    {"label": "calm", "boost": 1.0, "morale": 0,
                     "fit": "neutral"}],
                "talk_context": {"today": "2026-11-01"}}
        import copy
        m = msg("game_day", copy.deepcopy(data))
        dup = msg("game_day", copy.deepcopy(data))
        a.inbox = NS(messages=[m, dup])
        return g, a, p, m, dup

    def test_press_duplicate_flip_and_forged_spent(self):
        g, a, p, m, dup = self._bundle()
        params = {"answers": [{}], "kind": "pre-match",
                  "message_id": m.id, "q_index": 0, "ans_index": 0}
        ok, _ = g._mp_press_conference(params, a, None)
        self.assertTrue(ok)
        # v93 presser cap: morale_effect 1 applies +1 (was flat +5),
        # cumulative presser morale capped at +/-3 total.
        self.assertEqual(p.morale, 51)
        self.assertEqual(dup.action_data["presser_answered"], [True])
        ok, _ = g._mp_press_conference(
            dict(params, message_id=dup.id, ans_index=1), a, None)
        self.assertFalse(ok)
        self.assertEqual(p.morale, 51)
        ok, _ = g._mp_press_conference(
            dict(params, message_id="forged"), a, None)
        self.assertFalse(ok)
        self.assertEqual(p.morale, 51)

    def test_team_talk_bundle_once_host_option(self):
        g, a, p, m, dup = self._bundle()
        # Params option is forged-hot; host copy (morale 2) applies.
        ok, _ = g._mp_team_talk(
            {"option": {"label": "x", "boost": 2.0, "morale": 5,
                        "fit": "good"},
             "message_id": m.id, "opt_index": 0}, a, None)
        self.assertTrue(ok)
        morale = p.morale
        self.assertEqual(m.action_data["talk_chosen"], 0)
        self.assertEqual(dup.action_data["talk_chosen"], 0)
        for mid, oi in ((m.id, 1), (dup.id, 0), ("forged", 0)):
            ok, _ = g._mp_team_talk(
                {"option": {"label": "x", "boost": 2.0, "morale": 5,
                            "fit": "good"},
                 "message_id": mid, "opt_index": oi}, a, None)
            self.assertFalse(ok)
        self.assertEqual(p.morale, morale)
        self.assertEqual(len(getattr(a, "_team_talk_log", [])), 1)


class TestMpAnswerAiOffer(unittest.TestCase):
    def _setup(self):
        import trade_negotiation as tn
        h, a, b = team("Host"), team("Alpha"), team("Beta")
        pa, pb = player(11, years=2), player(12, years=2)
        a.roster, b.roster = [pa], [pb]
        g = host([h, a, b])
        g.game_manager = g
        g.trade_negotiations = []
        return g, a, b, pa, pb, tn

    def test_outgoing_self_accept_spends_nothing(self):
        g, a, b, pa, pb, tn = self._setup()
        neg = tn.TradeNegotiation(
            partner_team_name="Beta", direction="outgoing",
            status="awaiting_ai",
            user_assets=tn.assets_to_dicts([pa], "Alpha"),
            partner_assets=tn.assets_to_dicts([pb], "Beta"))
        g.trade_negotiations = [neg]
        ok, _ = g._mp_answer_ai_offer(
            {"negotiation_id": neg.id, "decision": "accept"}, a, None)
        self.assertFalse(ok)
        self.assertEqual(neg.status, "awaiting_ai")
        self.assertIn(pa, a.roster)
        self.assertIn(pb, b.roster)

    def test_picks_only_and_empty_cross_club_refused(self):
        from game_classes import DraftPick
        g, a, b, pa, pb, tn = self._setup()
        pk = DraftPick(year=2028, round=1, original_team="Alpha",
                       current_team="Alpha")
        a.draft_picks = {2028: [pk]}
        neg = tn.TradeNegotiation(
            partner_team_name="Beta", direction="incoming",
            status="awaiting_user",
            user_assets=tn.assets_to_dicts([pk], "Alpha"),
            partner_assets=tn.assets_to_dicts([pb], "Beta"))
        g.trade_negotiations = [neg]
        ok, _ = g._mp_answer_ai_offer(
            {"negotiation_id": neg.id, "decision": "decline"}, b, None)
        self.assertFalse(ok)
        self.assertEqual(neg.status, "awaiting_user")
        # The club it was made to can decline; repeat is spent.
        ok, _ = g._mp_answer_ai_offer(
            {"negotiation_id": neg.id, "decision": "decline"}, a, None)
        self.assertTrue(ok)
        ok, _ = g._mp_answer_ai_offer(
            {"negotiation_id": neg.id, "decision": "accept"}, a, None)
        self.assertFalse(ok)

        g, a, b, pa, pb, tn = self._setup()
        neg = tn.TradeNegotiation(
            partner_team_name="Beta", direction="incoming",
            status="awaiting_user", user_assets=[],
            partner_assets=tn.assets_to_dicts([pb], "Beta"))
        g.trade_negotiations = [neg]
        a.inbox = NS(messages=[])
        ok, _ = g._mp_answer_ai_offer(
            {"negotiation_id": neg.id, "decision": "decline"}, a, None)
        self.assertFalse(ok)
        self.assertEqual(neg.status, "awaiting_user")
