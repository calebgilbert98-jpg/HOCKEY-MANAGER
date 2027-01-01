"""Claude C (2027-01-01): two Standings tabs showed nothing.

1. Team Analytics: the special-teams loop rebound `rows`, so the main
   loop walked one team's team_stats dicts and raised KeyError on
   r["name"]; the tab caught it and rendered empty once any game had
   team_stats.
2. Strength of Schedule keyed remaining games by str(home_team), but
   schedule dicts hold Team objects (str(Team) is "Team(Boston Bruins)"),
   so every club showed 0 games left; preseason and playoff games were
   also counted."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import native_ui.screens.standings as st  # noqa: E402


class _Team:
    def __init__(self, name):
        self.team_name = name

    def __repr__(self):
        return f"Team({self.team_name})"


def _row(name, div="Atlantic", pt_pct=0.5):
    return {"name": name, "division": div, "conf": "East", "gp": 2,
            "w": 1, "l": 1, "otl": 0, "pts": 2, "is_user": False,
            "gf": 5, "ga": 4, "diff": 1, "pt_pct": pt_pct}


def test_team_analytics_rows_survive_team_stats(monkeypatch):
    rows = [_row("Boston"), _row("Toronto")]
    monkeypatch.setattr(st, "_rich_team_rows", lambda game: (rows, None))
    gm = NS(league=NS(teams=[]), game_results=[
        {"team_stats": {"Boston": {"saves": 30}, "Toronto": {"saves": 25}}}])
    out = st._team_analytics_rows(NS(game_manager=gm), "Offensive Stats")
    if isinstance(out, tuple):
        out = out[0]
    assert sorted(r["name"] for r in out) == ["Boston", "Toronto"]


def test_strength_of_schedule_counts_team_objects():
    bos, tor = _Team("Boston"), _Team("Toronto")
    sched = [{"home_team": bos, "away_team": tor},
             {"home_team": tor, "away_team": bos, "played": True},
             {"home_team": bos, "away_team": tor, "preseason": True},
             {"home_team": tor, "away_team": bos, "playoff": True}]
    game = NS(game_manager=NS(league=NS(schedule=sched)))
    rows = [_row("Boston", pt_pct=0.6), _row("Toronto", pt_pct=0.4)]
    out = st.StandingsScreen._strength_of_schedule(
        NS(game=game, div="All Divisions"), rows, None)
    by = {r["name"]: r for r in out}
    assert by["Boston"]["games_left"] == 1
    assert by["Toronto"]["games_left"] == 1
    assert by["Boston"]["opp_pt_pct"] == 0.4
