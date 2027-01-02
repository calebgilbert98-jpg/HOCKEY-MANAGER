# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Late games near the playoff line carry a little more (PD-54)."""
from types import SimpleNamespace as NS

import pytest

import attribute_composites as ac
from arena_atmosphere import mark_playoff_race, pregame_crowd


def conference(points, played):
    teams = [NS(team_name=f"T{i}", league_name="National Hockey League",
                conference="East", points=p, games_played=played, roster=[])
             for i, p in enumerate(points)]
    mark_playoff_race(NS(teams=teams))
    return [t.playoff_race for t in teams], teams


POINTS = [110, 104, 100, 97, 95, 94, 92, 91, 90, 87, 82, 78, 70, 66, 60, 55]


def test_only_late_and_only_near_the_line():
    assert not any(conference(POINTS, 40)[0])       # midseason
    race, _ = conference(POINTS, 77)
    assert race[7] > 0.8 and race[8] > 0.8          # one point apart
    assert 0 < race[9] < race[8]
    assert race[0] == 0 and race[-1] == 0           # safe, and out of it
    assert not any(conference(POINTS, 82)[0])       # over


def test_it_grows_as_games_run_out():
    early, late = conference(POINTS, 65)[0][8], conference(POINTS, 75)[0][8]
    assert 0 < early < late


@pytest.mark.parametrize("level, sign", [(90, 1), (50, -1), (70, 0)])
def test_nerve_is_half_of_a_playoff_game(level, sign):
    team = NS(team_name="T", playoff_race=1.0)
    p = NS(team_name="T", composure=level, pressure_player=level,
           important_matches=level, condition=100)
    other = NS(team_name="O")

    def shift(**kw):
        return ac.standing_shift(p, "offense", NS(
            home_team=team, away_team=other, **kw))
    raced, playoff = shift(is_playoff=False), shift(is_playoff=True)
    team.playoff_race = 0.0
    quiet = shift(is_playoff=False)
    assert raced - quiet == pytest.approx(0.4 * sign)
    assert playoff - quiet == pytest.approx(0.8 * sign)


def test_the_building_is_louder_but_less_than_in_the_playoffs():
    _, teams = conference(POINTS, 79)
    home, away = teams[7], teams[0]
    raced = pregame_crowd(home, away)
    assert "Playoff race" in raced["drivers"]
    home.playoff_race = 0.0
    quiet, playoff = pregame_crowd(home, away), pregame_crowd(
        home, away, is_playoff=True)
    assert quiet["energy"] < raced["energy"] < playoff["energy"]
