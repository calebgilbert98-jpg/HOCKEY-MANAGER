#!/usr/bin/env python3
"""PD-25 v97 prep: derived containers, promotion guard, adversarial.

Flag still DEFAULT OFF (PUCK_MP_FOG_REDACT); nothing here flips it.
Proves with sentinels that every derived container in
fog_redact.DERIVED_INVENTORY classified "scrubbed" carries no rival
sealed scalar into a rival view, that promotion from belief is
refused unless explicitly accepted, and -- adversarially, on a
generated career -- that a rival snapshot JSON contains zero hits
for planted sealed sentinels / sealed-field invariants.
"""
import copy
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import scouting_profiles as sp
from multiplayer import fog_redact as fr
from tests.test_pd25_fog_redact import rows_by_id, save_data

SENTINEL = "SEALED_SENTINEL_XYZ_987654"


def _plant_derived(data):
    """Sealed derived scalars in every scrubbed container."""
    alpha, beta = data["league"]["teams"]
    alpha.update({
        "inbox": [{"subject": SENTINEL}],
        "tactics": {"even_strength": SENTINEL, "familiarity": 99},
        "tactics_modules": {"forecheck": SENTINEL},
        "line_matchups": {"F": [SENTINEL] * 4, "D": [SENTINEL] * 3},
        "club_finances": {"cash": 987654321, "note": SENTINEL},
        "player_budget": 987654321,
        "bonus_spent": 987654,
        "board_confidence": 13.0,
        "board_expectation": SENTINEL,
        "season_mandate": {"expectation": SENTINEL},
        "season_meeting_context": {"x": SENTINEL},
        "checkin_context": {"x": SENTINEL},
        "dynamics_log": [{"x": SENTINEL}],
        "dressing_room": {"mood": SENTINEL},
        "lc_auditions": {"1": {"x": SENTINEL}},
        "analytics_games": [{"x": SENTINEL}],
        "analytics_identity": {"quality": 99, "philosophy": 99.0,
                               "baseline": 99.0,
                               "prev_gm_name": SENTINEL},
        "_parity_state": {"form": 9.9, "note": SENTINEL},
        "fan_sentiment": 83.0,
        "fan_sentiment_trail": [{"x": SENTINEL}],
    })
    beta["inbox"] = [{"subject": "own mail"}]
    beta["tactics_modules"] = {"forecheck": "own_system"}
    league = data["league"]
    league["decision_journal"] = [{
        "kind": "trade", "team": "Alpha", "other_team": "Beta",
        "assets": [
            {"type": "player", "player_id": "1",
             "snap": {"ovr": 99, "pot": "C"}},
            {"type": "player", "player_id": "101",
             "snap": {"ovr": 88, "pot": "C"}}]}]
    league["trade_market"] = {
        "listings": [
            {"seller": "Alpha", "player_id": 1, "ask_points": 987654,
             "bids": [{"team": "Alpha", "assets": []},
                      {"team": "Beta", "assets": []}]},
            {"seller": "Beta", "player_id": 101, "ask_points": 123,
             "bids": [{"team": "Alpha", "assets": []}]}],
        "seq": 2, "deal_cooldown": {}, "shortlist_nudges": {"1": "x"}}
    league["preseason_predictions"] = {
        "Alpha": {"rank": 1, "strength": 987.6, "season": 2026},
        "Beta": {"rank": 2, "strength": 876.5, "season": 2026}}
    league["ai_gm_security"] = {"Alpha": {"confidence": 13},
                                "Beta": {"confidence": 77}}
    league["ufa_considerations"] = [{
        "player_id": 901, "stage": "open",
        "offers": [{"team_name": "Alpha", "aav": 9876543},
                   {"team_name": "Beta", "aav": 1000000}]}]
    league["revolutionary_state"] = {
        "version": 1, "memory": {"x": SENTINEL}, "cap": {"x": 1},
        "commissioner": {"x": 1}, "pipeline": {"x": SENTINEL},
        "async_mp": {"x": 1},
        "gm_personalities": {"Alpha": SENTINEL},
        "grudges": {"Alpha": {"x": SENTINEL}},
        "expansion": {"pending": None, "history": []}}
    data.update({
        "career_data": {"board": {"confidence": 13}},
        "contract_negotiations": {"x": SENTINEL},
        "trade_negotiations": [{"x": SENTINEL}],
        "inbox_messages": [{"x": SENTINEL}],
        "pending_sessions": [{"x": SENTINEL}],
        "recently_viewed_players": [1, 2],
        "training_programs": {"x": SENTINEL},
        "waiver_claims": [{"x": SENTINEL}],
        "settings": {"x": SENTINEL},
        "rng_seed": 987654,
        "rng_state": SENTINEL,
    })
    row = rows_by_id(data)[1]
    row.update({
        "camp_ratings": [9.9], "camp_avg": 9.9, "camp_standout": True,
        "draft_ranking": 987.65, "scout_tier": SENTINEL,
        "scout_tier_by": SENTINEL, "personality_twist": SENTINEL,
        "transfer_requested": True,
        "offseason_program": {"x": SENTINEL},
        "loyalty": 97, "selfishness": 97, "puck_control": 97,
    })
    return data


