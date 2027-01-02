"""The division race and head-to-head records come from played games."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from native_ui.widgets.race_lines import head_to_head, played, races  # noqa


def test_race_and_records():
    a, b = NS(team_name="A"), NS(team_name="B")
    game = lambda d, h, v, hs, vs, **k: dict(  # noqa: E731
        date=d, home_team=h, away_team=v, home_score=hs, away_score=vs,
        played=True, **k)
    sched = [game("2026-11-03", b, a, 2, 1, overtime=True),
             game("2026-11-01", a, b, 3, 1),
             game("2026-09-25", a, b, 0, 5, preseason=True),
             dict(date="2027-01-01", home_team=a, away_team=b)]
    games = played(sched)
    assert len(games) == 2
    assert races(games, ["A", "B"]) == {"A": [0, 1, 1], "B": [0, -1, 0]}
    rec = head_to_head(games, {"A", "B"})
    assert rec[("A", "B")] == [1, 0, 1] and rec[("B", "A")] == [1, 1, 0]


def test_a_second_new_coach_lifts_nobody():
    import parity_engine as pe
    club, other = NS(team_name="A"), NS(team_name="B")
    club.head_coach = NS(id="1", full_name="One")
    club.staff, other.staff = [], []
    pe.pregame_multiplier(club, other)
    club.head_coach = NS(id="2", full_name="Two")
    pe.pregame_multiplier(club, other)
    assert club._parity_state["new_coach_games"] == pe.NEW_COACH_GAMES
    club._parity_state["new_coach_games"] = 0
    club.head_coach = NS(id="3", full_name="Three")
    pe.pregame_multiplier(club, other)
    assert club._parity_state["new_coach_games"] == 0
