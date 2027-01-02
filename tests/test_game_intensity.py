# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Intensity reaches the ice in every engine (Chris, 2027-01-02)."""
import random
import statistics
from types import SimpleNamespace as NS

import pytest

import game_intensity as gi
from fight_night import FightNight
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(14)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return gm


@pytest.fixture(scope="module")
def clubs(game):
    return [t for t in game.league.teams
            if t.league_name == "National Hockey League"]


def feud(a, b):
    from reputation_system import add_rivalry, record_game_incident
    out = []
    add_rivalry(out, a, b, "team_team", 80, "heavy_hits", "x")
    record_game_incident(out, a, b, "star_injured", "x")
    return out


def test_an_ordinary_night_is_ordinary(game, clubs):
    rng = random.Random(3)
    nights = [FightNight(*rng.sample(clubs, 2), game.league.rivalries)
              for _ in range(120)]
    hits = statistics.mean(gi.hits(n, n.home_team) for n in nights)
    assert .97 < hits < 1.03
    assert .97 < statistics.mean(gi.whistles(n) for n in nights) < 1.03
    assert .97 < statistics.mean(gi.wear(n) for n in nights) < 1.03


def test_rivals_the_playoffs_and_a_game_seven_build(clubs):
    a, b = clubs[:2]
    quiet = FightNight(a, b, [])
    rivals = FightNight(a, b, feud(a, b))
    first = FightNight(a, b, [], is_playoff=True, series_game=1)
    last = FightNight(a, b, feud(a, b), is_playoff=True, series_game=7)
    last.series_stakes = {"game": 7, "elimination": True, "game7": True}
    levels = [gi.level(n) for n in (quiet, first, rivals, last)]
    assert levels == sorted(levels) and levels[-1] > levels[0] + .4
    assert gi.hits(rivals, a) > 1.15 * gi.hits(quiet, a)
    assert gi.wear(last) > gi.wear(quiet) + .1
    # Stakes alone don't fill the box: in May they keep their sticks down.
    assert gi.whistles(first) < 1.05 < gi.whistles(rivals)
    assert gi.mood(levels[0]) == "Calm" != gi.mood(levels[-1])


def test_what_happens_tonight_counts(clubs):
    night = FightNight(*clubs[:2], [])
    before = gi.level(night), gi.whistles(night)
    night._live_heat = 30.0
    assert gi.level(night) > before[0] + .1
    assert gi.whistles(night) > before[1] + .05


def test_hot_heads_take_the_calls(clubs):
    night = FightNight(*clubs[:2], feud(*clubs[:2]))
    calm, hot = (NS(composure=c, discipline=c, focus=c,
                    aggressiveness=110 - c, base_controversy=100 - c)
                 for c in (92, 28))
    assert gi.penalties(night, hot) > gi.penalties(night, calm) + .15


def test_the_home_side_feeds_on_its_crowd(clubs):
    night = FightNight(*clubs[:2], [])
    night.crowd = {"energy": 85, "mood": 70, "town": .9}
    assert gi.hits(night, clubs[0]) > gi.hits(night, clubs[1]) + .02
    night.crowd["mood"] = -60
    assert gi.hits(night, clubs[0]) < gi.hits(night, clubs[1])


def test_quick_games_hit_more_when_it_boils(clubs):
    import bulk_event_model as bm
    a, b = clubs[4:6]

    def count(rivalries):
        hits = 0
        for seed in range(25):
            got = bm.simulate_bulk_game(a, b, 3.0, 3.0,
                                        rng=random.Random(seed),
                                        rivalries=rivalries)
            hits += sum(s.team_stats["hits"] for s in got["sides"].values())
        return hits
    assert count(feud(a, b)) > 1.1 * count([])


def test_every_engine_asks():
    for name in ("simulation", "bulk_event_model", "spatial_hockey_engine"):
        text = open(f"{name}.py", encoding="utf-8").read()
        assert "game_intensity.whistles(" in text, name
        assert "hit_factor(" in text, name


def test_a_chippy_last_meeting_carries_over():
    import reputation_system as rs
    from types import SimpleNamespace as NS
    a, b = NS(team_name="A", roster=[]), NS(team_name="B", roster=[])

    def heat(calls):
        feud = {"kind": "team_team", "a_name": "B", "b_name": "A",
                "intensity": 40}
        rs.remember_calls([feud], a, b, calls)
        return rs.game_tension(a, b, [feud])
    assert heat(16) > heat(6) == heat(3)
    assert heat(60) - heat(6) <= 15
