"""Queue rows in simulation.py (2027-01-01): one game, its rules and what it
leaves behind."""
import copy
import os
import random
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import game_classes as gc  # noqa: E402
import simulation  # noqa: E402
import tactics  # noqa: E402

P = gc.PlayerPosition
SHAPE = [P.LEFT_WING, P.CENTER, P.RIGHT_WING] * 4 \
    + [P.LEFT_DEFENSE, P.RIGHT_DEFENSE] * 3 + [P.GOALIE] * 2


def _club(name):
    team = gc.Team(name, name[:3].upper(), "National Hockey League",
                   "Metropolitan", "Eastern")
    for i, pos in enumerate(SHAPE + [P.CENTER, P.LEFT_DEFENSE]):
        man = gc.Player(f"{name[0]}{i}", "Man", 25, pos)
        man.team_name = name
        team.roster.append(man)
    return team


@pytest.fixture
def game():
    random.seed(3)
    return simulation.GameSim(_club("Alphas"), _club("Betas"),
                              record_stats=False)


def test_listeners_do_not_change_the_game():
    scores = []
    clubs = [_club("Alphas"), _club("Betas")]
    for listening in (False, True):
        random.seed(11)
        sim = simulation.GameSim(*copy.deepcopy(clubs), record_stats=False)
        if listening:
            sim.pbp_listeners.append(lambda event: None)
        sim.run()
        scores.append((sim.home_score, sim.away_score, len(sim.game_log)))
    assert scores[0] == scores[1]


def test_on_net_at_an_empty_net_is_an_empty_net_goal(game):
    home, away = game.home_team, game.away_team
    game.goalie_pulled.add(away.team_name)
    shooter = home.roster[1]
    goalie = game._selected_goalie(away)
    shot = (simulation.ShotType.WRIST_SHOT, simulation.ShotLocation.HIGH_SLOT)
    game._resolve_shot_on_goal(shooter, home, away, shot[0], shot[1],
                               "medium", 30.0)
    stats = game.team_stats[home.team_name]
    assert game.home_score == 1 and stats["shots_on_goal"] == 1
    assert stats["goals_by_strength"]["en"] == 1
    assert game.game_stats[goalie.id]["goals_against"] == 0
    assert game.game_stats[goalie.id]["shots_against"] == 0
    grades = sum(stats.get(f"grade_{g}_shots", 0) for g in "abc")
    assert grades == 1


def test_overtime_skates_two_forwards_and_a_defenceman(game):
    game.period = 4
    for team in (game.home_team, game.away_team):
        men = [p.primary_position for p in game._on_ice_skaters(team)]
        assert len(men) == 3
        assert sum(m in simulation.DEFENSEMEN_POSITIONS for m in men) == 1


def test_deferred_penalties_wait_in_the_order_they_were_called(game):
    men = game.home_team.roster
    for man, seconds in zip(men, (300, 120, 60)):
        game.home_penalties.append(
            {"player": man, "time": seconds, "minutes": 2,
             "infraction": "x", "manpower_loss": True,
             "terminates_on_goal": True})
    game._update_penalties(10)
    assert [p["time"] for p in game.home_penalties] == [290, 110, 60]


def test_a_misconduct_keeps_him_off_the_ice_at_full_strength(game):
    team = game.home_team
    man = game._on_ice_skaters(team)[0]
    game._misconduct_bench.append({"player": man, "time": 600})
    skaters = game._on_ice_skaters(team)
    assert man not in skaters and len(skaters) == 5


def test_an_injury_changes_who_is_on_the_ice_at_once(game):
    team = game.home_team
    man = game._on_ice_skaters(team)[0]
    game._apply_hit_injury(man, game.away_team.roster[0], game.away_team,
                           team, simulation.HitType.BODY_CHECK, 1)
    assert man not in game._on_ice_skaters(team)


def test_shootout_and_marathon_use_dressed_men(game):
    hurt = game.home_team.roster[0]
    hurt.is_injured = True
    dressed = game._dressed_skaters(game.home_team)
    assert hurt not in dressed and len(dressed) <= 18


def test_tonights_lines_and_systems_end_with_the_night():
    random.seed(5)
    a, b = _club("Alphas"), _club("Betas")
    tactics.ensure_team_tactics(a)
    simulation.GameSim(a, b, record_stats=False).run()   # dresses a lineup
    mine, before = a.lineup, {k: repr(v) for k, v in a.lineup.items()}
    systems = dict(a.tactics)
    sim = simulation.GameSim(a, b, record_stats=False)
    a.roster[0].is_injured = True
    sim._bench_systems.append((a, dict(a.tactics), 70))
    tactics.set_team_system(a, "ozone", "oz_rush", mid_game=True)
    sim.run()
    assert a.lineup is mine
    assert {k: repr(v) for k, v in a.lineup.items()} == before
    assert a.tactics == systems and a.tactics_familiarity == 70


def test_a_person_owns_the_whiteboard_until_they_hand_it_over():
    club = NS(team_name="A")
    assert tactics.get_tactics_control(club) == "coach"
    club.is_user_team = True
    assert tactics.get_tactics_control(club) == "gm"
    tactics.set_tactics_control(club, "coach")
    assert tactics.get_tactics_control(club) == "coach"


def test_forecheck_shape_follows_the_systems():
    ai = NS(tactics={"forecheck": "forecheck_122"}, tactic_forecheck="2-1-2")
    assert tactics.forecheck_shape(ai) == "1-2-2"
    ai.tactics["neutral_zone"] = "nz_trap_131"
    assert tactics.forecheck_shape(ai) == "1-4"
    ai.is_user_team = True
    assert tactics.forecheck_shape(ai) == "2-1-2"
