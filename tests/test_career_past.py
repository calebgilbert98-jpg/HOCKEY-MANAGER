"""Nobody's career starts the year before yours does."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_lane_c_ratings_salaries_prior import _mk  # noqa: E402

from database_generator import seed_prior_season_stats  # noqa: E402
from game_classes import PlayerPosition  # noqa: E402

CLUBS = ["TOR", "MTL", "BOS", "VGK", "SEA", "UTA"]


def _veteran(pos=PlayerPosition.CENTER, age=34, rating=82):
    from career_past import seed_past
    man = _mk(pos, age, rating)
    seed_prior_season_stats(man, "Toronto Maple Leafs")
    assert seed_past(man, CLUBS, "TOR")
    return man


def test_a_veteran_has_his_years_behind_him():
    from awards_race import calder_eligible
    from league_history import career_totals
    man = _veteran()
    rows = man.season_history
    assert len(rows) >= 8 and rows[-1]["season"] == 2025
    assert [r["season"] for r in rows] == sorted(
        {r["season"] for r in rows})
    totals = career_totals(man)
    assert totals["games_played"] == sum(r["gp"] for r in rows) >= 500
    assert man.career_goals == sum(r["g"] for r in rows)
    assert not calder_eligible(man, 2026)[0] and not man.is_rookie


def test_it_is_dealt_once_and_the_same_every_time():
    from career_past import seed_past
    man = _veteran()
    before = [dict(r) for r in man.season_history]
    assert not seed_past(man, CLUBS, "TOR")
    assert man.season_history == before


def test_no_club_appears_before_it_existed():
    for _ in range(30):
        for row in _veteran().season_history:
            assert row["team"] != "VGK" or row["season"] >= 2017
            assert row["team"] != "SEA" or row["season"] >= 2021
            assert row["team"] != "UTA" or row["season"] >= 2024


def test_a_rookie_stays_a_rookie():
    from career_past import seed_past
    kid = _mk(PlayerPosition.CENTER, 20, 66)
    seed_prior_season_stats(kid, "Toronto Maple Leafs")
    assert not seed_past(kid, CLUBS, "TOR")


def test_an_established_goalie_is_not_a_group_six_free_agent():
    """career_games_goalie was never counted, so every goalie of 25 with
    three seasons walked as if he had never played."""
    from rfa_system import is_group6_ufa
    man = _veteran(PlayerPosition.GOALIE, 30, 84)
    man.age, man.seasons_played = 26, 5
    assert not is_group6_ufa(man)
    assert is_group6_ufa(NS(age=26, seasons_played=5, career_games=12,
                            primary_position=man.primary_position))
