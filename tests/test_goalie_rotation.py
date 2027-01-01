"""Starters get nights off in the full sim, the one careers are played in."""
from types import SimpleNamespace as NS
import random

from game_manager import GameManager
from simulation import GameSim


def _goalie(pid, rating):
    return NS(id=pid, primary_position=NS(name="GOALIE", value="G"),
              condition=90.0, overall_rating=lambda: rating)


def _starts(first, second, control="coach", games=82):
    a, b = _goalie(1, first), _goalie(2, second)
    team = NS(team_name="Bears", roster=[a, b], lineup={"G1": a, "G2": b},
              line_control=control)
    gm = NS(_goalie_tracker={})
    random.seed(7)
    picks = [GameManager._select_starting_goalie(gm, team).id
             for _ in range(games * 20)]
    return picks.count(1) / len(picks) * games


def test_a_coach_rests_his_starter():
    assert 50 <= _starts(82, 74) <= 66
    # The further behind the backup is, the less he plays.
    assert _starts(82, 80) < _starts(82, 74) < _starts(88, 52) <= 74


def test_a_gm_who_runs_his_own_lines_decides_himself():
    assert _starts(82, 80, control="gm") == 82


def test_the_sim_uses_the_goalie_it_is_given():
    a, b = _goalie(1, 82), _goalie(2, 74)
    team = NS(team_name="Bears", get_starting_goalie=lambda: a)
    sim = NS(starters={"Bears": b}, _lineup_player=lambda t, s: a)
    assert GameSim._selected_goalie(sim, team) is b
    sim.starters = {}
    assert GameSim._selected_goalie(sim, team) is a