class TestDerivedScrub(unittest.TestCase):
    def tearDown(self):
        sp.FOG_OF_WAR_OVERRIDE = None

    def test_every_scrubbed_container(self):
        data = _plant_derived(save_data())
        before = copy.deepcopy(data)
        view = fr.redact_save_data(data, "Beta")
        self.assertEqual(data, before)  # host dict unaffected
        blob = json.dumps(view, default=str)
        self.assertNotIn(SENTINEL, blob)
        # As a number of its own: saved random states hold any digits.
        self.assertNotRegex(blob, r"(?<!\d)987654(321)?(?!\d)")
        alpha, beta = view["league"]["teams"]
        for key, blank in fr._RIVAL_TEAM_BLANKS.items():
            self.assertEqual(alpha[key], blank, key)
        self.assertEqual(alpha["fan_sentiment"], 90)  # band centre
        # Own club untouched.
        self.assertEqual(beta["inbox"], [{"subject": "own mail"}])
        self.assertEqual(beta["tactics_modules"],
                         {"forecheck": "own_system"})
        league = view["league"]
        journal = league["decision_journal"][0]["assets"]
        rival_row = rows_by_id(view)[1]
        self.assertEqual(journal[0]["snap"]["ovr"],
                         int(round(rival_row["_fog_belief_overall"])))
        self.assertEqual(journal[1]["snap"]["ovr"], 88)  # own exact
        listings = league["trade_market"]["listings"]
        self.assertEqual(listings[0]["ask_points"], 0)
        self.assertEqual([b["team"] for b in listings[0]["bids"]],
                         ["Beta"])
        self.assertEqual(listings[1]["ask_points"], 123)  # own ask
        self.assertEqual(listings[1]["bids"], [])
        self.assertEqual(league["trade_market"]["shortlist_nudges"], {})
        for row in league["preseason_predictions"].values():
            self.assertNotIn("strength", row)
            self.assertIn("rank", row)
        self.assertEqual(league["ai_gm_security"],
                         {"Beta": {"confidence": 77}})
        offers = league["ufa_considerations"][0]["offers"]
        self.assertEqual([o["team_name"] for o in offers], ["Beta"])
        rev = league["revolutionary_state"]
        for key in ("memory", "cap", "commissioner", "pipeline",
                    "async_mp"):
            self.assertIsNone(rev[key], key)
        self.assertEqual(rev["gm_personalities"], {})
        self.assertEqual(rev["grudges"], {})
        self.assertIn("expansion", rev)  # public, kept
        for key, blank in fr._HOST_PRIVATE_TOP.items():
            self.assertEqual(view[key], blank, key)
        self.assertIsNone(view["rng_seed"])
        self.assertIsNone(view["rng_state"])
        # Row-level derived extras.
        self.assertEqual(rival_row["camp_ratings"], [])
        self.assertEqual(rival_row["camp_avg"], 0.0)
        self.assertFalse(rival_row["camp_standout"])
        self.assertAlmostEqual(rival_row["draft_ranking"],
                               rival_row["_fog_belief_overall"])
        self.assertIsNone(rival_row["scout_tier"])
        self.assertEqual(rival_row["personality_twist"], "")
        self.assertFalse(rival_row["transfer_requested"])
        self.assertIsNone(rival_row["offseason_program"])
        self.assertEqual(fr.sealed_audit(view, "Beta"), [])

    def test_host_view_keeps_host_private_top(self):
        data = _plant_derived(save_data())
        host = data["user_team"]
        view = fr.redact_save_data(data, host)
        self.assertEqual(view["career_data"],
                         {"board": {"confidence": 13}})
        self.assertEqual(view["settings"], {"x": SENTINEL})
        # RNG still never rides, even to the host club's view.
        self.assertIsNone(view["rng_seed"])
        self.assertIsNone(view["rng_state"])

    def test_audit_flags_unredacted_truth(self):
        leaks = fr.sealed_audit(save_data(), "Beta")
        self.assertTrue(any("unstamped" in x for x in leaks), leaks)
        self.assertTrue(any("integrity" in x for x in leaks), leaks)

    def test_inventory_classifies_residuals(self):
        # Every entry is classified; residuals name their reason so
        # the decision price is explicit, not silently unscrubbed.
        for key, verdict in fr.DERIVED_INVENTORY.items():
            self.assertTrue(
                verdict.startswith(("scrubbed", "public", "residual")),
                (key, verdict))
        residuals = [k for k, v in fr.DERIVED_INVENTORY.items()
                     if v.startswith("residual")]
        self.assertTrue(any("staff" in k for k in residuals))


