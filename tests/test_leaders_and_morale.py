# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Leaders, coaches and results move the room, by one set of rules for
every club (PD-56)."""
import copy
import inspect
import random

import pytest

import dressing_room as dr
import reputation_system as rs
from game_manager import GameManager


@pytest.fixture(scope="module")
def clubs():
    random.seed(4)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    return [t for t in gm.league.teams
            if t.league_name == "National Hockey League"]


def _room(team, leadership, happiness=75):
    room = [copy.copy(p) for p in team.roster]
    for p in room:
        p.leadership, p.happiness = leadership, happiness
    return room


def _risk(team, room=None, coach=60, win=0.35):
    boss = copy.copy(dr._room_head_coach(team))
    for name in ("man_management", "motivating", "leadership"):
        setattr(boss, name, coach)
    return rs.room_status(boss, {"win_pct": win},
                          room or team.roster)["risk"]


def _mean(values):
    values = list(values)
    return sum(values) / len(values)


def test_a_new_career_starts_with_names_and_leaders(clubs):
    men = [p for t in clubs for p in t.roster]
    best = max(men, key=lambda p: p.overall_rating())
    worst = min(men, key=lambda p: p.overall_rating())
    assert best.reputation >= 50 > worst.reputation
    strong = [t for t in clubs
              if max(dr.influence_of(p) for p in t.roster) >= 70]
    assert len(strong) >= 16        # nobody in the league got there before


def test_a_name_already_earned_is_left_alone(clubs):
    team = copy.copy(clubs[0])
    team.roster, team.ahl_roster = [copy.copy(p) for p in team.roster], []
    team.roster[0].reputation = 3
    team.roster[1].reputation = 0
    assert rs.seed_reputations([team]) == 1
    assert team.roster[0].reputation == 3 and team.roster[1].reputation > 0


def test_good_leaders_keep_the_room_for_a_losing_coach(clubs):
    weak, fair, strong = (_mean(_risk(t, _room(t, v)) for t in clubs)
                          for v in (20, 50, 90))
    assert weak > fair > strong


def test_unhappy_leaders_do_not_help_him(clubs):
    assert _mean(_risk(t, _room(t, 90, happiness=40)) for t in clubs) > \
        _mean(_risk(t, _room(t, 90)) for t in clubs)


def test_a_great_coach_beats_an_average_one(clubs):
    risks = [_mean(_risk(t, coach=v) for t in clubs)
             for v in (30, 72, 80, 90)]
    assert risks == sorted(risks, reverse=True) and len(set(risks)) == 4


def test_the_middle_of_the_league_is_left_as_it_was(clubs):
    """So rooms still get lost: leaders and coaches spread the risk, they
    don't wipe it out."""
    strength = _mean(rs.leader_strength(t.roster) for t in clubs)
    assert abs(strength - rs.USUAL_LEADERS) < 0.08


def test_leaders_take_the_edge_off_a_bad_run_only(clubs):
    team = copy.copy(clubs[0])

    def mood(leadership, wins):
        team.roster = _room(clubs[0], leadership)
        team.recent_results = ["W"] * wins + ["L"] * (10 - wins)
        return _mean(dr.usual_morale(p, team) for p in team.roster)

    assert mood(90, 2) > mood(20, 2)
    assert mood(90, 2) < mood(90, 8)            # losing still hurts
    assert mood(90, 8) == pytest.approx(mood(20, 8))


def test_the_users_club_takes_results_like_any_other():
    source = inspect.getsource(GameManager._career_after_user_game)
    assert ".morale" not in source and ".happiness" not in source
