"""A season goal is at least 90% of last season (Caleb's ruling; was 60%)."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import season_goals as sg  # noqa: E402

DAY = date(2026, 9, 10)


def scorer(pid=1, points=100):
    return NS(id=pid, full_name=f"Al {pid}", age=27, season_goal=None,
              primary_position=NS(name="CENTER", value="C"),
              overall_rating=lambda: 70,
              season_history=[{"gp": 82, "g": points // 2,
                               "a": points - points // 2}])


def test_a_worse_year_is_not_a_goal():
    p = scorer()
    assert sg._goal_floor(p, "points") == 90
    assert not sg.set_season_goal(p, "points", 89, on_date=DAY)[0]
    assert sg.set_season_goal(p, "points", 90, on_date=DAY)[0]


def test_other_clubs_still_set_goals_for_a_big_scorer(monkeypatch):
    p = scorer()
    monkeypatch.setattr(sg, "_is_human", lambda t: False)
    assert sg.auto_set_ai_goals(NS(roster=[p]), DAY) == 1
    assert p.season_goal["target"] >= 90


def test_the_floor_stays_inside_the_range():
    p = scorer(points=230)          # 115 assists
    top = sg.GOAL_TARGET_RANGES["assists"][1]
    assert sg.set_season_goal(p, "assists", top, on_date=DAY)[0]