class TestPromotionGuard(unittest.TestCase):
    def tearDown(self):
        sp.FOG_OF_WAR_OVERRIDE = None

    def test_guard_refuses_belief_unless_accepted(self):
        truth = save_data()
        self.assertTrue(fr.promotion_guard(truth)["ok"])
        view = fr.redact_save_data(truth, "Beta")
        guard = fr.promotion_guard(view)
        self.assertFalse(guard["ok"])
        self.assertTrue(guard["belief_sim"])
        self.assertEqual(guard["redacted_for"], "Beta")
        self.assertIn("belief, not truth", guard["warning"])
        accepted = fr.promotion_guard(view, allow_belief_sim=True)
        self.assertTrue(accepted["ok"])
        self.assertTrue(accepted["belief_sim"])

    def test_rederive_other_viewer_refused_same_viewer_ok(self):
        view = fr.redact_save_data(save_data(), "Beta")
        again = fr.redact_save_data(view, "Beta")
        self.assertEqual(again["fog_redacted_for"], "Beta")
        with self.assertRaises(fr.FogRedactError):
            fr.redact_save_data(view, "Alpha")
        with self.assertRaises(fr.FogRedactError):
            fr.redact_save_data(view, None)

    def test_promotion_plan_and_from_handoff(self):
        from multiplayer import acting_host as AH
        from multiplayer.net_host import MultiplayerHost
        view = fr.redact_save_data(save_data(), "Beta")
        plan = AH.promotion_plan(None, "Beta", save_data=view)
        self.assertFalse(plan["fog_guard"]["ok"])
        self.assertIn("belief, not truth", plan["warning"])
        # Default path unchanged: no save_data, no guard refusal.
        plan2 = AH.promotion_plan(None, "Beta")
        self.assertTrue(plan2["fog_guard"]["ok"])
        kw = dict(join_secret="test-secret", discovery=False,
                  save_data_provider=lambda: (copy.deepcopy(view),
                                              "2026-10-01", "sync"))
        with self.assertRaises(ValueError):
            MultiplayerHost.from_handoff(None, "Beta",
                                         save_data=view, **kw)
        host = MultiplayerHost.from_handoff(
            None, "Beta", save_data=view, allow_belief_sim=True,
            fog_redact=True, **kw)
        # Accepted belief-sim serves as truth: fog redaction forced
        # off (other clubs' views cannot be derived from belief).
        self.assertFalse(host.fog_redact)
        self.assertTrue(host.promotion_fog_guard["belief_sim"])
        self.assertIn("belief, not truth", host.promotion_warning)


