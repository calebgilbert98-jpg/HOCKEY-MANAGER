"""The player page compares a man with others at his position."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from native_ui.widgets.league_rank import compare  # noqa: E402


def man(pos, games, goals, pim=10):
    return NS(primary_position=NS(value=pos), stats=NS(
        games_played=games, goals=goals, assists=0, shots=100, plus_minus=0,
        hits=0, blocked_shots=0, time_on_ice=0, penalties_in_minutes=pim))


def test_best_scorer_beats_everyone_and_penalties_count_against():
    star = man("C", 50, 40, pim=90)
    club = NS(roster=[star] + [man("LW", 50, n) for n in range(20)]
              + [man("LD", 50, 99), man("RW", 2, 99)])
    rows, size = compare(star, [club])
    assert size == 20       # no defenceman, nobody with two games
    got = {words: share for words, _v, share in rows}
    assert got["Goals a game"] == 1.0
    assert got["Penalty minutes a game"] == 0.0


def test_silent_early_in_the_season():
    assert compare(man("C", 3, 2), [NS(roster=[])]) == ([], 0)
