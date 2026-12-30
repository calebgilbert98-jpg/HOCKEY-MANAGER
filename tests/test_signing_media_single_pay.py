#!/usr/bin/env python3
"""Signing-media double-pay guard.

Before: a confident answer to a signing interview paid morale twice
-- media_system's flat +5 to the whole roster stacked on
dressing_room.cascade_on_press (+2, +1 more with a strong captain)
for +7/+8 per signing, and every signing/extension minted a fresh
interview (importance was overall//2 on a 100-scale overall, so
every deal capped at importance 10). Six cheap signings answered
confidently took a room 50 -> 98 in one day.

After: the cascade is the single payment, repeat morale-paying
press answers diminish within a day (full, half, then spent), and
importance maps the 100-scale overall onto 1-10 honestly.
"""
import os
import sys
import unittest
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import media_system as ms_mod


def _player(pid, captain=False, ovr=62):
    return NS(id=pid, full_name=f"P{pid}", morale=50, age=27,
              leadership=95 if captain else 50,
              reputation=95 if captain else 50,
              captaincy="C" if captain else "",
              team_tenure="4+ years",
              overall_rating=lambda: ovr)


def _setup():
    roster = [_player(1, captain=True)] + [_player(i)
                                            for i in range(2, 24)]
    team = NS(team_name="Alpha", roster=roster)
    gm = NS(user_team=team, current_date=date(2026, 7, 1),
            add_news=lambda s: None)
    ms = ms_mod.MediaSystem(gm)
    ms.set_engagement_level("Standard")
    return ms, gm, team, roster


def _sign_and_answer(ms, team, pid, answer="confident", salary=800_000):
    ms.process_signing(_player(pid), team, "signing", salary, 1)
    ev = ms.get_pending_media_events()[-1]
    ms.handle_media_response(ev, answer)
    return ev


class TestSigningMediaSinglePay(unittest.TestCase):
    def test_confident_signing_pays_cascade_only(self):
        ms, gm, team, roster = _setup()
        _sign_and_answer(ms, team, 101)
        # Cascade only: +2 room, +1 strong-captain echo. Not +8.
        self.assertEqual(roster[5].morale, 53)

    def test_signing_volume_farm_capped_same_day(self):
        ms, gm, team, roster = _setup()
        for n in range(6):
            _sign_and_answer(ms, team, 101 + n)
        # Full (+3), half (+1), then spent: 50 -> 54, not 98.
        self.assertEqual(roster[5].morale, 54)
        self.assertEqual(roster[0].morale, 54)

    def test_press_morale_resets_next_day(self):
        ms, gm, team, roster = _setup()
        for n in range(3):
            _sign_and_answer(ms, team, 101 + n)
        self.assertEqual(roster[5].morale, 54)
        gm.current_date += timedelta(days=1)
        _sign_and_answer(ms, team, 104)
        self.assertEqual(roster[5].morale, 57)  # full +3 again

    def test_supportive_target_not_double_paid(self):
        ms, gm, team, roster = _setup()
        # Signee already on roster so the cascade can target him.
        ms.process_signing(roster[5], team, "signing", 800_000, 1)
        ev = ms.get_pending_media_events()[-1]
        ms.handle_media_response(ev, "supportive")
        # Cascade target +4 only; was +9 (+5 flat +4 cascade).
        self.assertEqual(roster[5].morale, 54)
        self.assertEqual(roster[10].morale, 50)

    def test_professional_answer_does_not_consume_budget(self):
        ms, gm, team, roster = _setup()
        _sign_and_answer(ms, team, 101, answer="professional")
        self.assertEqual(roster[5].morale, 50)
        _sign_and_answer(ms, team, 102)
        self.assertEqual(roster[5].morale, 53)  # still the full first

    def test_signing_importance_uses_100_scale_overall(self):
        ms, gm, team, roster = _setup()
        depth = _player(201, ovr=62)
        star = _player(202, ovr=92)
        self.assertEqual(ms._calculate_signing_importance(depth, 800_000), 6)
        self.assertEqual(
            ms._calculate_signing_importance(star, 9_000_000), 10)
        self.assertEqual(ms._calculate_trade_importance([depth], []), 6)


if __name__ == "__main__":
    unittest.main()
