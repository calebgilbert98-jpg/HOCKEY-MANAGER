"""A club whose goalies are all hurt or gone still has someone in net."""
import contextlib
import io
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import roster_limits as rl  # noqa: E402
from game_classes import (  # noqa: E402
    Contract, Player, PlayerPosition, Team)

C, LW, RW, LD, RD, G = (
    PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
    PlayerPosition.RIGHT_WING, PlayerPosition.LEFT_DEFENSE,
    PlayerPosition.RIGHT_DEFENSE, PlayerPosition.GOALIE)


def _club(name, goalies):
    club = Team(city=name, team_name=name,
                division="Atlantic", conference="Eastern")
    spots = [C, LW, RW] * 4 + [LD, RD] * 3 + [G] * goalies
    for i, pos in enumerate(spots):
        p = Player(first_name="P", last_name=f"{name}{i}",
                   primary_position=pos, age=26)
        p.team_name = name
        p.contract = Contract(salary=900_000, years_remaining=2)
        club.roster.append(p)
    return club


def _goalies(club):
    return [p for p in club.roster if p.primary_position == G]


def test_only_a_club_with_nobody_in_net_gets_one():
    ready = _club("Ready", 1)
    assert rl.ensure_goalie(ready) == [] and len(ready.roster) == 19
    bare = _club("Bare", 0)
    came = rl.ensure_goalie(bare)
    assert [p.primary_position for p in came] == [G]
    assert came[0].team_name == "Bare" and came[0] in bare.roster
    hurt = _club("Hurt", 1)
    _goalies(hurt)[0].is_injured = True
    _goalies(hurt)[0].injury_games_remaining = 5
    assert len(rl.ensure_goalie(hurt)) == 1


def test_the_full_game_is_played_without_a_rostered_goalie():
    from game_manager import GameManager
    home, away = _club("Home", 0), _club("Away", 2)
    league = NS(teams=[home, away], rivalries=None)
    gm = object.__new__(GameManager)
    gm.__dict__.update(league=league, current_date=None)
    with contextlib.redirect_stdout(io.StringIO()):
        winner, loser, scores, _ot, sim = \
            gm._simulate_game_full_batch(home, away)
    assert {winner.team_name, loser.team_name} == {"Home", "Away"}
    assert sum(scores) > 0 and sim is not None
    assert len(_goalies(home)) == 1
