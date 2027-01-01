"""The July roster backfill must not hand NHL jobs to raw draftees.

Career soak 2026-12-31: 170 of 224 fresh picks, from every round and
averaging 57 overall, were on NHL rosters days after the draft.
"""
import random

import rfa_system
from test_jul1_fa_preemption import P, PP, league, skaters, team


def _club(prospects):
    return team("AI Club", skaters(8, 4) + [P(PP.GOALIE, 84)],
                prospects=prospects)


def test_raw_draftees_stay_prospects_even_when_the_club_is_short():
    kids = [P(PP.CENTER, o, 825_000, years=0, name=f"Kid {o}")
            for o in (50, 57, 63)]
    ai = _club(list(kids))
    before = len(ai.roster)
    rfa_system._ai_backfill_roster(ai, league([ai], []),
                                   random.Random(1), target=21)
    assert len(ai.roster) == before
    assert all(k in ai.prospects for k in kids)


def test_an_nhl_ready_prospect_still_makes_the_jump():
    raw = P(PP.CENTER, 57, 825_000, years=0, name="Raw Kid")
    star = P(PP.CENTER, 84, 825_000, years=0, name="Ready Kid")
    ai = _club([raw, star])
    rfa_system._ai_backfill_roster(ai, league([ai], []),
                                   random.Random(1), target=21)
    assert star in ai.roster and star not in ai.prospects
    assert raw in ai.prospects and raw not in ai.roster
