# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Watched games: checks are finished, and the Scoring Rate slider counts."""
from types import SimpleNamespace as NS

from spatial_hockey_engine import SpatialHockeySim
from spatial_fixtures import T


def sim(**kw):
    return SpatialHockeySim(T("Home", 1), T("Away", 101), seed=5, **kw)


def chance(rate):
    s = sim()
    s.league = NS(scoring_rate=rate)
    shooter = s.units["home"]["F1"][0]
    goalie = next(a for a in s.agents if a.role == "G" and a.side == "away")
    return s._shot_probability(shooter, {}, 25.0, 0.2, 2, 0, 10.0, goalie,
                               False)


def test_the_slider_moves_the_chance_of_a_goal():
    assert chance(1.3) > chance(1.0) > chance(0.7)


def test_most_hits_do_not_win_the_puck():
    s = sim()
    seen = []
    emit = s._emit

    def listen(event, **kw):
        if event == "hit":
            seen.append(kw.get("result"))
        return emit(event, **kw)
    s._emit = listen
    s.run()
    assert seen.count("finished") > 5
    assert seen.count("turnover_caused") > 0
    booked = sum(t["hits"] for t in s.team_stats.values())
    assert booked == len(seen)


def test_finished_checks_use_their_own_dice():
    """Without them the same seed plays the same game."""
    def score(rate):
        s = sim()
        s.FINISH_HIT = rate
        return s.run()[2]
    assert score(0.0) == score(0.10)
