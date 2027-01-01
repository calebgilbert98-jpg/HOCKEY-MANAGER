"""A goalie's GAA goal has to stretch him too."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import season_goals as sg  # noqa: E402
from game_classes import PlayerPosition  # noqa: E402


def _goalie(history):
    return NS(full_name="G", primary_position=PlayerPosition.GOALIE, age=27,
              season_history=history, season_goals={}, season_goal=None)


def test_a_gaa_goal_sits_near_last_season():
    when = date(2027, 9, 15)
    row = {"season": 2026, "gp": 50, "ga": 115, "sv": 1300, "sa": 1415}
    g = _goalie([row])
    ok, why = sg.set_season_goal(g, "gaa", 300, on_date=when)
    assert not ok and "2.53" in why          # last season was 2.30
    assert sg.set_season_goal(g, "gaa", 250, on_date=when)[0]


def test_a_new_goalie_still_has_the_flat_limit():
    when = date(2027, 9, 15)
    assert not sg.set_season_goal(_goalie([]), "gaa", 351, on_date=when)[0]
    assert sg.set_season_goal(_goalie([]), "gaa", 349, on_date=when)[0]
