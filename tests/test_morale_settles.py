"""Morale moves with results and contentment and comes back after a jolt."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dressing_room as dr  # noqa: E402


def _club(results, happiness=70, morale=70):
    men = [NS(id=i, morale=morale, happiness=happiness, full_name=f"P{i}",
              leadership=70, age=27) for i in range(20)]
    return NS(team_name="A", roster=men, ahl_roster=[], head_coach=None,
              recent_results=list(results))


def _days(team, n):
    for _ in range(n):
        dr.settle_morale(NS(teams=[team]))
    return team.roster[0].morale


def test_winning_lifts_and_losing_drags():
    winners, losers = _club("W" * 10), _club("L" * 10)
    assert _days(winners, 60) > 80
    assert _days(losers, 60) < 58


def test_an_unhappy_man_is_lower_on_the_same_club():
    mixed = ["W", "L"] * 5
    assert _days(_club(mixed, happiness=30), 60) \
        < _days(_club(mixed, happiness=90), 60) - 10


def test_a_jolt_fades_but_not_overnight():
    club = _club(["W", "L"] * 5, morale=100)
    week = _days(club, 7)
    assert 80 < week < 95
    assert _days(club, 60) < 73


def test_the_coachs_automatic_talks_leave_morale_alone():
    club = _club("W" * 10)
    boosts = {dr.auto_talk(club, {"situation": "pregame"},
                           random.Random(i), day_key=i)["boost"]
              for i in range(60)}
    assert boosts & {1, 2}                      # tonight still feels it
    assert {p.morale for p in club.roster} == {70}


def test_a_talk_you_give_still_lifts_the_room():
    club = _club("W" * 10)
    for i in range(40):
        dr.give_talk(club, "calm", {"situation": "pregame"},
                     rng=random.Random(i), day_key=i)
    assert club.roster[0].morale != 70
