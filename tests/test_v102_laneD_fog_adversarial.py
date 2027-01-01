#!/usr/bin/env python3
"""PD-25 fog adversarial sentinel pass (v102 lane D, flag DEFAULT OFF).

Plants unique sealed sentinels in every container/field class the
redactor claims to scrub -- including the v102 finds (dict-form
PlayerPotential ceilings, dynamic sealed row keys, gradeless
embedded attribute rows, position_familiarity, ntc_waiver_for) --
redacts for viewer Beta, serializes the whole view, and asserts
ZERO sentinel occurrences anywhere in the bytes. Own-club sentinel
must survive (own rows exact). Flag-off default asserted; nothing
here enables redaction in production paths.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from multiplayer import fog_redact as fr
from tests.test_pd25_fog_redact import rows_by_id, save_data

SENT = "SEALED_SENTINEL_987654"
SENT_NUM = 987654


def _plant(data):
    """Plant sentinels in rival (Alpha/FA/draft) + derived state."""
    rows = rows_by_id(data)
    for pid in (1, 2, 901, 902):
        row = rows[pid]
        # dict-form potential ceilings (PlayerPotential shape)
        row["potential"] = {"skating_potential": SENT_NUM,
                            "shooting_potential": SENT_NUM}
        row["potential_info"] = {"skating_potential": SENT_NUM}
        for key in fr._SEALED_DELETE_KEYS:
            row[key] = SENT_NUM
        row["position_familiarity"] = {"C": SENT_NUM}
        row["controversy_history"] = [SENT]
        row["reputation_history"] = [SENT]
        row["season_goal"] = SENT
        row["goalie_temperament"] = SENT
        row["relationships"] = {"x": SENT}
        row["promise_made"] = SENT
        row["personality_twist"] = SENT
        if isinstance(row.get("contract"), dict):
            row["contract"]["no_trade_list"] = [SENT]
            row["contract"]["ntc_waiver_for"] = SENT
            row["contract"]["pending_extension_salary"] = SENT_NUM
        band = row.get("potential_band")
        if isinstance(band, dict):
            band["history"] = [SENT]
            band["seeded_from"] = SENT
    # gradeless embedded attribute row (trimmed copy shape)
    data["league"]["embedded_probe"] = [{
        "id": 424242, "first_name": "Trim", "last_name": "Copy",
        "primary_position": "CENTER",
        "shooting": 97, "skating": 97, "passing": 97,
        "hockey_iq": 97, "true_overall": SENT_NUM,
        "potential": {"skating_potential": SENT_NUM},
        "position_familiarity": {"LW": SENT_NUM},
    }]
    # tuple-nested rival row copy
    data["league"]["tuple_probe"] = (dict(rows[1]),)
    # rival team private containers
    alpha = data["league"]["teams"][0]
    for key in ("inbox", "dynamics_log", "analytics_games",
                "fan_sentiment_trail", "team_talk_log"):
        alpha[key] = [SENT]
    for key in ("tactics", "tactics_modules", "season_mandate",
                "dressing_room", "lc_auditions", "scout_synthesis",
                "scout_watches", "season_meeting_context",
                "checkin_context"):
        alpha[key] = {"secret": SENT}
    alpha["club_finances"] = {"secret": SENT}
    alpha["scout_shortlist"] = [{"secret": SENT}]
    # league derived scalars
    data["league"]["decision_journal"] = [{
        "assets": [{"player_id": 1,
                    "snap": {"ovr": SENT_NUM, "pot": "C"}}]}]
    data["league"]["trade_market"] = {"listings": [{
        "seller": "Alpha", "ask_points": SENT_NUM,
        "bids": [{"team": "Alpha", "points": SENT_NUM}]}],
        "shortlist_nudges": {"x": SENT}}
    data["league"]["preseason_predictions"] = {
        "Alpha": {"rank": 1, "strength": SENT_NUM}}
    data["league"]["ai_gm_security"] = {"Alpha": SENT}
    data["league"]["ufa_considerations"] = [
        {"offers": [{"team_name": "Alpha", "salary": SENT_NUM}]}]
    data["league"]["revolutionary_state"] = {
        "memory": SENT, "gm_personalities": {"Alpha": SENT},
        "grudges": {"Alpha": SENT}, "pipeline": SENT}
    # host-private top level (viewer Beta != host Alpha)
    for key in ("career_data", "contract_negotiations",
                "training_programs", "settings"):
        data[key] = {"secret": SENT}
    for key in ("trade_negotiations", "inbox_messages",
                "pending_sessions", "recently_viewed_players",
                "waiver_claims"):
        data[key] = [SENT]
    data["scouting_reports"] = {"1": {"secret": SENT}}
    data["rng_seed"] = SENT_NUM
    data["rng_state"] = SENT
    data["integrity"] = {"fingerprint": SENT}
    return data


class TestFogAdversarialSentinel(unittest.TestCase):
    def test_zero_sealed_sentinel_in_beta_view_bytes(self):
        data = _plant(save_data())
        # control: sentinels really are in the truth bytes
        self.assertIn(SENT, json.dumps(data, default=str))
        view = fr.redact_save_data(data, "Beta")
        blob = json.dumps(view, default=str)
        self.assertNotIn(SENT, blob)
        # As a number of its own: the digits also turn up by chance inside
        # the random-number state the save carries.
        self.assertNotRegex(blob, rf"(?<!\d){SENT_NUM}(?!\d)")
        self.assertEqual(fr.sealed_audit(view, "Beta"), [])

    def test_zero_sentinel_spectator_view(self):
        view = fr.redact_save_data(_plant(save_data()), None)
        blob = json.dumps(view, default=str)
        self.assertNotIn(SENT, blob)
        # As a number of its own: the digits also turn up by chance inside
        # the random-number state the save carries.
        self.assertNotRegex(blob, rf"(?<!\d){SENT_NUM}(?!\d)")
        self.assertEqual(fr.sealed_audit(view, None), [])

    def test_own_rows_stay_exact(self):
        data = save_data()
        rows = rows_by_id(data)
        own = [r for r in rows.values()
               if r.get("team_name") == "Beta"]
        self.assertTrue(own)
        for row in own:
            row["position_familiarity"] = {"C": 55}
            row["potential"] = {"skating_potential": 88}
        view = fr.redact_save_data(data, "Beta")
        vrows = rows_by_id(view)
        for row in own:
            v = vrows[row["id"]]
            self.assertEqual(v["position_familiarity"], {"C": 55})
            self.assertEqual(v["potential"],
                             {"skating_potential": 88})
            self.assertNotIn("_fog_redacted", v)

    def test_gradeless_embedded_row_redacted(self):
        view = fr.redact_save_data(_plant(save_data()), "Beta")
        probe = view["league"]["embedded_probe"][0]
        self.assertTrue(probe["_fog_redacted"])
        # belief noise clamps at the 97 ceiling, so one attr may
        # coincide; all four exact would mean no materialization
        self.assertFalse(all(probe[k] == 97 for k in
                             ("shooting", "skating", "passing",
                              "hockey_iq")))
        self.assertIsInstance(probe["potential"], int)

    def test_audit_catches_v102_leak_shapes(self):
        # Unredacted truth must fail audit on the new shapes too.
        data = _plant(save_data())
        leaks = fr.sealed_audit(data, "Beta")
        joined = " ".join(leaks)
        self.assertIn("dict-form potential", joined)
        self.assertIn("sealed key true_overall", joined)
        self.assertIn("position_familiarity", joined)
        self.assertIn("ntc_waiver_for", joined)

    def test_flag_default_off(self):
        old = os.environ.pop(fr.ENV_FLAG, None)
        try:
            self.assertFalse(fr.enabled_from_env())
        finally:
            if old is not None:
                os.environ[fr.ENV_FLAG] = old


class TestMultiplayerCleanupRatchet(unittest.TestCase):
    """Cleanup tranche guard: multiplayer except/pass may only
    shrink (49 at v102 lane D census; most are best-effort socket
    closes, converting them wholesale would be log noise, so the
    ratchet locks the count instead), and no duplicate defs."""

    def test_except_pass_budget_and_no_dup_defs(self):
        import ast
        import collections
        import glob
        import re
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        total = 0
        for path in sorted(glob.glob(
                os.path.join(root, "multiplayer", "*.py"))):
            src = open(path).read()
            total += len(re.findall(
                r"except[^:]*:\s*\n\s*pass\b", src))
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef)):
                    names = [n.name for n in node.body
                             if isinstance(n, (ast.FunctionDef,
                                               ast.AsyncFunctionDef))]
                    dup = [k for k, v in
                           collections.Counter(names).items()
                           if v > 1]
                    self.assertEqual(dup, [], path)
        self.assertLessEqual(total, 49,
                             "multiplayer except/pass grew to %d"
                             % total)


if __name__ == "__main__":
    unittest.main()
