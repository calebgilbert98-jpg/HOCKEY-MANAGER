# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Lane D v97: MP verb farming (PD-21 ruling 5), fog plain-copy perf
prep (flag still default OFF), coach validate hardening (PD26 flag
still default OFF). No composites, no fog decision promotion.
"""
import datetime
import unittest
from types import SimpleNamespace as NS

import exploit_rulings_pd21 as pd21
from game_manager_mp import MultiplayerMixin


def _team(name="Rival", morale=50):
    return NS(team_name=name,
              roster=[NS(morale=morale, leadership=80)
                      for _ in range(23)])


def _mgr(today=datetime.date(2026, 11, 1)):
    mgr = object.__new__(MultiplayerMixin)
    mgr.user_team = NS(team_name="Host", roster=[])
    mgr.current_date = today
    return mgr


class TestOwnerMeetingVerbFarm(unittest.TestCase):
    def test_nonhost_grant_once_then_cooldown(self):
        mgr, t = _mgr(), _team()
        ok, _ = mgr._mp_owner_meeting({}, t, None)
        self.assertTrue(ok)
        self.assertEqual(t.roster[0].morale, 52)
        for _ in range(9):
            ok, why = mgr._mp_owner_meeting({}, t, None)
            self.assertFalse(ok)
            self.assertIn("not before", why)
        self.assertEqual(t.roster[0].morale, 52)  # was 70 pre-fix

    def test_cooldown_expires_after_120_days(self):
        mgr, t = _mgr(), _team()
        mgr._mp_owner_meeting({}, t, None)
        mgr.current_date = datetime.date(2026, 11, 1) + \
            datetime.timedelta(days=121)
        ok, _ = mgr._mp_owner_meeting({}, t, None)
        self.assertTrue(ok)
        self.assertEqual(t.roster[0].morale, 54)

    def test_stamp_survives_serialize_shape(self):
        # Stamp is a plain ISO string on the team; save_load_system
        # rides it as owner_meeting_cooldown_until (see serialize /
        # restore). A restored stamp still blocks.
        t = _team()
        t.owner_meeting_cooldown_until = "2027-03-01"
        self.assertTrue(pd21.owner_meeting_block_reason(
            t, datetime.date(2026, 11, 1)))
        self.assertEqual(pd21.owner_meeting_block_reason(
            t, datetime.date(2027, 3, 2)), "")
        # Unknown host date + live stamp fails closed.
        self.assertTrue(pd21.owner_meeting_block_reason(t, None))

    def test_cooldown_parity_constant(self):
        self.assertEqual(pd21.OWNER_MEETING_COOLDOWN_DAYS, 120)


class TestTeamTalkVerbFarm(unittest.TestCase):
    def _crafted(self, mgr, t, fake_today):
        return mgr._mp_team_talk(
            {"option": {"boost": 2.0, "morale": 5, "fit": "good"},
             "talk_context": {"today": fake_today}}, t, None)

    def test_crafted_option_clamped_to_catalog(self):
        mgr, t = _mgr(), _team()
        ok, _ = self._crafted(mgr, t, "2020-01-01")
        self.assertTrue(ok)
        # Catalog max: (morale 2 + fit-good 1 + leadership 1) * 5.
        self.assertEqual(t.roster[0].morale, 70)  # was 85 pre-fix

    def test_fake_dates_do_not_defeat_speech_fatigue(self):
        mgr, t = _mgr(), _team()
        self._crafted(mgr, t, "2020-01-01")
        first = t.roster[0].morale
        # Spaced fake dates used to reset fatigue every call
        # (50 -> 100 in two calls). Host clock now dates all talks
        # today, so repeats diminish and cannot saturate.
        gain = first - 50
        for yr in range(2021, 2026):
            before = t.roster[0].morale
            self._crafted(mgr, t, f"{yr}-01-01")
            step = t.roster[0].morale - before
            # Each talk is worth less. A room that tuned out (-5) may
            # only shrug at the next one, which is no gain either.
            self.assertLessEqual(step, max(gain, 0))
            gain = step
        self.assertLess(t.roster[0].morale, 100)
        self.assertLessEqual(t.roster[0].morale, first + 15)

    def test_restored_iso_talk_log_counts_for_fatigue(self):
        import manager_career as mc
        t = _team()
        t._team_talk_log = ["2026-10-31", "2026-11-01"]  # restored
        mc.apply_team_talk(
            t, {"boost": 1.04, "morale": 1, "fit": "good"},
            {"today": datetime.date(2026, 11, 1)})
        # recent=2 -> fatigue 0.25 -> morale_delta rounds to 0.
        self.assertEqual(t.roster[0].morale, 50)

    def test_catalog_bounds_match_sp_options(self):
        import manager_career as mc
        morale = [o["morale"] for opts in
                  mc.TEAM_TALK_OPTIONS.values() for o in opts]
        boost = [o["boost"] for opts in
                 mc.TEAM_TALK_OPTIONS.values() for o in opts]
        self.assertEqual((min(morale), max(morale)),
                         (pd21.TEAM_TALK_MORALE_MIN,
                          pd21.TEAM_TALK_MORALE_MAX))
        self.assertEqual((min(boost), max(boost)),
                         (pd21.TEAM_TALK_BOOST_MIN,
                          pd21.TEAM_TALK_BOOST_MAX))


class TestFogPlainCopyPrep(unittest.TestCase):
    def test_plain_copy_sharing_and_isolation(self):
        from multiplayer import fog_redact as fr
        shared = {"x": [1, 2]}
        src = {"a": shared, "b": shared, "t": (1, {"y": 2}),
               "n": None, "f": 1.5}
        out = fr._plain_copy(src)
        self.assertEqual(out, src)
        self.assertIs(out["a"], out["b"])       # sharing preserved
        out["a"]["x"].append(3)
        self.assertEqual(src["a"]["x"], [1, 2])  # source untouched

    def test_fog_still_default_off_and_stamps_scrubbed(self):
        from multiplayer import fog_redact as fr
        self.assertFalse(fr.enabled_from_env())
        self.assertEqual(
            fr._RIVAL_TEAM_BLANKS["owner_meeting_cooldown_until"], "")
        self.assertEqual(fr._RIVAL_TEAM_BLANKS["team_talk_log"], [])


class TestCoachValidateHardening(unittest.TestCase):
    def _state(self, **kw):
        import coach_pd26 as c
        return c.GameState(**kw)

    def test_flag_still_off(self):
        import coach_pd26 as c
        self.assertFalse(c.PD26_ENABLED)

    def test_crafted_params_reject_never_raise(self):
        import coach_pd26 as c
        st = self._state(period=3, home_score=0, away_score=1,
                         stoppage=True)
        for kind, params in (
                ("set_line", {"f_line": "x"}),
                ("set_line", {"f_line": 2.5}),
                ("set_line", {"f_line": True}),
                ("set_line", {"d_line": 99}),
                ("set_forecheck", {"aggression": "hot"}),
                ("set_forecheck", {"aggression": float("nan")}),
                ("set_forecheck", {"aggression": float("inf")}),
                ("set_systems", {"systems": {"a": 1}}),
                ("set_systems", {"systems": {str(i): "x"
                                             for i in range(99)}}),
                ("swap_goalie", {}),
        ):
            state = st if kind != "swap_goalie" else self._state(
                period=3, stoppage=False)
            ok, _ = c.validate_command(
                c.CoachCommand.make(kind, "home", **params), state)
            self.assertFalse(ok, (kind, params))

    def test_live_user_override_cannot_defeat_pull_guards(self):
        import coach_pd26 as c
        tied_p1 = self._state(period=1, home_score=0, away_score=0)
        ok, why = c.validate_command(c.CoachCommand.make(
            "pull_goalie", "home", source="user",
            pull=True, override=True), tied_p1)
        self.assertFalse(ok)
        self.assertEqual(why, "pull_not_trailing")
        # Standing-order override (pre-committed) still works.
        ok, _ = c.validate_command(c.CoachCommand.make(
            "pull_goalie", "home", source="order",
            pull=True, override=True), tied_p1)
        self.assertTrue(ok)

    def test_release_line_icing_guard(self):
        import coach_pd26 as c
        st = self._state(stoppage=True, no_change={"home": True,
                                                   "away": False})
        ok, why = c.validate_command(c.CoachCommand.make(
            "release_line", "home"), st)
        self.assertFalse(ok)
        self.assertEqual(why, "icing_no_change")


if __name__ == "__main__":
    unittest.main()