class TestAdversarialGeneratedCareer(unittest.TestCase):
    """Generated career, flag ON: rival JSON grep = zero sealed hits."""

    def tearDown(self):
        sp.FOG_OF_WAR_OVERRIDE = None

    def test_generated_career_rival_view_zero_sealed_hits(self):
        import itertools
        import random
        import game_classes as gc
        from game_manager import GameManager
        from save_load_system import GameSaveManager
        random.seed(7)
        gc.player_id_counter = itertools.count()
        buf = io.StringIO()
        with redirect_stdout(buf):
            gm = GameManager()
            gm._headless_sim = True
            gm.apply_startup_settings({
                "database_size": "Small", "fantasy_draft": False,
                "fog_of_war": True, "user_league": "NHL",
                "gm_name": "PD25", "playoff_format": "divisional"})
            gm.set_user_team("Carolina Hurricanes")
            gm.setup_new_game()
            data = GameSaveManager(gm).create_save_data(
                strip_mp_tokens=True)
        viewer = "Boston Bruins"
        self.assertNotEqual(viewer, data["user_team"])
        # Plant sealed sentinels in a rival row + derived containers
        # on the generated career (mid-season shapes).
        rival_team = next(t for t in data["league"]["teams"]
                          if t["team_name"] not in (viewer,))
        rival_row = rival_team["roster"][0]
        rival_row.update({
            "hidden_gem": True, "true_potential_grade": "A+",
            "potential_grade": "F", "potential": 99,
            "peak_rating": 99,
            "potential_info": {"x": SENTINEL},
            "relationships": {"x": SENTINEL},
            "promise_made": SENTINEL, "last_chat": SENTINEL,
            "personality_twist": SENTINEL,
            "scout_belief_grades": {"Alpha": "A+", viewer: "F"},
        })
        rival_team["inbox"] = [{"subject": SENTINEL}]
        rival_team["club_finances"] = {"cash": 987654321}
        rival_team["tactics_modules"] = {"forecheck": SENTINEL}
        data["league"]["decision_journal"] = [{
            "kind": "trade", "team": rival_team["team_name"],
            "assets": [{"type": "player",
                        "player_id": str(rival_row["id"]),
                        "snap": {"ovr": 99, "pot": "F"}}]}]
        data["league"]["trade_market"] = {"listings": [{
            "seller": rival_team["team_name"], "ask_points": 987654,
            "bids": [{"team": rival_team["team_name"]}]}],
            "shortlist_nudges": {"1": "x"}}
        data["league"]["preseason_predictions"] = {
            rival_team["team_name"]: {"rank": 1, "strength": 987.6}}
        view = fr.redact_save_data(data, viewer)
        blob = json.dumps(view, default=str)
        # Grep: zero sentinel / sealed-scalar hits anywhere.
        self.assertNotIn(SENTINEL, blob)
        # As a number of its own: saved random states hold any digits.
        self.assertNotRegex(blob, r"(?<!\d)987654(321)?(?!\d)")
        self.assertEqual(fr.sealed_audit(view, viewer), [])
        # Structural sealed-field invariants on every rival row.
        own_ids = set()
        stamped = 0
        for team in view["league"]["teams"]:
            if team["team_name"] == viewer:
                for bucket in ("roster", "ahl_roster", "prospects"):
                    own_ids.update(r["id"] for r in team[bucket])
        self.assertGreater(len(own_ids), 0)
        self.assertGreater(view["fog_redacted_rows"], 3000)
        import potential_bands as pb
        stack, seen = [view], set()
        while stack:
            node = stack.pop()
            if id(node) in seen:
                continue
            if isinstance(node, dict):
                seen.add(id(node))
                if fr._is_player_row(node) \
                        and node["id"] not in own_ids:
                    stamped += 1
                    self.assertTrue(node["_fog_redacted"])
                    self.assertFalse(node.get("hidden_gem"))
                    self.assertIsNone(node.get("potential_info"))
                    # Numeric potential is the perceived-grade cap,
                    # never the sealed true ceiling.
                    grade = node["true_potential_grade"]
                    self.assertEqual(
                        node["potential"],
                        int(round(pb.grade_cap(grade))))
                    band = node.get("potential_band")
                    if isinstance(band, dict):
                        self.assertEqual(band["history"], [])
                        self.assertNotEqual(
                            band.get("seeded_from"), "A+"
                            if node["potential_grade"] == "F"
                            else None)
                    beliefs = node.get("scout_belief_grades") or {}
                    self.assertTrue(
                        set(beliefs) <= {viewer}, beliefs)
                    continue
                stack.extend(node.values())
            elif isinstance(node, list):
                seen.add(id(node))
                stack.extend(node)
        self.assertGreater(stamped, 3000)
        # View still validates as a save (restore-safe blanks).
        from save_load_system import validate_save_data
        ok, errors, _w = validate_save_data(view)
        self.assertTrue(ok, errors[:5])


if __name__ == "__main__":
    unittest.main()
